# Demo 腳本與履歷重點 · Demo script and resume points

## 30 秒介紹 · 30-second pitch

| 中文 | English |
|---|---|
| 我在筆電上用 GitOps 建了一個企業內部 AI 平台的縮小版：Temporal 負責可靠執行，LiteLLM 統一管模型，所有東西由 Argo CD 從 Git 部署。上面跑兩個應用：一個有引用來源的文件問答（RAG），一個會調查 Kubernetes 告警、提出修復建議、等人核准才動手的 SRE agent。重點不是 AI 本身，而是把 AI 當成正式服務來營運：SLO、分散式 tracing、最小權限、供應鏈簽章。 | I built a laptop-sized internal AI platform, delivered by GitOps: Temporal for durable execution, LiteLLM as the model gateway, Argo CD deploying everything from Git. It runs two workloads: a document Q&A service with citations (RAG), and an SRE agent that investigates Kubernetes alerts, proposes a fix and acts only after a human approves. The point is not the AI itself but operating it like a production service: SLOs, distributed tracing, least privilege, signed supply chain. |

## 5 分鐘 demo · 5-minute demo

開始前：`scripts/chaos.sh reset`，打開 Grafana「AI Ops Overview」、`https://triage.aiops.localhost`、Temporal UI。
Before: `scripts/chaos.sh reset`; open Grafana "AI Ops Overview", `https://triage.aiops.localhost` and the Temporal UI.

| # | 動作 · Do | 要講的 · Say |
|---|---|---|
| 1 | 在 Open WebUI 選「notes-rag」問一個問題 · ask a question in Open WebUI with the "notes-rag" model | 每個請求都是一個 Temporal workflow：改寫查詢 → 檢索 → 生成，失敗會重試，歷史是加密的。 · Every request is a Temporal workflow: rewrite → retrieve → generate, with retries and encrypted history. |
| 2 | Grafana AI Ops Overview：點延遲圖上的 exemplar · click an exemplar on the latency panel | 指標上的點直接跳到那一個請求的 trace（Tempo），再跳到同一個 trace id 的 log（Loki）。 · A point on the metric opens that request's trace in Tempo, then its logs in Loki by trace id. |
| 3 | 同一頁看 SLO 和燃燒率 · SLO and burn rate on the same page | 99 % 可用、95 % 在 40 秒內；multi-window burn-rate 告警，用 promtool 寫單元測試。 · 99 % availability, 95 % within 40 s; multi-window burn-rate alerts with promtool unit tests. |
| 4 | `scripts/chaos.sh stuck` | 注入故障：程序死結，readiness 失敗。 · Inject a fault: the process deadlocks and fails readiness. |
| 5 | 約 3 分鐘後打開 triage 頁 · open the triage page after ~3 min | 告警 → webhook → workflow；agent 用唯讀權限收集證據、查 runbook，LLM 只能從固定清單選動作，目標由告警標籤決定。 · Alert → webhook → workflow; the agent gathers evidence read-only and searches runbooks; the LLM only picks from a fixed action list, and the target comes from alert labels. |
| 6 | 貼上個人核准金鑰按 Approve（`scripts/copy-secret.sh apps triage-approvers oncall-1`）· approve with a personal approver key | 核准才動手，紀錄的核准人由金鑰決定；執行動作的是另一個 Pod、另一個 ServiceAccount，它連不到 LLM。 · Nothing happens until approval, and the recorded approver is the key's owner; the action runs in another Pod with another ServiceAccount that cannot reach the LLM. |
| 7 | 5 分鐘後看報告 · read the report after 5 min | 驗證告警解除，產出事後報告草稿（時間軸、證據、決策）。 · It verifies the alert cleared and drafts a postmortem (timeline, evidence, decisions). |
| 8 | `scripts/chaos.sh protected` | 目標是平台元件 → policy 擋下，只升級不動手。 · The target is a platform component → policy blocks it; escalate only. |

### 實測結果（2026-12-16）· Measured run (2026-12-16)

| 情境 · Scenario | 結果 · Result |
|---|---|
| `stuck`（run `triage-126035cf87d2d261-20261216152431322`） | 注入後約 3 分鐘告警觸發；LLM 約 25 秒診斷為死結並提出 `restart_deployment`（high），引用 5 筆證據與 `deployment-unavailable.md`。核准後 1 秒內重啟，80 秒後 Alertmanager 回報解除，5 分鐘驗證通過：**remediated**。 · The alert fired ~3 min after injection; the LLM diagnosed a deadlock in ~25 s and proposed `restart_deployment` (high), citing 5 evidence items and `deployment-unavailable.md`. The restart ran within 1 s of approval, Alertmanager reported resolved 80 s later, and the 5-minute verify passed: **remediated**. |
| `protected`（目標 rag-worker） | LLM 提出 `rollback_deployment`；policy 以兩個理由拒絕（設定類動作需 PR、目標在保護清單）→ **escalated**，沒有任何動作。 · The LLM proposed `rollback_deployment`; policy denied it for two reasons (config action needs a PR, protected target) → **escalated**, no action taken. |
| 核准前告警自行解除 · Alert cleared before approval | **resolved_itself**，沒有動手。 · **resolved_itself**, no action taken. |

## 面試常問的取捨 · Trade-offs interviewers ask about

| 問題 · Question | 回答重點 · Answer |
|---|---|
| 為什麼用 Temporal 不用 n8n 或直接呼叫？ · Why Temporal, not n8n or direct calls? | LLM 慢又常失敗；Temporal 給重試、逾時、等人核准（4 小時也不佔資源）和完整稽核歷史（ADR 0001）。 · LLM calls are slow and flaky; Temporal gives retries, timeouts, cheap long waits for approval and a full audit history (ADR 0001). |
| LLM 被 prompt injection 怎麼辦？ · Prompt injection? | LLM 不選目標、只選 enum 動作；證據必須真的存在；policy 是程式碼；讀 log 的 Pod 沒有寫入權限。 · The LLM never picks the target, only an enum action; cited evidence must exist; policy is code; the Pod reading logs has no write token. |
| 為什麼設定類修復走 PR？ · Why config fixes via PR? | Argo CD selfHeal 會把 kubectl 改的東西改回去；寫進 Git 才有 review 和稽核（ADR 0004）。 · Argo CD selfHeal reverts kubectl changes; Git gives review and audit (ADR 0004). |
| Tail sampling 的代價？ · Cost of tail sampling? | 錯誤和慢的 trace 全留、正常的留 20 %；RED 指標在取樣前算，所以不失真；限制是要單一 collector 或依 trace id 分流。 · All error and slow traces kept, 20 % of the rest; RED metrics are computed before sampling so they stay exact; it needs one collector or trace-id load balancing. |
| 本機簽章怎麼驗？ · Signing locally? | CI 用 cosign keyless 簽 GHCR 映像；Kyverno 驗簽章者身分。kind 用本機映像，所以先 Audit。 · CI signs GHCR images with cosign keyless; Kyverno checks the signer identity. kind uses local images, so it runs in Audit. |

## 履歷條列 · Resume bullets

| 中文 | English |
|---|---|
| 以 Kubernetes、Argo CD（app-of-apps、sync waves）和 Temporal 建置 GitOps 管理的內部 AI 平台，含 RAG 文件問答與 LLM gateway（LiteLLM，每個服務獨立 virtual key、預算與限流）。 | Built a GitOps-managed internal AI platform on Kubernetes, Argo CD (app-of-apps, sync waves) and Temporal, with a RAG document Q&A service and an LLM gateway (LiteLLM, per-service virtual keys, budgets and rate limits). |
| 設計並實作 SRE 告警分流 agent：Alertmanager → Temporal workflow，唯讀蒐證、RAG 查 runbook、LLM 結構化診斷、確定性 policy、人工核准後才執行修復並自動驗證；讀與寫分在不同 ServiceAccount 與 NetworkPolicy。 | Designed and built an SRE alert-triage agent: Alertmanager → Temporal workflow with read-only evidence gathering, runbook retrieval, structured LLM diagnosis, deterministic policy, and human-approved remediation with automatic verification; reads and writes run under separate ServiceAccounts and NetworkPolicies. |
| 以 OpenTelemetry 建立端到端分散式 tracing（Open WebUI → API → Temporal → LLM），Tempo tail sampling、span metrics 與 exemplar，trace 與 log 互相跳轉。 | Instrumented end-to-end distributed tracing with OpenTelemetry (Open WebUI → API → Temporal → LLM): Tempo with tail sampling, span metrics and exemplars, and two-way trace-log links. |
| 定義 SLO 並實作 multi-window multi-burn-rate 告警，以 promtool 單元測試；建立 AI Ops 儀表板（SLO、延遲分段、token 成本）。 | Defined SLOs with multi-window, multi-burn-rate alerts unit-tested by promtool, and an AI Ops dashboard (SLOs, per-hop latency, token cost). |
| 實作縱深防禦與供應鏈安全：Cilium 零信任網路、mTLS 與 payload 加密、Sealed Secrets、PII 遮罩、GitHub Actions（SHA 釘選、Trivy、SBOM、cosign keyless 簽章）與 Kyverno 映像驗證。 | Implemented defense in depth and supply-chain security: Cilium zero-trust networking, mTLS and payload encryption, Sealed Secrets, PII masking, GitHub Actions (SHA pinning, Trivy, SBOM, cosign keyless signing) and Kyverno image verification. |
