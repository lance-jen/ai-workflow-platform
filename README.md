# AI Workflow Platform

[![ci](https://github.com/lance-jen/ai-workflow-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/lance-jen/ai-workflow-platform/actions/workflows/ci.yml)

> 完整的中英對照介紹、使用說明與架構圖：[docs/overview.md](docs/overview.md)
> Full bilingual overview, user guide and architecture diagrams: [docs/overview.md](docs/overview.md)

一個在筆電上建置、以 GitOps 管理的本機平台，用來執行可靠的 AI workflow：
A local, GitOps-managed platform for durable AI workflows, built entirely on a laptop:

| 中文 | English |
|---|---|
| **Temporal** 負責可靠執行：重試、逾時、人工核准、完整歷史 | **Temporal** for durable execution: retries, timeouts, human-in-the-loop approval, full history |
| **Kubernetes (kind) + Argo CD** 負責 GitOps 交付 | **Kubernetes (kind) + Argo CD** for GitOps delivery |
| **Ollama** 跑在第二台 Mac 上（經 SSH tunnel），前面是 **LiteLLM** gateway，換成 Amazon Bedrock 只要改設定 | **Ollama** on a second Mac (over an SSH tunnel) behind a **LiteLLM** gateway, so swapping in Amazon Bedrock is a config change |
| **OpenTelemetry GenAI 指標**，搭配 Prometheus、Grafana、Loki、Phoenix 做 AI 可觀測性，資源規劃見 [docs/capacity.md](docs/capacity.md) | **OpenTelemetry GenAI metrics** with Prometheus, Grafana, Loki and Phoenix for AI observability; sizing in [docs/capacity.md](docs/capacity.md) |
| **縱深防禦**：audit log、Cilium 網路政策與 WireGuard、Pod Security Admission、ValidatingAdmissionPolicy、Falco、Sealed Secrets、最小權限 agent RBAC、OWASP LLM Top 10 緩解，見 [docs/security.md](docs/security.md) | **Defense in depth**: audit logging, Cilium network policy and WireGuard, Pod Security Admission, ValidatingAdmissionPolicy, Falco, Sealed Secrets, least-privilege agent RBAC, OWASP LLM Top 10 mitigations; see [docs/security.md](docs/security.md) |

### 亮點 · Highlights

| 中文 | English |
|---|---|
| **SRE 告警分流 agent**：告警 → 唯讀蒐證 → RAG 查 runbook → LLM 診斷 → 確定性 policy → 人工核准（核准頁或 Slack 卡片，[docs/chatops.md](docs/chatops.md)）→ 修復 → 驗證 → 事後報告（[docs/triage-agent.md](docs/triage-agent.md)）；評估集：錯誤建議送到核准 0/63（[docs/triage-eval.md](docs/triage-eval.md)） | **SRE alert-triage agent**: alert → read-only evidence → runbook retrieval → LLM diagnosis → deterministic policy → human approval (approval page or Slack card, [docs/chatops.md](docs/chatops.md)) → remediation → verification → postmortem draft ([docs/triage-agent.md](docs/triage-agent.md)); eval set: 0/63 wrong actions reaching approval ([docs/triage-eval.md](docs/triage-eval.md)) |
| **維運 MCP 工具**：OpenCode 等 MCP client 透過 `mcp.aiops.localhost` 查 Pod、log、PromQL、runbook、Ollama 主機健康；重啟、刪 Pod、重啟 Ollama（Ansible）只能「提出請求」，走同一個分流 workflow 等人核准（[docs/mcp.md](docs/mcp.md)） | **Ops MCP tools**: OpenCode and other MCP clients read Pods, logs, PromQL, runbooks and Ollama host health through `mcp.aiops.localhost`; restarts, Pod deletes and an Ollama restart (Ansible) can only be requested and go through the same triage workflow and human approval ([docs/mcp.md](docs/mcp.md)) |
| **SLO 與燃燒率告警**（promtool 單元測試）、**分散式 tracing**（Tempo、tail sampling、exemplar）、AI Ops 儀表板 | **SLOs with burn-rate alerts** (promtool-tested), **distributed tracing** (Tempo, tail sampling, exemplars), an AI Ops dashboard |
| **供應鏈**：CI 釘選 SHA、Trivy、SBOM、cosign keyless 簽章、Kyverno 驗證（[docs/supply-chain.md](docs/supply-chain.md)） | **Supply chain**: SHA-pinned CI, Trivy, SBOM, cosign keyless signing, Kyverno verification ([docs/supply-chain.md](docs/supply-chain.md)) |
| Demo 腳本與面試重點：[docs/demo.md](docs/demo.md) | Demo script and interview notes: [docs/demo.md](docs/demo.md) |

> 狀態：平台、可觀測性、LiteLLM、RAG 助理和告警分流 agent（M1–M3）已運作並驗證；下一步是 GitOps PR 修復（M4）。見 [docs/roadmap.md](docs/roadmap.md)。
> Status: platform, observability, LiteLLM, the RAG assistant and the alert-triage agent (M1–M3) run and are verified; GitOps-PR remediation (M4) is next. See [docs/roadmap.md](docs/roadmap.md).

## 架構 · Architecture

架構圖見 [docs/architecture.md](docs/architecture.md)（系統全貌、安全分層、Temporal 信任鏈、可觀測性、GitOps 交付）；問答與匯入流程見 [docs/overview.md](docs/overview.md)。
Architecture diagrams are in [docs/architecture.md](docs/architecture.md) (system overview, security layers, Temporal trust chain, observability, GitOps delivery); the ask and ingest flows are in [docs/overview.md](docs/overview.md).

```
bootstrap.sh  kind（無 kindnet、無 kube-proxy · no kindnet, no kube-proxy）-> audit log -> Cilium -> namespaces (PSA) -> Argo CD

GitHub repo（唯一事實來源 · source of truth）
  └─ Argo CD app-of-apps（sync waves；AppProject "platform" 與 "apps"）
       -10..-1  AppProjects、Gateway API CRDs、Cilium、安全基線 · security baseline
       0..1     admission policies、Kyverno、Sealed Secrets、CNPG operator、Falco、Gateway、kube-prometheus-stack
       2..3     Postgres、Loki、OTel Collector、Phoenix、Temporal、Alloy、dashboards
       4        LiteLLM、rag-worker、rag-api、triage-agent、shop-api (demo)
       5        Open WebUI

kind cluster "aiops" --(ExternalName "ollama")--> 筆電 · laptop 127.0.0.1:11434 --SSH--> Mac mini (Ollama)
```

## 工作負載 · Workloads

1. **學習筆記 RAG 助理 · Study-notes RAG assistant**（運作中 · running，[docs/rag.md](docs/rag.md)）
   - Temporal workflow 把 Markdown 筆記匯入 pgvector，回答時附引用；筆記沒涵蓋的問題不呼叫 LLM 直接拒答；Phoenix 評估集量測品質。
   - Temporal workflows ingest Markdown notes into pgvector and answer with citations; questions the notes do not cover are refused without calling the LLM; a Phoenix evaluation set measures quality.
2. **Open WebUI 聊天入口 · Open WebUI chat front end**（運作中 · running，[docs/open-webui.md](docs/open-webui.md)）
   - 員工在 `https://chat.aiops.localhost` 聊天：一般問題走 LiteLLM；選「notes-rag」模型時，rag-api 的 OpenAI 相容 API 為每個問題啟動一個 Temporal `AskWorkflow`，答案附出處。2026-12-17 取代 Dify（[ADR 0005](docs/adr/0005-open-webui-replaces-dify.md)）。
   - Staff chat at `https://chat.aiops.localhost`: general questions go to LiteLLM; the "notes-rag" model makes rag-api's OpenAI-compatible API start one Temporal `AskWorkflow` per question, answered with citations. Replaced Dify on 2026-12-17 ([ADR 0005](docs/adr/0005-open-webui-replaces-dify.md)).
3. **Kubernetes 告警分流 agent · Kubernetes alert-triage agent**（運作中 M1–M3 · running M1–M3）
   - Alertmanager webhook 啟動 Temporal workflow，agent 用唯讀工具調查，任何修復動作都要在 `https://triage.aiops.localhost` 人工核准；`scripts/chaos.sh` 注入故障示範。
   - An Alertmanager webhook starts a Temporal workflow, the agent investigates with read-only tools, and any remediation waits for human approval at `https://triage.aiops.localhost`; `scripts/chaos.sh` injects faults for the demo.
   - 規格 · Spec: [docs/triage-agent.md](docs/triage-agent.md)

## 前置需求 · Prerequisites

| 工具 · Tool | 用途 · Purpose |
|---|---|
| Docker Desktop（記憶體 ≥ 10 GB · ≥ 10 GB memory） | kind 節點 · kind nodes |
| kind, kubectl, helm | 叢集與 chart · cluster and charts |
| argocd, kubeseal | GitOps 與 secret · GitOps and secrets |
| temporal | 本機開發伺服器與 CLI · local dev server and CLI |
| ollama | 本機或推論節點上的 LLM 與 embedding · LLM and embeddings, local or on the inference node |
| uv, Python 3.12 | worker |

一次檢查全部 · Check everything with:

```bash
./scripts/check-prereqs.sh
```

## 建立 · Bootstrap

```bash
./scripts/set-repo-url.sh https://github.com/<you>/ai-workflow-platform.git
```

```bash
./scripts/bootstrap.sh
```

**中文：** `bootstrap.sh` 會：
- 建立 `aiops` kind 叢集。
- 開啟 API server audit。
- 安裝 Cilium 和 Argo CD。

repo URL 設好並 push 後，它也會註冊 root app-of-apps。接著確認 Pod 能連到 GitHub 和 Ollama 主機：

**English:** `bootstrap.sh`:
- creates the `aiops` kind cluster
- turns on API server auditing
- installs Cilium and Argo CD

Once the repo URL is set and pushed, it also registers the root app-of-apps. Then confirm Pods can reach GitHub and the Ollama host:

```bash
./scripts/check-cluster-dns.sh
```

驗證安全基線是否如設計運作 · Prove the security baseline behaves as designed:

```bash
./scripts/verify-security.sh
```

## 存取 · Access

**中文：**
- **入口：** 所有 UI 和 API 都經 Cilium Gateway 提供在 `https://<service>.aiops.localhost`，只綁 127.0.0.1。
- **包含的服務：** Argo CD、Grafana、Phoenix、LiteLLM、Temporal（UI 與 gRPC）、Prometheus、Alertmanager、Hubble。
- **細節：** 網址、登入方式和安全模型見 [docs/access.md](docs/access.md)。

**English:**
- **Entry point:** every UI and API is served at `https://<service>.aiops.localhost` through the Cilium Gateway, bound to 127.0.0.1 only.
- **Services:** Argo CD, Grafana, Phoenix, LiteLLM, Temporal (UI and gRPC), Prometheus, Alertmanager, Hubble.
- **Details:** URLs, logins and the security model are in [docs/access.md](docs/access.md).

## 目錄結構 · Repository layout

```
cluster/     kind 叢集設定 · kind cluster config
deploy/      Argo CD 監看的 GitOps manifest · GitOps manifests watched by Argo CD
  root/      app-of-apps
  platform/  共用服務 · shared services (Temporal, observability, LiteLLM, ...)
  apps/      我們的工作負載 · our workloads
workers/     Temporal workers (Python, uv)
docs/        設計文件、路線圖與 ADR · design docs, roadmap and ADRs
scripts/     前置檢查、bootstrap、憑證、金鑰、驗證 · prerequisite check, bootstrap, certificates, keys, verification
```
