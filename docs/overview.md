# 專案介紹與使用說明 · Project Overview and User Guide

> 中英對照。技術名詞保留英文。
> Bilingual (Traditional Chinese / English). Technical terms stay in English.

---

## 1. 這是什麼 · What this is

**中文**
這是一個在本機跑的 AI workflow 平台。整套平台用 GitOps 管理，目的是證明「可靠的 AI 應用」需要的不只是模型：

- **可靠執行：** Temporal 負責重試、逾時、斷點續跑和完整歷史。
- **可觀測：** OpenTelemetry、Prometheus、Grafana、Loki、Phoenix。
- **可評估：** 用 Phoenix 實驗，以數字比較每次改動的效果。
- **縱深防禦：** 網路政策、admission 控制、Falco、Sealed Secrets、LLM 金鑰預算。

部署方式：

- Kubernetes（kind）跑在一台筆電上。
- 推論在另一台 Mac mini 上用 Ollama 跑，經 SSH tunnel 連線，不對區網開放。
- 所有模型呼叫都經過 LiteLLM gateway。換成 Amazon Bedrock 等雲端模型只要改設定，程式碼不用動。

第一個實際工作負載是「學習筆記 RAG 助理」：

- 把數百份 Markdown 認證筆記（CKA、CKS、AWS、Terraform、Vault…）匯入 pgvector。
- 回答時附上 `[n]` 引用。
- 筆記沒有涵蓋的問題直接拒答，不呼叫 LLM。

**English**
A local, GitOps-managed platform for AI workflows. It shows that a dependable AI application needs more than a model:

- **Durable execution:** Temporal handles retries, timeouts, resume after crashes, and full history.
- **Observability:** OpenTelemetry, Prometheus, Grafana, Loki and Phoenix.
- **Evaluation:** Phoenix experiments put a number on every change.
- **Defense in depth:** network policy, admission control, Falco, Sealed Secrets and per-key LLM budgets.

Deployment:

- Kubernetes (kind) runs on one laptop.
- Inference runs on a second Mac (a Mac mini with Ollama), reached through an SSH tunnel and never exposed on the LAN.
- Every model call goes through a LiteLLM gateway. Moving to Amazon Bedrock or another cloud model is a configuration change, not a code change.

The first real workload is a **study-notes RAG assistant**:

- It ingests hundreds of Markdown certification notes (CKA, CKS, AWS, Terraform, Vault, …) into pgvector.
- It answers with `[n]` citations.
- It refuses questions the notes do not cover, without calling the LLM.

---

## 2. 架構圖 · Architecture

### 2.1 系統全貌 · System overview

> 完整五張架構圖（含安全分層、Temporal mTLS 與 payload 加密、可觀測性、GitOps）見 [architecture.md](architecture.md)。
> All five architecture diagrams (security layers, Temporal mTLS and payload encryption, observability, GitOps) are in [architecture.md](architecture.md).

```mermaid
flowchart LR
  subgraph LAPTOP["Laptop - macOS"]
    U(["User / CLI"])
    EDGE["aiops-edge<br/>127.0.0.1:443"]
    TUN["SSH tunnel<br/>127.0.0.1:11434"]
    subgraph KIND["kind cluster aiops - Cilium, no kube-proxy"]
      GW["Cilium Gateway - Envoy<br/>TLS for every aiops.localhost host"]
      subgraph NS_T["namespace temporal"]
        TS["Temporal Server"]
      end
      subgraph NS_A["namespace apps"]
        RAG["rag-worker<br/>Temporal worker, Python"]
      end
      subgraph NS_AI["namespace ai-platform"]
        LLM["LiteLLM<br/>virtual keys, budget, rpm"]
        OSVC["Service ollama<br/>ExternalName"]
      end
      subgraph NS_DB["namespace database"]
        PG[("CloudNativePG<br/>Temporal DB and rag with pgvector")]
      end
      subgraph NS_O["namespace observability"]
        OTEL["OTel Collector"]
        PROM["Prometheus and Grafana"]
        LOKI["Loki"]
        PHX["Phoenix<br/>traces, datasets, experiments"]
      end
      ARGO["Argo CD<br/>app-of-apps"]
    end
  end
  MINI["Mac mini M4<br/>Ollama: qwen3 8b, bge-m3"]
  GH[("GitHub repo<br/>source of truth")]

  U -->|HTTPS and gRPC| EDGE
  EDGE --> GW
  GW --> TS
  GW --> LLM
  GW --> PHX
  GW --> PROM
  GW --> ARGO
  TS <--> RAG
  RAG -->|embed and chat| LLM
  LLM --> OSVC
  OSVC --> TUN
  TUN -->|SSH| MINI
  RAG -->|SQL over TLS| PG
  TS --> PG
  RAG -->|OTLP traces and metrics| OTEL
  LLM -->|OTLP| OTEL
  OTEL --> PROM
  OTEL --> PHX
  ARGO -->|pull| GH
```

**中文**

- **單一入口：** 所有 UI 和 API 都走 `https://<service>.aiops.localhost`，只綁 127.0.0.1，不需要 `kubectl port-forward`。
- **刻意不對外公開：** Postgres、Loki、OTel Collector、Ollama。

**English**

- **One entry point:** every UI and API is served at `https://<service>.aiops.localhost`, bound to 127.0.0.1 only, with no `kubectl port-forward`.
- **Not exposed on purpose:** Postgres, Loki, the OTel Collector and Ollama.

### 2.2 問答流程 · Ask flow (AskWorkflow)

```mermaid
sequenceDiagram
  autonumber
  participant U as CLI / eval runner
  participant T as Temporal
  participant W as rag-worker
  participant L as LiteLLM → Ollama (Mac mini)
  participant P as pgvector

  U->>T: start AskWorkflow(question, top_k, min_score)
  T->>W: activity retrieve
  W->>L: embed question (bge-m3)
  W->>P: cosine search (HNSW), optional rerank
  alt best score < min_score (0.55)
    W-->>T: hits below threshold
    T-->>U: "筆記中沒有找到相關內容" (no LLM call)
  else covered by the notes
    T->>W: activity generate
    W->>L: chat (qwen3-8b), context = numbered chunks
    L-->>W: answer with [n] citations
    T-->>U: answer + sources + token usage
  end
```

**中文**

- **I/O 放在 activity：** 所有 I/O 都在 activity 裡，workflow 只做決策，所以可以重播（deterministic replay）。
- **失敗自動重試：** LLM 逾時或 worker 重啟時，Temporal 會自動重試。
- **不重試的錯誤：** 金鑰被拒（`LLMRequestRejected`）、偵測到機密（`SecretDetected`）這類錯誤設為 non-retryable，不會浪費額度。

**English**

- **I/O lives in activities:** workflows only decide, so they replay deterministically.
- **Automatic retries:** when the LLM times out or the worker restarts, Temporal retries.
- **Errors that never retry:** a rejected key (`LLMRequestRejected`) or a detected secret (`SecretDetected`) is non-retryable, so no budget is wasted.

### 2.3 匯入流程 · Ingest flow

```mermaid
flowchart LR
  NOTES["Git repo of notes<br/>git ls-files, Markdown only"] --> SEL{"selection:<br/>.ragignore, max 400 KB,<br/>secret scan"}
  SEL -->|excluded| SKIP["EXCLUDE, reason printed"]
  SEL -->|ok| WF["IngestDocumentWorkflow<br/>one per file, concurrency 4"]
  WF --> SAME{"content hash<br/>unchanged?"}
  SAME -->|yes| NOOP["skip"]
  SAME -->|no| CHUNK["heading-aware chunking<br/>max 1200 chars, overlap 150"]
  CHUNK --> EMB["embed in batches of 16<br/>with heartbeat"]
  EMB --> UP[("upsert documents<br/>replace chunks")]
  NOTES -.->|files deleted| PRUNE["PruneDocumentsWorkflow"]
```

### 2.4 GitOps 部署順序 · GitOps sync waves

| Wave | 內容 · Components |
|---|---|
| -10 | AppProjects `platform`, `apps` |
| -3 | Gateway API CRDs |
| -2 | Cilium (adopted from bootstrap) |
| -1 | Security baseline: namespaces (PSA labels), NetworkPolicies |
| 0 | Admission policies (VAP), Kyverno, Sealed Secrets + sealed credentials, metrics-server, Ollama ExternalName, repo credentials |
| 1 | CloudNativePG operator, Falco, Gateway, kube-prometheus-stack |
| 2 | Postgres clusters (Temporal DB, `rag`), Loki, OTel Collector, Phoenix |
| 3 | Temporal Server, Alloy, Grafana dashboards |
| 4 | LiteLLM; workloads `rag-worker` and `rag-api` (running) and `triage-agent` (RBAC only, planned) |
| 5 | Open WebUI (chat front end on top of LiteLLM and the RAG API) |

---

## 3. 元件 · Components

| 元件 · Component | 角色 · Role |
|---|---|
| **kind + Cilium** | 叢集與 CNI；eBPF 取代 kube-proxy，WireGuard 加密，Hubble 網路流量。<br/>Cluster and CNI: eBPF instead of kube-proxy, WireGuard encryption, Hubble flows. |
| **Argo CD** | App-of-apps GitOps，`platform` / `apps` 兩個 AppProject。<br/>App-of-apps GitOps with two AppProjects, `platform` and `apps`. |
| **Temporal** | 可靠執行 workflow，Postgres 持久化，透過 Gateway 提供 gRPC。<br/>Durable workflows, Postgres persistence, gRPC through the Gateway. |
| **CloudNativePG** | Temporal 資料庫與 `rag` 資料庫（pgvector、HNSW cosine index）。<br/>Temporal's database and the `rag` database (pgvector, HNSW cosine index). |
| **LiteLLM** | 模型 gateway：每個工作負載一把 virtual key，各自限制模型、預算和 rpm。<br/>Model gateway: one virtual key per workload, each scoped by model, budget and rpm. |
| **Ollama (Mac mini)** | `qwen3:8b`（對話）與 `bge-m3`（1024 維 embedding）。<br/>`qwen3:8b` for chat, `bge-m3` for 1024-dim embeddings. |
| **OTel Collector** | 收 traces/metrics，只保留 `gen_ai.*` 標籤，避免高基數。<br/>Receives traces and metrics; keeps only `gen_ai.*` labels to avoid high cardinality. |
| **Prometheus / Grafana / Loki** | 指標、儀表板（含 RAG 儀表板）、日誌。<br/>Metrics, dashboards (including the RAG dashboard) and logs. |
| **Phoenix** | LLM trace（OpenInference RETRIEVER span）、Playground、評估資料集與實驗。<br/>LLM traces (OpenInference RETRIEVER spans), playground, eval datasets and experiments. |
| **Open WebUI** | 聊天前端：一般聊天走 LiteLLM，「notes-rag」模型經 rag-api 的 OpenAI 相容 API 呼叫 Temporal `AskWorkflow`；不做編排，見 [open-webui.md](open-webui.md)。<br/>Chat front end: general chat through LiteLLM, the "notes-rag" model through rag-api's OpenAI-compatible API into Temporal `AskWorkflow`; no orchestration of its own. See [open-webui.md](open-webui.md). |
| **Kyverno, VAP, Falco, Sealed Secrets** | 準入控制、執行期偵測、加密後才進 Git 的 secret。<br/>Admission control, runtime detection, secrets that reach Git only encrypted. |

---

## 4. 使用說明 · User guide

### 4.1 前置需求 · Prerequisites

**中文**

- Docker Desktop（記憶體至少 10 GB）
- kind、kubectl、helm、argocd、kubeseal、temporal CLI
- uv 與 Python 3.12
- 一台跑 Ollama 的機器：本機或第二台 Mac

**English**

- Docker Desktop (at least 10 GB of memory)
- kind, kubectl, helm, argocd, kubeseal and the temporal CLI
- uv and Python 3.12
- A machine running Ollama: this Mac or a second one

```bash
./scripts/check-prereqs.sh
```

### 4.2 建立平台 · Bootstrap

**中文：** 依序執行下面的指令。
**English:** Run these in order.

```bash
./scripts/set-repo-url.sh https://github.com/<you>/ai-workflow-platform.git
```

```bash
./scripts/bootstrap.sh
```

```bash
./scripts/gateway-cert.sh
```

```bash
./scripts/edge.sh start
```

```bash
./scripts/ollama-tunnel.sh install <ssh-host-alias>
```

```bash
./scripts/verify-security.sh
```

**中文**

- **各步驟的作用：**
  - `bootstrap.sh`：建立 kind 叢集、開啟 audit log、安裝 Cilium 和 Argo CD，之後 Argo CD 依 sync wave 自動部署其餘元件。
  - `gateway-cert.sh`：建立本機 CA 和萬用憑證。
  - `edge.sh`：在 127.0.0.1:443 開放入口。
  - `ollama-tunnel.sh`：把推論機的 Ollama 經 SSH 接進來。
  - `verify-security.sh`：實際驗證安全基線，目前 37 項檢查全部通過。
- **瀏覽器信任本機 CA（選用，會修改 keychain，請自行執行）：**

  ```bash
  security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db ~/.config/aiops-ca/ca.crt
  ```

**English**

- **What each step does:**
  - `bootstrap.sh` creates the kind cluster, turns on the audit log, and installs Cilium and Argo CD. Argo CD then deploys everything else wave by wave.
  - `gateway-cert.sh` creates a local CA and a wildcard certificate.
  - `edge.sh` publishes the entry point on 127.0.0.1:443.
  - `ollama-tunnel.sh` brings the inference Mac's Ollama in over SSH.
  - `verify-security.sh` proves the security baseline; all 37 checks currently pass.
- **To let browsers trust the local CA** (optional; it changes your keychain, so run it yourself):

  ```bash
  security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db ~/.config/aiops-ca/ca.crt
  ```

### 4.3 網址與登入 · URLs and logins

| 服務 · Service | URL |
|---|---|
| Argo CD | https://argocd.aiops.localhost |
| Grafana（RAG 儀表板 · RAG dashboard） | https://grafana.aiops.localhost |
| Phoenix | https://phoenix.aiops.localhost |
| LiteLLM（admin UI at `/ui`） | https://litellm.aiops.localhost |
| Temporal UI | https://temporal.aiops.localhost |
| Temporal gRPC（mTLS） | `temporal-api.localhost:443` |
| Prometheus / Alertmanager / Hubble | https://prometheus.aiops.localhost · https://alertmanager.aiops.localhost · https://hubble.aiops.localhost |

**中文：** 帳號密碼都存在 Kubernetes Secret 裡，取得方式見 [access.md](access.md)，本文件不列出任何密碼。
**English:** Credentials live in Kubernetes Secrets; [access.md](access.md) shows how to read them. No password appears in this document.

### 4.4 匯入筆記 · Ingest notes

```bash
cd workers
```

```bash
uv run python -m rag.cli ingest ~/Claude/Learning-Certification --prefix Learning-Certification --dry-run
```

```bash
uv run python -m rag.cli ingest ~/Claude/Learning-Certification --prefix Learning-Certification
```

**中文**

- **匯入範圍：** 只匯入 Git 追蹤的 `.md` 檔，並排除下列檔案：
  - `.ragignore` 列出的路徑
  - 超過 400 KB 的檔案
  - 含有疑似機密的檔案（AWS key、私鑰、token…，只回報規則和行號，不印出內容）
- **先預覽：** `--dry-run` 會列出每個被排除的檔案和原因。
- **重跑很快：** 內容沒變的檔案會略過，全部重跑約 30 秒。
- **同步刪除：** 從 Git 刪除的筆記，也會從資料庫移除（prune）。

**English**

- **What gets ingested:** only Git-tracked `.md` files, excluding:
  - paths listed in `.ragignore`
  - files over 400 KB
  - files with likely secrets (AWS keys, private keys, tokens, …). Only the rule and line are reported, never the value.
- **Preview first:** `--dry-run` lists every excluded file and the reason.
- **Re-runs are fast:** unchanged files are skipped, so a full re-run takes about 30 s.
- **Deletions sync:** notes deleted from Git are pruned from the database.

### 4.5 提問 · Ask

```bash
uv run python -m rag.cli ask "CKA 的 NetworkPolicy 題目要注意什麼？"
```

**中文**

- **回傳內容：** 回答、`[n]` 對應的來源（檔案、標題、相似度分數）和 token 用量。
- **可調參數：**
  - `--top-k`：取幾個片段，預設 6。
  - `--min-score`：拒答門檻，預設 0.55。
- **看過程：**
  - 每一步的執行在 Temporal UI。
  - 檢索到的片段和分數在 Phoenix。
  - 延遲、拒答率、分數分布在 Grafana 的 **RAG assistant** 儀表板。

**English**

- **What you get back:** the answer, the source behind each `[n]` (file, heading, similarity score) and token usage.
- **Options:**
  - `--top-k`: chunks to retrieve, default 6.
  - `--min-score`: refusal threshold, default 0.55.
- **Where to look:**
  - each step: the Temporal UI
  - retrieved chunks and their scores: Phoenix
  - latency, refusal rate and score distribution: the **RAG assistant** dashboard in Grafana

### 4.6 評估 · Evaluate

```bash
uv run --group eval python -m eval.run_eval --dry-run 3
```

```bash
uv run --group eval python -m eval.run_eval --name "my change"
```

```bash
uv run --group eval python -m eval.run_eval --max-per-file 2 --keyword-boost 0.1 --name "rerank"
```

**中文**

- **題庫（`eval/questions.yaml`），共 43 題：**
  - 範圍內的基本題
  - 換句話說的題目
  - 英文題
  - 跨兩份筆記的題目
  - 範圍外題目，以及「看起來相關、其實筆記沒有」的陷阱題
- **評分標準可重現：** 每題可接受的來源由標題規則自動算出，不是人工挑選。
- **評估器：** 6 個程式評估器，不用 LLM 當評審：
  - 行為正確
  - hit@k
  - 來源精確度
  - 跨主題覆蓋
  - 引用格式
  - 拒答正確
- **看結果：** Phoenix → **Datasets** → `rag-notes-eval-<hash>` → **Experiments**。勾兩次實驗按 **Compare**，可以逐題比較。
- **最新數字：** 見 [rag.md](rag.md#evaluation)。

**English**

- **The question set (`eval/questions.yaml`) has 43 questions:**
  - basic in-scope questions
  - paraphrased questions
  - English questions
  - cross-note questions
  - out-of-scope questions, plus near-miss traps that sound related but are not in the notes
- **Reproducible ground truth:** acceptable sources are computed from heading rules, not hand-picked.
- **Evaluators:** six code evaluators, no LLM judge:
  - correct behaviour
  - hit@k
  - source precision
  - topic coverage
  - citation format
  - refusal correctness
- **Where to see results:** Phoenix → **Datasets** → `rag-notes-eval-<hash>` → **Experiments**. Select two runs and use **Compare** for a per-question diff.
- **Latest numbers:** see [rag.md](rag.md#evaluation).

### 4.7 在 Phoenix 使用 Mac mini 模型 · Use the Mac mini models in Phoenix

**中文：** 在 Chat 和 Background 的模型設定、以及 Playground 裡：

1. Provider 選 **Mac mini (LiteLLM)**。
2. 在 **Search or enter model name** 輸入 `qwen3-8b` 或 `qwen3-8b-thinking`。選單只會顯示 OpenAI 的模型名稱，所以要自己輸入。

**English:** In the Chat and Background model settings, and in the playground:

1. Pick the provider **Mac mini (LiteLLM)**.
2. Type `qwen3-8b` or `qwen3-8b-thinking` in **Search or enter model name**. The menu lists only OpenAI model names, so type it yourself.

### 4.8 新增模型或金鑰 · Add a model or a key

**中文**

- **新增模型：** 在 `deploy/platform/litellm/values.yaml` 的 `model_list` 加一筆，然後 commit、push，Argo CD 會自動同步。LiteLLM 設定為 `store_model_in_db: false`，所以模型只能從 Git 新增。
- **新增工作負載的金鑰：**

  ```bash
  scripts/litellm-key.sh <alias> <namespace> <models> <budget-usd> <rpm>
  ```

  金鑰會直接封裝成 SealedSecret，明文不落地。

**English**

- **Add a model:** add an entry to `model_list` in `deploy/platform/litellm/values.yaml`, then commit and push; Argo CD syncs it. LiteLLM runs with `store_model_in_db: false`, so models come only from Git.
- **Add a key for a workload:**

  ```bash
  scripts/litellm-key.sh <alias> <namespace> <models> <budget-usd> <rpm>
  ```

  The key goes straight into a SealedSecret and is never written to disk in plain text.

### 4.9 更新 worker · Update the worker

**中文：** 先跑下面的指令，再把 `deploy/apps/rag-worker/deployment.yaml` 的 image tag 改成新版本，commit 並 push。
**English:** Run the command below, then bump the image tag in `deploy/apps/rag-worker/deployment.yaml`, commit and push.

```bash
scripts/build-workers.sh <tag>
```

**中文：** 這個腳本會執行三件事：
- 跑測試
- build image
- 把 image 載入 kind

**English:** The script does three things:
- runs the tests
- builds the image
- loads the image into kind

---

## 5. 安全重點 · Security highlights

| 中文 | English |
|---|---|
| 入口只綁 127.0.0.1，叢集外一律 TLS | Entry point on loopback only; TLS everywhere outside the cluster |
| 每個 namespace 預設拒絕，逐條放行（例：只有 `rag-worker` 能連 Postgres、不能上網） | Default-deny per namespace with explicit allows (e.g. only `rag-worker` reaches Postgres, and it has no internet egress) |
| Secret 只以 SealedSecret 進 Git；金鑰值從不輸出到 log | Secrets reach Git only as SealedSecrets; key values are never logged |
| 每個工作負載一把 LLM 金鑰，限制模型、預算、rpm（OWASP LLM10） | One LLM key per workload, scoped by model, budget and rpm (OWASP LLM10) |
| 檢索內容在 prompt 中標示為資料而非指令（OWASP LLM01） | Retrieved text is marked as data, not instructions, in the prompt (OWASP LLM01) |
| 匯入前掃描機密，命中即拒絕且不重試 | Secret scan before ingest; a hit is rejected and never retried |
| Falco 執行期偵測，Kyverno/VAP 準入控制，PSA restricted | Falco runtime detection, Kyverno and VAP admission control, PSA restricted |

**中文：** 詳細內容見 [security.md](security.md)。
**English:** Details are in [security.md](security.md).

---

## 6. 目錄結構 · Repository layout

```
cluster/     kind 設定 · kind cluster config
deploy/
  root/      Argo CD app-of-apps
  platform/  共用服務 · shared services (Temporal, observability, LiteLLM, security…)
  apps/      工作負載 · workloads (rag-worker, triage-agent)
workers/     Temporal workers (Python, uv)
  rag/       RAG workflows, activities, chunking, selection, rerank
  eval/      評估集與實驗 · eval set and experiment runner
  tests/     單元與 workflow 測試 · unit and workflow tests
docs/        設計文件與 ADR · design docs and ADRs
scripts/     bootstrap、憑證、金鑰、驗證 · bootstrap, certificates, keys, verification
```

## 7. 延伸閱讀 · Further reading

| 文件 · Document | 內容 · Content |
|---|---|
| [rag.md](rag.md) | RAG 設計、匯入規則、評估 · RAG design, ingest rules, evaluation |
| [access.md](access.md) | 網址、登入、入口安全 · URLs, logins, entry-point security |
| [security.md](security.md) | 安全基線與驗證 · Security baseline and verification |
| [capacity.md](capacity.md) | 資源規劃 · Capacity sizing |
| [roadmap.md](roadmap.md) | 後續計畫 · What comes next |
