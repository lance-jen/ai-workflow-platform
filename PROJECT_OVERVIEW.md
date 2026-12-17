# PROJECT_OVERVIEW · ai-workflow-platform

> 本文件依 2026-12-18 的程式碼產出（image `aiops/rag-worker:0.1.27`）。路徑皆相對於 repo 根目錄。
> Generated from the code as of 2026-12-18 (image `aiops/rag-worker:0.1.27`). Paths are relative to the repo root.

---

## 1. 專案定位與解決的核心問題 · Positioning and core problems

| # | 中文 | English |
|---|---|---|
| 1 | **LLM 呼叫不可靠**：本地 8B 模型慢（單次 20–30 s）且會失敗。用 Temporal workflow 把「改寫 → 檢索 → 生成」拆成可重試、可逾時、可查狀態的 activity；worker 重啟不丟工作。 | **LLM calls are unreliable**: a local 8B model is slow (20–30 s per call) and fails. Temporal workflows split rewrite → retrieve → generate into retryable, time-bounded, queryable activities; a worker restart loses no work. |
| 2 | **內部文件查不到、答案會亂編**：pgvector RAG 只回答有出處的內容；最佳分數低於 `min_score`（0.55）就**不呼叫 LLM** 直接拒答。 | **Internal docs are hard to search and answers get invented**: pgvector RAG only answers with citations; below `min_score` (0.55) the LLM is **not called** and the request is refused. |
| 3 | **值班 MTTR 長**：告警觸發後，triage agent 用唯讀權限蒐證、查 runbook、由 LLM 從固定清單選一個動作；deterministic policy 把關，人核准後才由另一個 ServiceAccount 執行，並在 5 分鐘後驗證。 | **Long on-call MTTR**: on an alert, the triage agent gathers evidence read-only, searches runbooks, and the LLM picks one action from a fixed list; deterministic policy gates it, a human approves, a separate ServiceAccount executes, and the result is verified 5 minutes later. |
| 4 | **AI 平台的資安與治理**：mTLS、payload AES-GCM 加密、每個 workload 一把有預算與 RPM 上限的 LiteLLM key、NetworkPolicy/FQDN egress、PSA、VAP、Kyverno、Falco、Sealed Secrets、OTel PII 遮罩。 | **Security and governance for an AI platform**: mTLS, AES-GCM payload encryption, one LiteLLM key per workload with budget and RPM caps, NetworkPolicy/FQDN egress, PSA, VAP, Kyverno, Falco, Sealed Secrets, PII masking in OTel. |
| 5 | **可觀測與可重現**：全部 GitOps（Argo CD app-of-apps）；traces → span metrics → SLO burn-rate 告警；一台筆電（kind）即可從零重建。 | **Observable and reproducible**: everything is GitOps (Argo CD app-of-apps); traces → span metrics → SLO burn-rate alerts; the whole platform rebuilds from scratch on one laptop (kind). |

---

## 2. 系統功能與技術棧矩陣 · Modules and tech stack

### 2.1 應用程式模組 · Application modules（`workers/`，一個 image，多個 entrypoint · one image, several entrypoints）

| 模組 · Module | 檔案 · Files | Entrypoint | 職責 · Responsibility | 框架 / 中間件 · Frameworks / middleware |
|---|---|---|---|---|
| RAG worker | `workers/rag/worker.py`, `workflows.py`, `activities.py` | `python -m rag.worker`（Dockerfile `ENTRYPOINT`） | Task queue `rag`：`IngestDocumentWorkflow`、`AskWorkflow`、`PruneDocumentsWorkflow`、`BackfillLexicalWorkflow` · task queue `rag` with the four workflows | temporalio 1.38、openai SDK 3.66 → LiteLLM、psycopg 3 pool（max 4）、pgvector（HNSW cosine）+ GIN lexical index |
| 文件切塊與篩選 · Chunking and selection | `workers/rag/chunking.py`, `selection.py`, `lexical.py`, `rerank.py`, `rewrite.py` | — | 依標題切塊（`MAX_CHARS=1200`）；只收 git 追蹤的 `*.md`、≤ 400 KB、`.ragignore`、憑證格式掃描；BM25/RRF、查詢改寫 · heading-aware chunks; git-tracked `*.md` only, ≤ 400 KB, `.ragignore`, credential scan; BM25/RRF, query rewrite | 純 Python · plain Python |
| RAG HTTP API | `workers/rag/api.py` | `python -m rag.api`（:8082） | `POST /v1/ask` 與 OpenAI 相容的 `GET /v1/models`、`POST /v1/chat/completions`（每個模型是一個知識庫：`notes-rag` 全索引並自動判斷知識庫、`handbook-rag` 公司規範、`platform-rag` 平台文件與 runbook；支援 SSE 串流；Bearer `RAG_API_TOKEN`）→ 每個問題啟動一個 `AskWorkflow`，帶著該知識庫的 `scope` · `POST /v1/ask` plus OpenAI-compatible `/v1/models` and `/v1/chat/completions` (one model per knowledge base: `notes-rag` whole index with automatic knowledge-base routing, `handbook-rag` company handbook, `platform-rag` platform docs and runbooks; SSE streaming); each question starts one `AskWorkflow` with that knowledge base's `scope` | `http.server.ThreadingHTTPServer`、OTel server span |
| RAG CLI | `workers/rag/cli.py` | `python -m rag.cli ingest\|ask\|backfill-lexical` | 從筆電經 Gateway（mTLS passthrough）連 Temporal · connects to Temporal through the Gateway | argparse、temporalio client |
| Codec server | `workers/rag/codec_server.py`, `codec.py` | `python -m rag.codec_server`（:8081） | Temporal UI 解密 payload；CORS 只允許 `CODEC_ALLOWED_ORIGIN` · decrypts payloads for the Temporal UI | `cryptography` AES-GCM |
| Triage workers | `workers/triage/worker.py`, `workflows.py`, `activities.py`, `gather.py`, `diagnose.py`, `policy.py`, `kube.py` | `python -m triage.worker`（`TRIAGE_ROLE=read\|act`） | read：`gather_context`、`diagnose`、`verify`（queue `triage-read`）；act：`remediate`（queue `triage-act`）· read/act split | temporalio、httpx → K8s API（projected SA token）、Prometheus HTTP API、LiteLLM |
| Triage API / 核准頁 · approval UI | `workers/triage/api.py`, `report.py` | `python -m triage.api`（:8080 webhook、:8090 UI） | Alertmanager webhook（Bearer `TRIAGE_WEBHOOK_TOKEN`）、核准頁（每位核准人一把金鑰，Secret `triage-approvers`）、Markdown 事後報告 · webhook, approval page (one key per approver), postmortem draft | `ThreadingHTTPServer`、嚴格 CSP、無 JS · strict CSP, no JS |
| Slack ChatOps bot | `workers/triage/slack.py` | `python -m triage.slack` | 等核准時在 Slack 貼卡片（activity `notify`，queue `triage-notify`），Approve / Reject 送同一個 `approve` signal，結束時卡片換成結果；`/triage` 列出最近的 run。只有 runtime 動作能在 Slack 核准 · approval cards in Slack, buttons send the same signal; only runtime actions approvable there | slack_sdk Socket Mode（只連出 `*.slack.com`）|
| Ops MCP server | `workers/ops/mcp_server.py` | `python -m ops.mcp_server`（:8085 `/mcp`） | MCP 工具：唯讀查詢（Pod、log、PromQL、RAG、分流紀錄、主機健康）與需核准的請求（啟動 `TriageWorkflow` + `OpsRequest`）；每個 client 一把 token · read tools and approval-gated requests; token per client | MCP SDK 2.3（streamable HTTP）、ServiceAccount `ops-mcp`（只讀 apps） |
| Ansible worker | `workers/ops/ansible.py`, `playbooks/` | `python -m ops.ansible`（queue `ops-ansible`） | 白名單 playbook：`ollama-health`（唯讀）、`ollama-restart`（核准後）· allow-listed playbooks on the Ollama host | ansible-core 2.21、SSH（固定主機金鑰，只能連 Mac mini:22） |
| Demo 應用 · Demo app | `workers/demo/shop_api.py` | `python -m demo.shop_api`（:8080、metrics :9090） | 故障注入目標：`stuck`、`errors`、`crash`、`oom` · fault-injection target | `http.server` |
| RAG 評估 · RAG eval | `workers/eval/run_eval.py`, `questions.yaml`, `golden.yaml` | `uv run --group eval python -m eval.run_eval [--set golden --scope kb]` | 學習筆記 43 題；golden set 53 題（公司規範 + 平台文件，人工標註來源與必要事實，`fact_recall`、`mrr`）；code evaluators，結果記到 Phoenix · 43 study-notes questions; a 53-question golden set (handbook + platform docs, hand-labelled sources and required facts, `fact_recall`, `mrr`); code evaluators, logged to Phoenix | arize-phoenix-client |
| 知識庫文件 · Knowledge-base documents | `corpus/handbook/`, `docs/` | `python -m rag.cli ingest <dir> --prefix handbook\|platform-docs` | 虛構公司 Ridgehawk Cloud 的工程規範 9 份（模擬用）與平台文件（含使用手冊 `docs/user-guide.md`）· nine policies of the fictional company Ridgehawk Cloud (for simulation) and the platform docs (including the user guide `docs/user-guide.md`) | — |

### 2.2 平台元件 · Platform components（`deploy/platform/*`，Argo CD 依 sync-wave 部署 · deployed by sync wave）

| Wave | 元件 · Component | 版本 · Version | 用途 · Purpose |
|---|---|---|---|
| -3/-2 | Gateway API CRDs、Cilium | cilium 1.20.5 | CNI、WireGuard 加密、Gateway API（`*.aiops.localhost`）、Hubble、FQDN egress |
| -1/0 | security-baseline、admission-policies、Kyverno 3.10.0、Sealed Secrets 2.22.0、cert-manager v1.21.3、metrics-server | — | NetworkPolicy、PSA namespaces、VAP/MAP、映像驗簽（Audit）、加密 Secret、Temporal CA |
| 1 | CNPG operator 0.29.2、Falco 9.2.2、kube-prometheus-stack 94.6.0、temporal-pki、gateway | — | Postgres operator、runtime 偵測（modern_ebpf）、Prometheus/Grafana/Alertmanager、mTLS 憑證、HTTPRoutes |
| 2 | database（CNPG `temporal-pg`，1 instance）、Loki 7.7.0、OTel Collector 0.184.3、Phoenix 14.0.3、Tempo 1.24.4 | — | Postgres（temporal、rag、litellm、openwebui DB）、logs、OTLP 管線（PII 遮罩、spanmetrics、servicegraph）、LLM traces、分散式 traces |
| 3 | Temporal 1.9.0（chart）、Alloy 1.16.0、dashboards、slo | — | Workflow 引擎、log 收集、Grafana dashboards、SLO PrometheusRule |
| 4 | LiteLLM 1.110.4、rag-worker、shop-api、triage-agent | — | LLM gateway（virtual keys、預算、成本）、應用 workloads |
| 5 | Open WebUI | v0.14.0-slim | 聊天前端：一般聊天走 LiteLLM，`notes-rag`、`handbook-rag`、`platform-rag` 經 `rag-api` OpenAI 相容 API；Postgres `openwebui`（pgvector）· chat front end: LiteLLM for chat, `notes-rag`, `handbook-rag` and `platform-rag` through rag-api's OpenAI-compatible API; Postgres `openwebui` (pgvector) |
| 外部 · external | Ollama on Mac mini（qwen3:8b、bge-m3） | — | 推論；經 SSH tunnel + ExternalName Service 接入 · inference via SSH tunnel + ExternalName |

### 2.3 建置與 CI · Build and CI

| 項目 · Item | 檔案 · File | 內容 · What it does |
|---|---|---|
| Image | `workers/Dockerfile` | Multi-stage；base 以 digest 釘住；`uv sync --frozen --no-dev`；UID 10001、唯讀 root fs · digest-pinned base, non-root |
| 本地建置 · Local build | `scripts/build-workers.sh <tag>` | pytest → `docker build` → `kind load`（無 registry · no registry） |
| CI | `.github/workflows/ci.yml` | `test`（pytest + promtool）、`secrets`（SealedSecret-only 檢查 + gitleaks）、`image`（build、Trivy CRITICAL gate、Syft SBOM；`publish=true` 時推 GHCR + cosign keyless 簽章與 attestation） |
| 依賴更新 · Dependency updates | `.github/dependabot.yml` | actions、uv、docker |

---

## 3. High-Level 系統架構圖 · High-level architecture

### 3.1 一張圖看懂 · At a glance

```mermaid
flowchart LR
  U["使用者<br/>User"] --> D["Open WebUI<br/>聊天介面"]
  D --> R["RAG 服務<br/>查文件・附出處"]
  R --> T["Temporal<br/>排程與重試"]
  T --> L["LiteLLM<br/>金鑰與預算"]
  L --> O["Mac mini<br/>本地模型"]

  M["Prometheus<br/>監控"] --> A["Alertmanager<br/>告警"]
  A --> G["分流 agent<br/>蒐證・提建議"]
  G --> H["人工核准<br/>網頁或 Slack"]
  H --> F["修復並驗證"]

  OC["OpenCode<br/>終端機 agent"] --> MCP["維運 MCP 工具<br/>查詢・送出請求"]
  MCP --> G

  OBS["Grafana・Tempo・Loki・Phoenix<br/>可觀測"]
```

| 中文 | English |
|---|---|
| **上排：問答。** 使用者在 Open WebUI 提問，RAG 服務到 Postgres（向量資料庫）找相關文件，Temporal 負責把「找文件 → 問模型」穩定跑完（失敗就重試），LiteLLM 管理金鑰與花費，最後由 Mac mini 上的本地模型產生有出處的答案。 | **Top row: Q&A.** A user asks in Open WebUI, the RAG service finds matching documents in Postgres (vector store), Temporal runs "search → ask the model" reliably (retrying on failure), LiteLLM controls keys and spend, and the local model on the Mac mini writes an answer with citations. |
| **下排：自動修復。** 監控發現異常 → 告警 → agent 收集證據、查 runbook、提出一個修復建議（同樣經過 Temporal 和 LiteLLM）→ 人按核准 → 系統執行並在 5 分鐘後確認問題解除。 | **Bottom row: self-healing.** Monitoring spots a problem → alert → the agent gathers evidence, checks runbooks and proposes one fix (also through Temporal and LiteLLM) → a human approves → the platform applies it and confirms 5 minutes later that it is resolved. |
| **第三排：對話式維運。** 工程師在終端機用 OpenCode 問「shop-api 正常嗎？」，agent 透過 MCP 工具唯讀查 Pod、log、指標和主機健康；要重啟或刪 Pod 時只能「送出請求」，請求走同一條分流流程，一樣要人在網頁或 Slack 核准。 | **Third row: conversational ops.** An engineer asks OpenCode in the terminal "is shop-api healthy?"; the agent reads Pods, logs, metrics and host health through MCP tools. To restart or delete a Pod it can only file a request, which goes through the same triage flow and still needs a human to approve on the web page or in Slack. |
| **旁邊：可觀測。** 每一步的 log、trace 和指標都看得到。全部跑在一台筆電的 Kubernetes（kind）上，用 Argo CD 從 Git 部署。 | **Side: observability.** Logs, traces and metrics for every step. Everything runs on Kubernetes (kind) on one laptop, deployed from Git by Argo CD. |

### 3.2 詳細架構 · Detailed architecture

```mermaid
flowchart TB
  subgraph Mac["筆電 · Laptop (macOS)"]
    user["使用者 / Browser / rag.cli"]
    oc["OpenCode<br/>(agent ops)"]
    edge["aiops-edge (socat)<br/>127.0.0.1:443"]
    tunnel["SSH tunnel<br/>127.0.0.1:11434"]
  end
  subgraph Mini["Mac mini (inference node)"]
    ollama[("Ollama<br/>qwen3:8b · bge-m3")]
    sshd["sshd :22"]
  end

  subgraph K8s["kind cluster: aiops (Cilium, WireGuard)"]
    gw["Cilium Gateway<br/>*.aiops.localhost (TLS)<br/>temporal-api.localhost (passthrough)"]

    subgraph owuiNS["ns open-webui"]
      owui["Open WebUI :8080"]
    end

    subgraph apps["ns apps"]
      ragapi["rag-api :8082"]
      ragw["rag-worker<br/>queue: rag"]
      codec["temporal-codec :8081"]
      tapi["triage-api<br/>:8080 webhook · :8090 UI"]
      tread["triage-worker-read<br/>queue: triage-read"]
      tact["triage-worker-act<br/>queue: triage-act"]
      shop["shop-api (demo)"]
      slack["triage-slack<br/>Socket Mode bot"]
      mcp["ops-mcp :8085<br/>MCP tools"]
      ans["ops-ansible<br/>queue: ops-ansible"]
    end

    subgraph temporalNS["ns temporal"]
      tfe["Temporal frontend<br/>(mTLS)"]
      tui["Temporal UI"]
    end

    subgraph aiplat["ns ai-platform"]
      litellm["LiteLLM proxy<br/>virtual keys · budgets"]
      ollsvc["ollama (ExternalName)"]
    end

    subgraph db["ns database"]
      pg[("CNPG temporal-pg<br/>temporal · rag(pgvector) · litellm · openwebui(pgvector)")]
    end

    subgraph obs["ns observability"]
      otel["OTel Collector<br/>PII redact · spanmetrics · servicegraph"]
      tempo[("Tempo")]
      phoenix[("Phoenix")]
      loki[("Loki")]
      prom[("Prometheus")]
      am["Alertmanager"]
      graf["Grafana"]
      alloy["Alloy"]
    end
    k8sapi["Kubernetes API"]
  end

  user --> edge --> gw
  gw --> owui & tui & codec & tapi & graf & litellm
  gw -- "mTLS passthrough" --> tfe
  owui -- "notes-rag / handbook-rag / platform-rag (OpenAI API)" --> ragapi
  owui -- "chat (own key)" --> litellm
  owui -- "users · chats" --> pg
  ragapi -- "StartWorkflow" --> tfe
  ragw -- "poll tasks" --> tfe
  ragw -- "embed / chat" --> litellm
  ragw -- "vector + BM25" --> pg
  tfe --> pg
  litellm --> pg
  litellm --> ollsvc --> tunnel --> ollama
  tui -. "decode payload" .-> codec

  shop -- "metrics" --> prom
  prom -- "rules: SLO, triage alerts" --> am
  am -- "webhook (Bearer)" --> tapi
  tapi -- "start TriageWorkflow / signal" --> tfe
  tfe <--> tread
  tfe <--> tact
  tread -- "read-only" --> k8sapi
  tread --> prom
  tread --> litellm
  tread -- "retrieve(path_prefix=runbooks/)" --> tfe
  tact -- "patch restartedAt / delete pod" --> k8sapi
  tfe <--> slack
  slack -- "cards · Approve/Reject (Socket Mode)" --> slackapi["Slack"]
  gw -- "mcp.aiops.localhost (Bearer)" --> mcp
  oc -- "MCP + LLM (own keys)" --> edge
  mcp -- "read-only (ns apps)" --> k8sapi
  mcp --> prom
  mcp -- "start TriageWorkflow (OpsRequest)" --> tfe
  tfe <--> ans
  ans -- "allow-listed playbooks (SSH)" --> sshd

  ragw & ragapi & tread & tapi & litellm -- "OTLP" --> otel
  otel --> tempo & phoenix & loki
  otel -- "span metrics + exemplars" --> prom
  alloy -- "pod logs, audit, Falco" --> loki
  graf --> prom & loki & tempo
```

### 關鍵資料流 · Key data paths

| 路徑 · Path | 中文 | English |
|---|---|---|
| **A. 問答 · Ask** | Open WebUI（選知識庫模型 `notes-rag` / `handbook-rag` / `platform-rag`）→ `rag-api` `/v1/chat/completions` 驗 Bearer、把模型對應成 `scope` → 啟動 `AskWorkflow`（payload 先 AES-GCM 加密才進 Temporal）→ `rag-worker`：`rewrite_query`（失敗就用原問題），`notes-rag` 同時 `route_query` 判斷知識庫 → `retrieve`（bge-m3 向量 + HNSW，只搜 `scope` 內的路徑，路由選中的知識庫排序加分；可選 BM25/RRF）→ 低於 `min_score` 直接回 `NOT_FOUND`，否則 `generate`（qwen3-8b，引用 `[n]`）→ 回傳答案、來源、token 數。 | Open WebUI (pick a knowledge-base model: `notes-rag` / `handbook-rag` / `platform-rag`) → `rag-api` `/v1/chat/completions` checks the bearer and maps the model to a `scope` → starts `AskWorkflow` (payloads AES-GCM encrypted before Temporal) → `rag-worker`: `rewrite_query` (falls back to the original), and for `notes-rag` `route_query` in parallel → `retrieve` (bge-m3 + HNSW, only paths inside `scope`, the routed knowledge base ranked up; optional BM25/RRF) → below `min_score` returns `NOT_FOUND`, else `generate` (qwen3-8b, `[n]` citations) → answer, sources, token counts. |
| **B. 匯入 · Ingest** | `rag.cli ingest <dir> --prefix X`：篩選 git 追蹤的 Markdown → 每份文件一個 `IngestDocumentWorkflow`（workflow id 由路徑雜湊，同檔併發自動去重）→ 切塊、embedding（批次 16）、寫入 `documents`/`chunks` → `PruneDocumentsWorkflow` 移除已不在選集中的文件。 | `rag.cli ingest <dir> --prefix X`: select git-tracked Markdown → one `IngestDocumentWorkflow` per file (id hashed from the path, so concurrent ingests dedupe) → chunk, embed (batches of 16), write `documents`/`chunks` → `PruneDocumentsWorkflow` removes files that left the selection. |
| **C. 告警分流 · Triage** | Prometheus 規則（`aiops_triage="true"`）→ Alertmanager webhook → `triage-api` 以 `triage-<fingerprint>-<startsAt>` 啟動 workflow（REJECT_DUPLICATE）→ read worker：`gather_context`（≤ 12k 字、遮罩）→ 跨 queue 呼叫 rag 的 `retrieve` 查 runbook → `diagnose`（JSON、只能選 enum 動作）→ `enforce_diagnosis` + `check_policy`（只限 `apps`、保護清單、設定類需 PR、1 小時冷卻）→ 等待核准 signal（逾時 4h）→ act worker `remediate` → 5 分鐘後 `verify` → 報告。 | Prometheus rule (`aiops_triage="true"`) → Alertmanager webhook → `triage-api` starts the workflow as `triage-<fingerprint>-<startsAt>` (REJECT_DUPLICATE) → read worker: `gather_context` (≤ 12k chars, redacted) → cross-queue `retrieve` on `rag` for runbooks → `diagnose` (JSON, enum action only) → `enforce_diagnosis` + `check_policy` (`apps` only, protected list, config actions need a PR, 1 h cooldown) → approval signal (4 h timeout) → act worker `remediate` → `verify` after 5 min → report. |
| **E. 對話式維運 · ChatOps / MCP** | OpenCode（agent `ops`，只開放 MCP 工具、`codemode: false`）→ `mcp.aiops.localhost` Bearer token 對應 client 名稱 → `ops-mcp`：唯讀工具直接查 K8s API（只限 `apps`）、Prometheus、RAG、分流紀錄；`host_health` 跑 `OpsCheckWorkflow` → Ansible worker 唯讀 playbook。`request_*` 工具以 `ops-<client>-<id>` 啟動 `TriageWorkflow`（`OpsRequest`：跳過 LLM，policy、核准、執行、驗證照走）→ 網頁或 Slack 卡片核准 → act worker 或 Ansible（`ollama-restart`）→ 60 s 後驗證。 | OpenCode (agent `ops`, MCP tools only, `codemode: false`) → `mcp.aiops.localhost`, Bearer token mapped to a client name → `ops-mcp`: read tools query the K8s API (`apps` only), Prometheus, RAG and triage runs; `host_health` runs `OpsCheckWorkflow` → read-only Ansible playbook. `request_*` tools start `TriageWorkflow` as `ops-<client>-<id>` (`OpsRequest`: skips the LLM; policy, approval, act and verify still run) → approval on the web page or a Slack card → act worker or Ansible (`ollama-restart`) → verify after 60 s. |
| **D. 可觀測 · Telemetry** | 各服務送 OTLP → Collector（PII 遮罩）→（Collector 端 tail sampling）Tempo / Phoenix（GenAI spans）/ Loki；spanmetrics 產生 RED 指標與 exemplar → Prometheus → SLO recording rules → burn-rate 告警。 | Services send OTLP → Collector (PII redaction) → (tail sampling in the Collector) Tempo / Phoenix (GenAI spans) / Loki; spanmetrics produce RED metrics with exemplars → Prometheus → SLO recording rules → burn-rate alerts. |

---

## 4. 適用場景與邊界條件 · Fit and limits

### 最佳適用場景 · Best fit

| 中文 | English |
|---|---|
| 內部知識庫問答（Markdown 筆記、公司規範、runbook、ADR），要求有出處、寧可拒答也不臆測；每個部門或用途一個知識庫，互不干擾。 | Internal knowledge-base Q&A (Markdown notes, company policies, runbooks, ADRs) where citations are required and refusing beats guessing; one knowledge base per team or purpose, so they do not crowd each other out. |
| 長時間、會失敗、需要人介入的 AI 流程（核准、逾時、重試、稽核紀錄）。 | Long-running, failure-prone AI flows that need a human step (approval, timeouts, retries, audit trail). |
| 資料不能出內網的環境：推論在自有機器，LLM 流量全經 LiteLLM 計量與限額。 | Environments where data must stay on-prem: inference on owned hardware, all LLM traffic metered and capped by LiteLLM. |
| 作為企業 AI 平台 / SRE 自動化的參考架構與 PoC。 | A reference architecture and PoC for an enterprise AI platform or SRE automation. |

### 限制 · Limits

| 面向 · Area | 中文 | English |
|---|---|---|
| 併發 · Concurrency | 推論只有一台 Mac mini（Ollama 序列處理）；`rag-worker` `max_concurrent_activities=4`、triage read 2、act 1；單次問答 20–40 s。`rag-api`/`triage-api` 用 `ThreadingHTTPServer`、同步等待結果（逾時 300 s）。所有 Deployment `replicas: 1`。 | One inference node (Ollama serialises requests); `rag-worker` `max_concurrent_activities=4`, triage read 2, act 1; one answer takes 20–40 s. `rag-api`/`triage-api` use `ThreadingHTTPServer` and block until the result (300 s timeout). Every Deployment has `replicas: 1`. |
| 資料量 · Data volume | 單一 CNPG instance（無 replica），曾在 etcd fsync 卡頓時失去 lease 導致 Temporal 中斷約 5 分鐘。實測語料約 630 份文件 / 15.5k chunks（筆記 15,244、規範 59、平台文件 243、runbook 14），首次匯入約 31 分鐘。Prometheus 保留 2d/4 GB，Loki、Tempo 72h。 | Single CNPG instance (no replica); it lost its lease during an etcd fsync stall and Temporal was down ~5 min. Tested corpus ~630 docs / 15.5k chunks (notes 15,244, handbook 59, platform docs 243, runbooks 14), first ingest ~31 min. Prometheus keeps 2 d / 4 GB, Loki and Tempo 72 h. |
| 模型 · Model | qwen3-8b 遇到模糊 log 會偏向升級或誤判（triage 決策需要 runbook 的 Decide 表輔助）；embedding 維度固定 1024（換模型需重建索引）。 | qwen3-8b escalates or misreads ambiguous logs (triage relies on runbook Decide tables); embedding dimension is fixed at 1024 (a model change means reindexing). |
| 安全 · Security | 核准人身分來自個人金鑰（Secret `triage-approvers`），但仍是共享祕密而非 SSO；沒有 MFA。Kyverno 映像驗簽是 Audit 模式（叢集用 `kind load` 的本地映像，未簽章）。本機 CA 只在這台 Mac 的 login keychain 受信任。 | The approver identity comes from a personal key (Secret `triage-approvers`), but it is still a shared secret, not SSO, and there is no MFA. Kyverno image verification is in Audit (the cluster runs unsigned `kind load` images). The local CA is trusted only in this Mac's login keychain. |
| 環境 · Environment | 單機 kind、無 LoadBalancer（`scripts/edge.sh` 只綁 127.0.0.1）；Docker VM 約 15.6 GiB，記憶體預算見 `docs/capacity.md`。 | Single-host kind, no LoadBalancer (`scripts/edge.sh` binds 127.0.0.1 only); Docker VM ~15.6 GiB, memory budget in `docs/capacity.md`. |

---

## 5. 部署與使用指南 · Deployment and usage

### 5.1 環境變數 · Environment variables（皆由 Deployment env 或 SealedSecret 注入 · injected by Deployment env or SealedSecrets）

| Key | 使用者 · Used by | 用途 · Purpose | 預設 / 來源 · Default / source |
|---|---|---|---|
| `TEMPORAL_ADDRESS` | 所有 worker、API、CLI | Temporal frontend 位址 · frontend address | 叢集內 `temporal-frontend.temporal.svc:7233`；CLI 預設 `temporal-api.localhost:443` |
| `TEMPORAL_NAMESPACE` | worker、API | Temporal namespace（CLI 寫死 `default` · hardcoded in CLI） | `default` |
| `TEMPORAL_TLS_SERVER_CA_CERT_PATH` / `_CLIENT_CERT_PATH` / `_CLIENT_KEY_PATH` | 所有 Temporal client | mTLS 檔案路徑（cert-manager Secret 掛在 `/etc/temporal-tls/`）· mTLS file paths | 本機 fallback `~/.config/aiops-ca/temporal/` |
| `TEMPORAL_TLS_SERVER_NAME` | 所有 Temporal client | TLS SNI / 驗證名稱 · server name | `temporal-frontend.temporal.svc` |
| `TEMPORAL_PAYLOAD_KEYS` | worker、API、codec server、CLI | AES-GCM payload 金鑰（`temporal-payload-keys` SealedSecret）；未設則明文 · payload keys; plaintext if unset | 本機 fallback 檔案由 `scripts/temporal-client-cert.sh` 寫入 |
| `LITELLM_BASE_URL` | rag-worker、triage read | LiteLLM 位址 · proxy URL | `http://litellm.ai-platform.svc:4000` |
| `LITELLM_API_KEY` | rag-worker（必填）、triage read（未設則不呼叫 LLM） | 各 workload 的 virtual key（`scripts/litellm-key.sh`）· per-workload virtual key | SealedSecret `rag-worker-litellm` / `triage-litellm` |
| `PGHOST` / `PGDATABASE` / `PGSSLMODE` / `PGUSER` / `PGPASSWORD` | rag-worker | libpq 連線（pgvector DB `rag`）· libpq connection | `temporal-pg-rw.database.svc` / `rag` / `require`；帳密來自 `rag-db-credentials` |
| `RAG_API_TOKEN` | rag-api | Bearer token，≥ 24 字元否則啟動失敗 · must be ≥ 24 chars | SealedSecret `rag-api-token` |
| `TRIAGE_WEBHOOK_TOKEN` | triage-api | Alertmanager webhook 驗證（≥ 24 字元）· webhook auth (≥ 24 chars) | SealedSecret `triage-api-token` |
| `TRIAGE_APPROVERS_DIR` | triage-api | 核准人目錄：檔名＝核准人、內容＝其金鑰（≥ 24 字元）；每次核准時讀取，增刪人不需重啟 · approver directory: file name = approver, content = key; read per decision | `/etc/triage/approvers`（Secret `triage-approvers`） |
| `LLM_CHAT_MODEL` / `LLM_EMBED_MODEL` / `EMBED_DIM` | rag-worker、triage read（只用 chat）| LiteLLM alias 與向量維度；`EMBED_DIM` 與 `chunks.embedding` 不符時 worker 拒絕啟動 · LiteLLM aliases and vector size; the worker refuses to start on a dimension mismatch | `qwen3-8b` / `bge-m3` / `1024` |
| `TRIAGE_ROLE` | triage worker | `read` 或 `act`（決定 queue 與 activity）· selects queue and activities | `read` |
| `PROMETHEUS_URL` | triage read | 蒐證與驗證的 PromQL 端點 · PromQL endpoint | `http://kube-prometheus-stack-prometheus.observability.svc:9090` |
| `KUBE_SA_DIR` | triage worker | projected SA token 與 CA 目錄 · token and CA dir | `/var/run/secrets/kube-api` |
| `CODEC_ALLOWED_ORIGIN` | codec server | CORS 允許的 Temporal UI origin | `https://temporal.aiops.localhost` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` / `OTEL_SERVICE_NAME` | 所有服務 · all services | OTLP/HTTP 目的地與服務名 · OTLP target and service name | `http://otel-collector.observability.svc:4318` |
| `PORT` | rag-api、codec server、shop-api | 監聽埠 · listen port | 8082 / 8081 / 8080 |
| `SHOP_STATE_DIR` / `SHOP_ERROR_RATE` | shop-api | 故障狀態目錄 / 預設錯誤率 · fault state dir / base error rate | `/state` / `0` |

### 5.2 本地啟動 · Bring-up（順序即依賴 · order matters）

```bash
./scripts/check-prereqs.sh
```

```bash
./scripts/bootstrap.sh
```

```bash
./scripts/set-repo-url.sh https://github.com/<you>/ai-workflow-platform.git
```

```bash
./scripts/seal-secrets.sh
```

```bash
./scripts/gateway-cert.sh
```

```bash
./scripts/edge.sh
```

```bash
./scripts/temporal-client-cert.sh
```

```bash
./scripts/build-workers.sh 0.1.27
```

| 步驟 · Step | 中文 | English |
|---|---|---|
| bootstrap | 建立 kind `aiops`、啟用 audit、裝 Cilium 與 Argo CD、套用 AppProjects；repo URL 設定後註冊 root app-of-apps，其餘全由 Argo CD 依 sync-wave 部署。 | Creates kind `aiops`, enables audit, installs Cilium and Argo CD, applies AppProjects; once the repo URL is set it registers the root app-of-apps and Argo CD deploys the rest by sync wave. |
| seal-secrets / litellm-key | 產生隨機憑證並只提交 SealedSecret；LiteLLM 起來後用 `scripts/litellm-key.sh <alias> <ns> <models> <budget> <rpm>` 發各 workload 的 key。 | Generates random credentials and commits only SealedSecrets; after LiteLLM is up, `scripts/litellm-key.sh <alias> <ns> <models> <budget> <rpm>` mints per-workload keys. |
| edge / gateway-cert | 本機 CA 簽 `*.aiops.localhost`，socat 容器把 127.0.0.1:443 轉到 Gateway。 | A local CA signs `*.aiops.localhost`; a socat container forwards 127.0.0.1:443 to the Gateway. |
| Ollama | 推論節點上跑 Ollama；`scripts/ollama-tunnel.sh` 以 LaunchAgent 維持 SSH tunnel。 | Ollama runs on the inference node; `scripts/ollama-tunnel.sh` keeps the SSH tunnel up as a LaunchAgent. |
| build-workers | 先跑 pytest，再 build 並 `kind load`；之後把 `deploy/apps/**` 的 image tag 改成新版並 push，Argo CD 同步。 | Runs pytest, builds and `kind load`s the image; then bump the tag in `deploy/apps/**` and push for Argo CD to sync. |

### 5.3 測試 · Tests

```bash
cd workers && uv run --frozen pytest -q
```

```bash
uv run --no-project --with pyyaml==6.0.2 bash scripts/test-slo.sh
```

```bash
./scripts/verify-security.sh
```

```bash
cd workers && uv run --group eval python -m eval.run_eval --dry-run 3
```

| 指令 · Command | 中文 | English |
|---|---|---|
| pytest | 單元與 workflow 測試（Temporal time-skipping test server）。 | Unit and workflow tests (Temporal time-skipping test server). |
| test-slo.sh | promtool 跑 SLO 規則單元測試（本機無 promtool 時用 `prom/prometheus` 容器）。 | promtool unit tests for the SLO rules (falls back to the `prom/prometheus` container). |
| verify-security.sh | 對活的叢集跑 RBAC、NetworkPolicy、PSA、admission、mTLS 等檢查（2026-12-17：88 過 0 失敗，加入 MCP server 與 Ansible worker 檢查後）。 | Live-cluster checks for RBAC, NetworkPolicy, PSA, admission, mTLS (2026-12-17: 88 passed, 0 failed, after adding the MCP server and Ansible worker checks). |
| run_eval | RAG 評估集，結果記到 Phoenix experiment。 | RAG eval set, logged as a Phoenix experiment. |

### 5.4 API / CLI 範例 · Examples

```bash
source scripts/temporal-env.sh
```

```bash
cd workers && uv run --frozen python -m rag.cli ingest ../docs/runbooks --prefix runbooks
```

```bash
cd workers && uv run --frozen python -m rag.cli ingest ../corpus/handbook --prefix handbook
cd workers && uv run --frozen python -m rag.cli ingest ../docs --prefix platform-docs   # docs/.ragignore 排除 runbooks/ · skips runbooks/
```

```bash
cd workers && uv run --frozen python -m rag.cli ask "Deployment 可用副本不足時要先看什麼？" --top-k 6 --min-score 0.55
```

```bash
cd workers && uv run --group eval python -m eval.run_eval --set golden --scope kb   # golden set，每題用自己的知識庫 · each question in its knowledge base
```

叢集內 HTTP（`rag-api` 未經 Gateway 對外；Open WebUI 用的是 OpenAI 相容的 `/v1/chat/completions`）· In-cluster HTTP (`rag-api` is not exposed through the Gateway; Open WebUI uses the OpenAI-compatible `/v1/chat/completions`):

```bash
curl -s -X POST http://rag-api.apps.svc:8082/v1/ask \
  -H "Authorization: Bearer $RAG_API_TOKEN" -H 'Content-Type: application/json' \
  -d '{"question": "SEV1 事故要多久內指派 Incident Commander？", "model": "handbook-rag", "top_k": 6}'
```

| 欄位 · Field | 規則 · Rule |
|---|---|
| `question` | 必填，≤ 2000 字元 · required, ≤ 2000 chars |
| `top_k` | 1–12，預設 6 · default 6 |
| `hybrid` | 向量 + BM25（RRF）· vector + BM25 (RRF), default `false` |
| `rewrite` | 查詢改寫，預設 `true` · query rewrite, default `true` |

告警分流 demo · Triage demo:

```bash
./scripts/chaos.sh stuck
```

```bash
./scripts/copy-secret.sh apps triage-approvers oncall-1
```

| 中文 | English |
|---|---|
| 約 3 分鐘後 `https://triage.aiops.localhost/` 出現 run；貼上自己的核准金鑰按 Approve（紀錄的核准人就是金鑰的主人）；5 分鐘後報告顯示 `remediated`。`./scripts/chaos.sh reset` 復原，`protected` 示範 policy 拒絕。 | After ~3 min a run appears at `https://triage.aiops.localhost/`; paste your own approver key and approve (the recorded approver is the key's owner); 5 minutes later the report shows `remediated`. `./scripts/chaos.sh reset` restores; `protected` demonstrates a policy denial. |

對話式維運 · Conversational ops（OpenCode + MCP，見 [docs/mcp.md](docs/mcp.md)）:

```bash
./scripts/opencode.sh run "列出 apps namespace 的 Pod"
```

| 中文 | English |
|---|---|
| 2026-12-17 實測：模型呼叫 `aiops-ops_list_pods`，列出的 10 個 Pod 與叢集一致；`request_delete_pod` 經 Slack 核准後 61 s 內驗證為 `remediated`。 | Verified 2026-12-17: the model called `aiops-ops_list_pods` and listed the same 10 Pods the cluster runs; a `request_delete_pod` approved in Slack was verified `remediated` within 61 s. |

UI 入口 · UIs：`argocd`、`grafana`、`prometheus`、`alertmanager`、`phoenix`、`temporal`、`temporal-codec`、`hubble`、`litellm`、`triage`、`chat`（Open WebUI）`.aiops.localhost`；Temporal gRPC：`temporal-api.localhost:443`。

---

## 6. 架構演進與優化 Roadmap · Evolution roadmap

### P0：立即修復 / 技術債 · Fix now / tech debt

2026-12-18 處理狀態（目前 image 0.1.27）· Status on 2026-12-18 (image now 0.1.27):

| 項目 · Item | 位置 · Where | 狀態 · Status | 中文 | English |
|---|---|---|---|---|
| 核准缺乏個人身分 · Approval had no identity | `workers/triage/api.py`、Secret `triage-approvers` | ✅ 已修（部分）· fixed (partly) | 改成每位核准人一把金鑰；紀錄的核准人由金鑰決定，表單不再有姓名欄；比對所有金鑰避免時間差洩漏；Secret 變更即時生效。沒有 cookie/session，跨站表單無法在沒有金鑰的情況下動作。**剩下**：接 OIDC（oauth2-proxy / Gateway ext-auth）與 MFA。 | One key per approver; the recorded approver is decided by the key, and the form has no name field; every key is compared so timing reveals nothing; Secret changes apply immediately. No cookies or sessions, so a cross-site post cannot act without a key. **Left:** OIDC (oauth2-proxy / Gateway ext-auth) and MFA. |
| Prompt 標籤可被偽造 · Prompt tags could be forged | `workers/triage/diagnose.py` `neutralize()`、`workers/triage/policy.py` | ✅ 已修 · fixed（b4e87ca，0.1.21） | Evidence 內的 `<`/`>` 換成 `‹`/`›`，log 無法結束 `<untrusted>` 或偽造 `<runbook>`；policy 另加 deterministic injection 偵測。評估集結果：12/12 次 injection 執行被標記，0/63 次錯誤動作進到核准頁（見 [docs/triage-eval.md](docs/triage-eval.md)）。 | `<`/`>` in evidence become `‹`/`›`, so a log line cannot close `<untrusted>` or fake a `<runbook>`; policy adds a deterministic injection check. Eval: 12/12 injection runs flagged, 0/63 wrong actions reached the approval page (see [docs/triage-eval.md](docs/triage-eval.md)). |
| 模型名稱寫死 · Hardcoded model names | `workers/rag/activities.py`、`workers/triage/activities.py` | ✅ 已修 · fixed | `LLM_CHAT_MODEL`、`LLM_EMBED_MODEL`、`EMBED_DIM` 由環境變數設定；`EMBED_DIM` 與資料表欄位不符時 worker 拒絕啟動，embedding 回傳維度不符時 activity 以不重試錯誤失敗。 | `LLM_CHAT_MODEL`, `LLM_EMBED_MODEL`, `EMBED_DIM` come from the environment; the worker refuses to start when `EMBED_DIM` differs from the column, and a wrong-size embedding fails non-retryably. |
| CLI 忽略 namespace · CLI ignored namespace | `workers/rag/cli.py` | ✅ 已修 · fixed | 讀 `TEMPORAL_NAMESPACE`。 | Reads `TEMPORAL_NAMESPACE`. |
| 啟動檢查不一致 · Inconsistent start-up checks | `workers/rag/worker.py` | ✅ 已修 · fixed | 缺 `LITELLM_API_KEY` 時以明確訊息結束。 | Exits with a clear message when `LITELLM_API_KEY` is missing. |
| 成本數字是佔位值 · Placeholder prices | `deploy/platform/litellm/values.yaml` | ✅ 已修 · fixed | Chat 改用 Bedrock Qwen3 32B on-demand Standard（雪梨）$0.1545 / $0.6180 per 1M tokens（2026-12-17 讀取官方定價頁；Bedrock 沒有 Qwen3 8B，所以是上限估計）。Embedding 頁面上找不到可比的 on-demand 單價，維持標明為假設的 $0.02。 | Chat now uses Bedrock Qwen3 32B on-demand Standard (Sydney) $0.1545 / $0.6180 per 1M tokens (official pricing page, read 2026-12-17; Bedrock has no Qwen3 8B, so this is an upper bound). No comparable on-demand embedding rate was on the page; $0.02 stays, labelled as an assumption. |
| 映像驗簽未強制 · Image verification not enforced | `deploy/platform/security-baseline/image-verification.yaml` | ⏸ 待決定 · needs a decision | 要先把簽章映像推到 GHCR（對外發布）並讓叢集從 GHCR 拉，Kyverno 才能改 Enforce。 | Signed images must first be pushed to GHCR (an external publish) and pulled from there before Kyverno can Enforce. |

### P1：效能與可觀測性 · Performance and observability

| 項目 · Item | 中文 | English |
|---|---|---|
| Triage 評估集 · Triage eval set | ✅ 已完成：21 個情境 × 3 次，runbook 情境 36/36 正確（修正前 27/36）。下一步：把評估接進 CI（需要 LLM，適合排程執行）並擴充情境。 | ✅ Done: 21 cases × 3 runs, 36/36 runbook cases right (27/36 before). Next: run it on a schedule (it needs the LLM) and add cases. |
| Triage 營運指標 · Triage metrics | MTTR、各 outcome 比例、等待核准時間；Grafana annotation 標出每次修復；報告寫入資料庫（目前只存在 Temporal，保留 30 天）。 | MTTR, outcome ratios, time waiting for approval; Grafana annotations per remediation; persist reports in a database (today only in Temporal, 30-day retention). |
| SLO 實測 · Exercise the SLOs | 用 k6 打 `rag-api` 讓 burn-rate 告警真的觸發一次，並串到 triage。 | Drive `rag-api` with k6 until a burn-rate alert fires, and route it to triage. |
| API 非同步化 · Async API | `rag-api` 同步等 workflow（最長 300 s）；改成 202 + workflow id 輪詢，或 streaming。 | `rag-api` blocks on the workflow (up to 300 s); return 202 + workflow id for polling, or stream. |
| RAG golden set 與知識庫範圍 · RAG golden set and KB scope | ✅ 已完成（0.1.26）：公司規範 + 平台文件 53 題。只改 prompt 時正確率 0.81 → 0.79；加上知識庫範圍 0.96，來源精確度 0.30 → 0.79，事實命中 0.74 → 0.95；學習筆記題組不退步。下一步：cross-encoder reranker。 | ✅ Done (0.1.26): 53 handbook + platform-docs questions. Prompts alone took correctness 0.81 → 0.79; with knowledge-base scope 0.96, source precision 0.30 → 0.79, facts 0.74 → 0.95; the study-notes set did not regress. Next: cross-encoder reranker. |
| 自動判斷知識庫 · Knowledge-base routing | ✅ 已完成（0.1.27）：`notes-rag` 先用一次 LLM 呼叫判斷問題屬於規範、平台或筆記，再把該知識庫排序加分（`boost`）。公司規範題正確率 0.79 → 0.94，學習筆記題 1.00 → 0.98；只搜選中知識庫的 `filter` 模式規範題 0.96 但筆記題掉到 0.88，所以預設 `boost`。 | ✅ Done (0.1.27): `notes-rag` labels each question handbook, platform or notes with one LLM call and ranks that knowledge base up (`boost`). Handbook correctness 0.79 → 0.94, study notes 1.00 → 0.98; `filter` (search only the chosen knowledge base) scored 0.96 on the handbook but dropped the notes to 0.88, so `boost` is the default. |
| 檢索快取 · Retrieval cache | 對熱門問題快取 embedding 與檢索結果（Redis 或 LiteLLM cache），減少對單一推論節點的壓力。 | Cache embeddings and retrieval results for frequent questions (Redis or LiteLLM cache) to relieve the single inference node. |
| 指標保留 · Metric retention | Prometheus 2 天不足以算 30 天 SLO；加 Thanos/Mimir 或 remote-write。 | Two days of Prometheus is too short for a 30-day SLO; add Thanos/Mimir or remote-write. |

### P2：架構擴展 · Architecture expansion

| 項目 · Item | 中文 | English |
|---|---|---|
| 高可用 · HA | CNPG 3 instances + 同步 replica、Temporal 各服務多副本、worker HPA（依 schedule-to-start latency）、PDB；多節點或雲端（EKS）部署。 | CNPG with 3 instances and a sync replica, multiple replicas per Temporal service, worker HPA on schedule-to-start latency, PDBs; multi-node or cloud (EKS) deployment. |
| 推論擴展 · Inference scale-out | LiteLLM 後面掛多個 Ollama/vLLM 節點或雲端模型（Bedrock）做 fallback 與負載分散。 | Put several Ollama/vLLM nodes or cloud models (Bedrock) behind LiteLLM for fallback and load spreading. |
| GitOps 修復（M4）· GitOps remediation (M4) | 設定類動作（rollback、調記憶體）由 agent 開 PR，核准即合併，Argo CD 同步後再驗證；用 GitHub App 取代 PAT。 | Config actions (rollback, memory) become PRs opened by the agent; approval is the merge; verify after Argo CD syncs; use a GitHub App instead of a PAT. |
| 供應鏈 · Supply chain | 映像進 registry 並由 CI 自動部署（Argo CD Image Updater），SLSA provenance、admission Enforce。 | Registry-based images deployed automatically (Argo CD Image Updater), SLSA provenance, admission in Enforce. |
| 多租戶 · Multi-tenancy | 文件 ACL（依部門過濾 chunks）、每個租戶獨立 LiteLLM team 與預算、Temporal namespace 隔離。 | Document ACLs (filter chunks by team), one LiteLLM team and budget per tenant, Temporal namespace isolation. |

---

## 7. 其他常見的企業級解決方案架構和工具 · Common enterprise alternatives

| 領域 · Area | 本專案 · This repo | 企業常見替代 · Common enterprise options | 取捨 · Trade-off |
|---|---|---|---|
| Workflow 編排 · Orchestration | Temporal（self-hosted） | Temporal Cloud、AWS Step Functions、Argo Workflows、Airflow、Prefect、LangGraph（agent 內部狀態） | Temporal 適合長時間、需 signal/人工步驟的流程；Airflow/Argo 偏批次 DAG；Step Functions 綁 AWS。 · Temporal suits long-running flows with signals and human steps; Airflow/Argo are batch DAGs; Step Functions ties you to AWS. |
| LLM gateway | LiteLLM | Kong AI Gateway、Portkey、Cloudflare AI Gateway、AWS Bedrock + API Gateway、Azure API Management | 重點是 key 管理、預算、fallback 與計量。 · The point is key management, budgets, fallback and metering. |
| 推論 · Inference | Ollama | vLLM、TGI、NVIDIA NIM / Triton、AWS Bedrock、Azure OpenAI、Vertex AI | vLLM 吞吐量遠高於 Ollama；託管服務省維運但資料出境。 · vLLM has far higher throughput; managed services save ops but data leaves the premises. |
| 向量資料庫 · Vector store | pgvector（CNPG） | OpenSearch k-NN、Elasticsearch、Milvus、Qdrant、Weaviate、Pinecone、Bedrock Knowledge Bases | pgvector 適合百萬級以下並與交易資料共存；更大規模或多租戶考慮專用引擎。 · pgvector fits up to millions of vectors alongside relational data; larger or multi-tenant loads favour a dedicated engine. |
| RAG / Agent 框架 · Frameworks | 自寫 activity；Open WebUI 只當前端 · hand-written activities; Open WebUI as front end only | LangChain、LlamaIndex、Haystack、Semantic Kernel、Bedrock Agents、Copilot Studio | 自寫可控、好測試；框架加速原型。 · Hand-written code is controllable and testable; frameworks speed up prototypes. |
| 聊天前端 · Chat front end | Open WebUI | LibreChat、LobeChat、AnythingLLM、Dify、Microsoft Copilot Studio、Slack / Teams bot | 只當前端時越薄越好，編排留在 workflow 引擎；低程式碼平台適合非工程團隊自建流程。 · As a pure front end, thinner is better and orchestration stays in the workflow engine; low-code platforms suit teams that build flows without engineers. |
| LLM 可觀測 · LLM observability | Phoenix + OTel GenAI | Langfuse、LangSmith、Arize AX、Datadog LLM Observability、Helicone | 選 OTel 相容的工具避免綁定。 · Prefer OTel-compatible tools to avoid lock-in. |
| 可觀測 · Observability | Prometheus、Grafana、Loki、Tempo、Alloy | Datadog、New Relic、Dynatrace、Elastic、Grafana Cloud、Mimir/Thanos、SkyWalking、Jaeger | 自建省授權費但要維運儲存與保留。 · Self-hosting saves licences but you run storage and retention. |
| AIOps / 事件管理 · AIOps / incidents | 自寫 triage agent + Alertmanager | PagerDuty AIOps、Opsgenie、BigPanda、Moogsoft、Robusta、HolmesGPT、Shoreline、StackStorm、Rundeck | 商用產品提供告警關聯與值班排程；自寫的優勢是 policy 與權限可完全掌控。 · Commercial tools add correlation and on-call scheduling; hand-written gives full control of policy and permissions. |
| GitOps / CD | Argo CD app-of-apps | Flux、Argo Rollouts（canary）、Spinnaker、Harness、GitLab CD | Argo Rollouts 可補漸進式發布。 · Argo Rollouts adds progressive delivery. |
| 密碼管理 · Secrets | Sealed Secrets | External Secrets Operator + Vault / AWS Secrets Manager、SOPS、CSI Secret Store | 企業通常要集中輪替與稽核，ESO + Vault 較常見。 · Enterprises usually want central rotation and audit, so ESO + Vault is more common. |
| 政策與執行期安全 · Policy and runtime | Kyverno、VAP、Falco、Cilium NP | OPA Gatekeeper、Tetragon、Sysdig Secure、Aqua、Prisma Cloud、Wiz | 商用 CNAPP 整合掃描、合規與執行期偵測。 · Commercial CNAPPs combine scanning, compliance and runtime detection. |
| 服務網格 / mTLS · Mesh / mTLS | cert-manager 發憑證 + 應用層 mTLS、Cilium WireGuard | Istio、Linkerd、Cilium Service Mesh、SPIFFE/SPIRE | Mesh 自動化全服務 mTLS 與身分；本專案只對 Temporal 做應用層 mTLS。 · A mesh automates mTLS and identity for every service; this repo does app-level mTLS only for Temporal. |
| 供應鏈 · Supply chain | Trivy、Syft、cosign keyless、gitleaks、Dependabot | Snyk、Grype、Anchore、Chainguard images、GitHub Advanced Security、Renovate | Distroless/Chainguard 基底可大幅降低 CVE 數。 · Distroless/Chainguard bases cut CVE counts sharply. |
