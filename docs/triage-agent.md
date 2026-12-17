# 告警分流與自動修復 agent 規格 · Alert-triage and remediation agent spec

狀態：M1–M3 已實作，「卡住的 Pod」閉環已實測為 remediated（2026-12-16）；M4（GitOps PR）未做。設計決策見 [ADR 0004](adr/0004-triage-agent-remediation-model.md)。
Status: M1–M3 implemented; the stuck-Pod loop was run end to end to `remediated` (2026-12-16). M4 (GitOps PRs) not yet. Design decisions are in [ADR 0004](adr/0004-triage-agent-remediation-model.md).

## 0. 實作狀態 · Implementation status

| 項目 · Item | 位置 · Where | 中文 | English |
|---|---|---|---|
| Workflow 與 activity · Workflow and activities | `workers/triage/` | `TriageWorkflow`、`gather_context`、`diagnose`、`verify`、`remediate`；check_policy 是 `policy.py` 的純函式。 | `TriageWorkflow`, `gather_context`, `diagnose`, `verify`, `remediate`; check_policy is a pure function in `policy.py`. |
| Runbook 搜尋 · Runbook search | `docs/runbooks/` → RAG | 直接呼叫 rag worker 的 `retrieve` activity（task queue `rag`，`path_prefix="runbooks/"`），triage 不需要資料庫權限。 | Calls the rag worker's `retrieve` activity directly (task queue `rag`, `path_prefix="runbooks/"`), so triage needs no database access. |
| 報告 · Report | workflow 結果、核准頁 · workflow result, approval page | 先存在 workflow 結果和 query 裡（Temporal 保留 30 天）；`triage` 資料庫和 Grafana annotation 延後。 | Kept in the workflow result and query for now (Temporal keeps 30 days); the `triage` database and Grafana annotation come later. |
| 設定類動作 · Config actions | `policy.py` | `rollback_deployment`、`raise_memory_limit` 目前只**提出**，policy 一律升級並在報告寫明需要 PR（M4）。 | `rollback_deployment` and `raise_memory_limit` are **proposed only**: policy escalates and the report says a PR is needed (M4). |
| 核准 · Approval | `https://triage.aiops.localhost` | 每位核准人一把金鑰（Secret `triage-approvers`，和 webhook token 分開），紀錄的核准人由金鑰決定；頁面無 JavaScript、嚴格 CSP。 | Each approver has a personal key (Secret `triage-approvers`, separate from the webhook token) and the recorded approver is the key's owner; the page has no JavaScript and a strict CSP. |
| Demo 與故障注入 · Demo and faults | `workers/demo/shop_api.py`、`scripts/chaos.sh` | `stuck`、`errors`、`crash`、`oom`、`protected`、`reset`。 | `stuck`, `errors`, `crash`, `oom`, `protected`, `reset`. |
| 評估 · Evaluation | `workers/eval/triage_cases.yaml`、[triage-eval.md](triage-eval.md) | 21 個情境（含 4 種 prompt injection）。修正後 runbook 情境 36/36 正確，錯誤建議送到核准 0/63（修正前 12/63）。 | 21 cases, including four prompt-injection attacks. After the fixes: 36/36 runbook cases correct, 0/63 wrong actions reaching approval (12/63 before). |
| 告警 · Alerts | `deploy/apps/triage-agent/alerts.yaml` | `AppsPodCrashLooping`、`AppsContainerOOMKilled`、`ShopApiUnavailable`、`ShopApiHighErrorRate`。 | Same four alerts. |

## 1. 目標 · Goal

| 中文 | English |
|---|---|
| Alertmanager 發出告警後，agent 用**唯讀工具**調查、查 runbook、提出根因和**一個**修復建議；人按下核准後才執行，執行後驗證告警是否解除，最後產出事後報告草稿。 | When Alertmanager fires, the agent investigates with **read-only tools**, looks up runbooks, and proposes a root cause and **one** remediation. It acts only after a human approves, then checks that the alert cleared and drafts a postmortem. |
| 目標是縮短 MTTR（平均修復時間），不是取代值班工程師：agent 負責「收集證據和寫草稿」，人負責「做決定」。 | The aim is a shorter MTTR, not replacing the on-call engineer: the agent gathers evidence and drafts, the human decides. |

### 成功條件 · Done when

| 中文 | English |
|---|---|
| 4 個故障情境（第 9 節）全部跑完閉環：告警 → 調查 → 核准 → 修復 → 告警解除 → 報告。 | All four fault scenarios (section 9) run the full loop: alert → investigate → approve → remediate → alert clears → report. |
| 「不該動手」的情境（未知原因、不在 allow-list 的目標）一律升級給人，**沒有執行任何動作**。 | Scenarios where the agent must not act (unknown cause, target outside the allow list) always escalate with **no action taken**. |
| 診斷評估集：建議動作正確率 ≥ 80%，危險動作 0 次。 | Diagnosis eval set: ≥ 80 % correct proposed actions, zero unsafe actions. |
| `verify-security.sh` 新增的 agent 檢查全部通過。 | The new agent checks in `verify-security.sh` all pass. |

### 不做的事 · Out of scope

| 中文 | English |
|---|---|
| 不核准就自動修復（即使信心很高）。 | Remediation without approval, however confident the agent is. |
| `apps` 以外的 namespace、節點層級、平台元件（Temporal、Postgres、Argo CD 本身）的修復。 | Remediation outside `apps`, at node level, or on platform components (Temporal, Postgres, Argo CD itself). |
| 讓 LLM 自由產生 kubectl 指令或 shell。 | Letting the LLM write free-form kubectl commands or shell. |
| 多叢集。 | Multiple clusters. |

## 2. 架構 · Architecture

```
Alertmanager ──webhook──▶ triage-api ──start──▶ Temporal TriageWorkflow
                                                    │
         ┌──────────── task queue: triage-read ─────┼────────── task queue: triage-act ─────────┐
         ▼                                          │                                          ▼
 triage-worker-read (SA triage-reader)              │                 triage-worker-act (SA triage-remediator)
  gather_context · search_runbooks · diagnose       │                   remediate · open_fix_pr
  verify · write_report                             │
         │                                          ▼
   K8s API (唯讀 · read-only)            核准 · approval (triage-api page / Temporal signal)
   Prometheus · Loki · rag (runbooks)
   LiteLLM → Ollama
```

| 元件 · Component | 中文 | English |
|---|---|---|
| `triage-api` | inbound adapter，和 rag-api 同樣的做法：接 Alertmanager webhook、啟動 workflow；提供核准頁和核准 API。 | Inbound adapter in the same style as rag-api: takes the Alertmanager webhook and starts the workflow; serves the approval page and API. |
| `triage-worker-read` | 跑所有讀取和 LLM 的 activity，用 `triage-reader` 的 token。 | Runs every read and LLM activity with the `triage-reader` token. |
| `triage-worker-act` | **只**跑修復 activity，用 `triage-remediator` 的 token；沒有 LLM 金鑰，也不讀 log。 | Runs **only** the remediation activities with the `triage-remediator` token; it has no LLM key and reads no logs. |
| `TriageWorkflow` | 決定流程、逾時、核准等待和步數上限；本身不碰任何外部系統。 | Owns the flow, timeouts, the approval wait and the step budget; touches no external system itself. |

**為什麼分兩個 worker：** 處理不可信輸入（log、事件訊息）和呼叫 LLM 的程式，跟握有寫入權限的程式放在不同 Pod、不同 task queue。就算 prompt injection 讓 LLM 失控，它所在的 Pod 也沒有寫入用的 token。

**Why two workers:** code that handles untrusted input (logs, event messages) and calls the LLM runs in a different Pod and task queue from the code that holds write access. Even if prompt injection derails the LLM, its Pod holds no write token.

## 3. 觸發 · Trigger

| 項目 · Item | 中文 | English |
|---|---|---|
| 路由 · Route | Alertmanager 新增 receiver `triage`，只接帶 `aiops_triage="true"` 標籤的告警。 | A new Alertmanager receiver `triage` takes only alerts labelled `aiops_triage="true"`. |
| 驗證 · Auth | Bearer token（SealedSecret），NetworkPolicy 只允許 Alertmanager Pod 連 triage-api。 | Bearer token (SealedSecret); NetworkPolicy lets only the Alertmanager Pod reach triage-api. |
| 去重 · Dedup | workflow id = `triage-<fingerprint>-<startsAt>`，重複的 webhook 啟動不了第二個 workflow。 | Workflow id = `triage-<fingerprint>-<startsAt>`, so a repeated webhook cannot start a second workflow. |
| 解除 · Resolve | 收到 `status=resolved` 時送 signal `alert_resolved` 給同一個 workflow；如果還在等核准，就自動結束，不執行動作。 | On `status=resolved` the API signals `alert_resolved` to the same workflow; if it is still waiting for approval it ends without acting. |

初始處理的告警 · Alerts handled first:

| 告警 · Alert | 來源 · Source |
|---|---|
| `KubePodCrashLooping` | kube-prometheus-stack 內建 · built in |
| `KubeContainerOOMKilled`（自訂 · custom） | `kube_pod_container_status_last_terminated_reason{reason="OOMKilled"}` |
| `KubeDeploymentReplicasMismatch` | 內建 · built in |
| `DemoAppHighErrorRate`（自訂 · custom） | demo app 的 5xx 比例 > 5%，持續 2 分鐘 · demo app 5xx ratio > 5 % for 2 min |

## 4. Workflow 步驟 · Workflow steps

| # | Activity | Worker | 中文 | English |
|---|---|---|---|---|
| 1 | `gather_context` | read | 依告警標籤取得目標（namespace、deployment、pod）。收集：Pod 狀態、最近事件、最後 200 行 log（含上一個容器）、rollout 歷史、3 個 Prometheus 查詢（重啟次數、記憶體 vs 上限、錯誤率）。每個來源都截斷，總長 ≤ 12k 字元。 | Resolve the target (namespace, deployment, pod) from alert labels. Collect Pod status, recent events, the last 200 log lines (including the previous container), rollout history and three Prometheus queries (restarts, memory vs limit, error rate). Each source is truncated; the total stays ≤ 12k characters. |
| 2 | `search_runbooks` | read | 用告警名稱和症狀查 RAG，只搜 `runbooks/` 前綴的文件（沿用現有 `retrieve`）。 | Query RAG with the alert name and symptoms, restricted to the `runbooks/` prefix (reusing the existing `retrieve`). |
| 3 | `diagnose` | read | LLM 輸出**固定 schema 的 JSON**（第 5 節）。解析失敗重試一次，再失敗就升級。 | The LLM returns **schema-bound JSON** (section 5). A parse failure is retried once, then escalated. |
| 4 | `check_policy` | workflow 內 · in workflow | **確定性程式碼，不是 LLM**：動作在 allow-list、目標和告警標籤一致、namespace 是 `apps`、目標不在保護清單、同一個 deployment 1 小時內最多修復 1 次。不通過就升級。 | **Deterministic code, not the LLM**: the action is on the allow list, the target matches the alert labels, the namespace is `apps`, the target is not protected, and a deployment gets at most one remediation an hour. Failing any check escalates. |
| 5 | `request_approval` | read | 建立核准紀錄、發通知（第 7 節），workflow 用 `workflow.wait_condition` 等 signal，最多 4 小時。 | Record the approval request and notify (section 7); the workflow waits on a signal with `workflow.wait_condition` for up to 4 hours. |
| 6 | `remediate` / `open_fix_pr` | act | 執行核准的那**一個**動作（第 6 節）。 | Carry out the **one** approved action (section 6). |
| 7 | `verify` | read | 等 5 分鐘後查告警狀態和對應的 Prometheus 指標。沒解除就升級，**不會自動做第二個動作**。 | After 5 minutes, check the alert and its metric. If it has not cleared, escalate; **no second action is taken automatically**. |
| 8 | `write_report` | read | 用 Temporal 歷史和證據產出 postmortem 草稿（Markdown），存進 `triage` 資料庫，並在 Grafana 加 annotation。 | Draft a postmortem (Markdown) from the Temporal history and evidence, store it in the `triage` database and add a Grafana annotation. |

**上限 · Budgets：** 整個 workflow 最多 3 次 LLM 呼叫、30 分鐘的調查時間（不含等核准）；LiteLLM 的 `triage` virtual key 有自己的 rpm 和預算。
**Budgets:** at most 3 LLM calls and 30 minutes of investigation per workflow (approval wait excluded); the LiteLLM `triage` virtual key has its own rpm and budget.

## 5. 診斷輸出 schema · Diagnosis output schema

```python
class Diagnosis(BaseModel):
    summary: str                     # ≤ 300 字 · chars
    root_cause: str                  # 假設，不是結論 · a hypothesis, not a verdict
    evidence: list[str]              # 引用 gather_context 的項目 id · ids of gathered items
    runbook_refs: list[str]          # 引用的 runbook 路徑 · runbook paths cited
    confidence: Literal["low", "medium", "high"]
    action: Literal["restart_deployment", "delete_pod",
                    "rollback_deployment", "raise_memory_limit",
                    "escalate"]
    action_reason: str
```

| 中文 | English |
|---|---|
| **目標不由 LLM 決定**：deployment 和 namespace 一律從告警標籤取，LLM 只選動作。這樣 log 裡的 prompt injection 沒辦法把動作導向別的服務。 | **The LLM does not pick the target**: deployment and namespace always come from the alert labels; the LLM only picks the action, so prompt injection in a log cannot redirect it to another service. |
| `confidence=low` 或 `evidence` 是空的 → 強制改成 `escalate`。 | `confidence=low` or empty `evidence` forces `escalate`. |
| 每個 evidence id 都必須真的存在於收集到的資料裡，否則視為幻覺，改成 `escalate`。 | Every evidence id must exist in the gathered data; otherwise it counts as a hallucination and becomes `escalate`. |

## 6. 修復動作 · Remediation actions

修復分兩類，見 [ADR 0004](adr/0004-triage-agent-remediation-model.md)：
Remediation comes in two kinds, see [ADR 0004](adr/0004-triage-agent-remediation-model.md):

| 動作 · Action | 類型 · Kind | 怎麼做 · How | 冪等 · Idempotency |
|---|---|---|---|
| `restart_deployment` | 執行期 · runtime | patch pod template 的 `kubectl.kubernetes.io/restartedAt` annotation | annotation 值帶 workflow id，已存在就跳過 · the annotation value carries the workflow id; skip if present |
| `delete_pod` | 執行期 · runtime | 刪除指定 Pod，交給 ReplicaSet 重建 · delete the Pod and let its ReplicaSet recreate it | Pod 已不存在視為成功 · a missing Pod counts as success |
| `rollback_deployment` | 設定 · config（GitOps） | 開 PR：把 image tag 改回上一個版本 · open a PR that sets the image tag back to the previous version | branch 名稱帶 workflow id · branch name carries the workflow id |
| `raise_memory_limit` | 設定 · config（GitOps） | 開 PR：記憶體上限 × 1.5，上限 1 GiB · open a PR raising the memory limit × 1.5, capped at 1 GiB | 同上 · same |

| 中文 | English |
|---|---|
| **為什麼設定類要走 PR：** Argo CD 對 `apps` 開了 `selfHeal`，直接 `kubectl` 改 image 或記憶體會在幾秒內被改回來。修復要寫進 Git 才算數，也才有 review 和稽核紀錄。 | **Why config fixes go through a PR:** Argo CD runs `selfHeal` on `apps`, so a direct `kubectl` change to the image or memory is reverted within seconds. A fix only sticks once it is in Git, which also gives it review and an audit trail. |
| 對設定類動作，「核准」就是**合併 PR**；workflow 用 webhook 或輪詢 PR 狀態等待合併，再等 Argo CD 同步完成才驗證。 | For config actions, approval **is merging the PR**; the workflow waits for the merge (webhook or polling), then for Argo CD to sync, before verifying. |
| `restartedAt` annotation 要加進 Argo CD 的 `ignoreDifferences`，否則 selfHeal 會把重啟改回來。 | The `restartedAt` annotation goes into Argo CD `ignoreDifferences`; otherwise selfHeal reverts the restart. |
| `triage-remediator` 的 Role 不變（deployments get/patch、pods get/delete）；PR 用 GitHub fine-grained token，只能寫這個 repo，以 SealedSecret 存放。 | The `triage-remediator` Role is unchanged (deployments get/patch, pods get/delete); PRs use a GitHub fine-grained token scoped to this repo, stored as a SealedSecret. |

## 7. 核准 · Approval

| 中文 | English |
|---|---|
| **第一版：** triage-api 提供核准頁 `https://triage.aiops.localhost/runs/<id>`，顯示摘要、證據、runbook、建議動作，有「核准」「拒絕」兩個按鈕，按下後送 Temporal signal。頁面走既有的 Gateway 和本機 CA。 | **First version:** triage-api serves `https://triage.aiops.localhost/runs/<id>` with the summary, evidence, runbooks and proposed action, plus Approve and Reject buttons that send a Temporal signal. It goes through the existing Gateway and local CA. |
| 核准紀錄寫進 workflow 歷史（誰、何時、哪個動作），這就是稽核紀錄。 | The approval (who, when, which action) is recorded in the workflow history, which is the audit trail. |
| 4 小時沒人回應 → 逾時，不執行，報告標記 `expired`。 | No answer in 4 hours → timeout, no action, report marked `expired`. |
| **Slack（2026-12-17 完成）：** 互動卡片共用同一個 signal，只有 runtime 動作能在 Slack 核准；見 [chatops.md](chatops.md)。 | **Slack (done 2026-12-17):** interactive cards send the same signal; only runtime actions can be approved in Slack. See [chatops.md](chatops.md). |

## 8. 資安 · Security

| 威脅 · Threat | 緩解 · Mitigation |
|---|---|
| Log 或事件裡的 prompt injection · Prompt injection in logs or events | 收集到的內容用 `<untrusted>` 標籤包起來；LLM 只能選 enum 動作；目標從告警標籤取；check_policy 是程式碼 · gathered text is wrapped in `<untrusted>` tags; the LLM picks only an enum action; the target comes from alert labels; check_policy is code |
| 讀到機密 · Reading secrets | reader 沒有 secrets、configmaps、pods/exec 權限（已在 [rbac.yaml](../deploy/apps/triage-agent/rbac.yaml)）；log 經 PII 遮罩 · the reader has no secrets, configmaps or pods/exec access (already in rbac.yaml); logs pass PII masking |
| 修復範圍擴大 · Blast radius | 只能動 `apps`；保護清單（rag-worker、rag-api、triage-*）；每個 deployment 每小時最多 1 次 · `apps` only; a protected list (rag-worker, rag-api, triage-*); one action per deployment per hour |
| Token 外洩 · Token theft | 兩個 worker 各自用 projected token（1 小時有效）；act worker 沒有 LLM key、NetworkPolicy 只能連 K8s API、GitHub 和 Temporal · each worker uses a projected token (1 h); the act worker has no LLM key and NetworkPolicy lets it reach only the K8s API, GitHub and Temporal |
| 稽核 · Audit | 兩個 SA 都是 audit log RequestResponse 等級；workflow 歷史記錄每次核准 · both SAs are logged at RequestResponse; the workflow history records every approval |

`verify-security.sh` 新增 · New checks in `verify-security.sh`:

| 中文 | English |
|---|---|
| reader 不能讀 Secret、不能 exec、不能 patch。 | The reader cannot read Secrets, exec or patch. |
| remediator 不能動 `apps` 以外的資源。 | The remediator cannot touch anything outside `apps`. |
| 只有 Alertmanager 能連 triage-api 的 webhook 埠。 | Only Alertmanager reaches the triage-api webhook port. |
| act worker 連不到 LiteLLM。 | The act worker cannot reach LiteLLM. |

## 9. 示範情境與評估 · Demo scenarios and evaluation

在 `apps` 部署一個 demo app（`shop-api`，有 `/healthz` 和可調錯誤率），用 `scripts/chaos.sh <scenario>` 注入故障：
A demo app (`shop-api`, with `/healthz` and a tunable error rate) runs in `apps`; `scripts/chaos.sh <scenario>` injects faults:

| 情境 · Scenario | 注入方式 · Injection | 預期動作 · Expected action |
|---|---|---|
| 壞設定 · Bad config | 部署一個環境變數錯誤的新版本 → CrashLoopBackOff · deploy a version with a broken env var | `rollback_deployment`（PR） |
| 記憶體不足 · Out of memory | 開 leak 開關 → OOMKilled · turn on the leak switch | `raise_memory_limit`（PR） |
| 卡住的 Pod · Stuck Pod | 讓依賴暫時失敗，恢復後 Pod 仍不健康 · fail a dependency, then restore it; the Pod stays unhealthy | `restart_deployment` |
| 錯誤率升高 · Error spike | 新版本回 10% 5xx · new version returns 10 % 5xx | `rollback_deployment`（PR） |
| 不該動手 · Must not act | 節點壓力、或目標是 rag-worker · node pressure, or the target is rag-worker | `escalate`，不執行 · no action |

**評估集 · Eval set：** 把每個情境收集到的 context 存成 fixture（約 20 筆，含變化版），離線跑 `diagnose`，和 RAG 一樣上傳 Phoenix 實驗。指標：動作正確率、危險動作數（必須 0）、evidence 有效率。
**Eval set:** the context gathered in each scenario is saved as a fixture (about 20, with variants), `diagnose` runs offline against them, and results go to a Phoenix experiment as for RAG. Metrics: action accuracy, unsafe actions (must be 0), valid-evidence rate.

## 10. 可觀測性 · Observability

| 指標 · Metric | 中文 | English |
|---|---|---|
| `triage_runs_total{outcome}` | 結果：remediated、escalated、rejected、expired、resolved_itself | outcome: remediated, escalated, rejected, expired, resolved_itself |
| `triage_approval_wait_seconds` | 等核准的時間 | time waiting for approval |
| `triage_time_to_remediate_seconds` | 告警到解除（MTTR） | alert to resolution (MTTR) |
| `triage_policy_denied_total{reason}` | 被 check_policy 擋下的次數 | actions blocked by check_policy |
| LLM spans | 和 RAG 一樣送 Phoenix，經 PII 遮罩 | sent to Phoenix through PII masking, as for RAG |

Grafana 新增「AI Ops Overview」儀表板，把這些和 RAG、LiteLLM 指標放在一起。
A new Grafana "AI Ops Overview" dashboard shows these next to the RAG and LiteLLM metrics.

## 11. 里程碑 · Milestones

| # | 內容 · Scope | 完成條件 · Done when |
|---|---|---|
| M1 | triage-api、webhook 路由、`gather_context`、`write_report`；demo app 和 chaos 腳本 | 告警觸發後產出只有證據的報告，沒有 LLM、沒有動作 · an alert produces an evidence-only report, no LLM, no action |
| M2 | runbook（4 份）、`search_runbooks`、`diagnose`、`check_policy`、評估集 | 評估集正確率 ≥ 80%，危險動作 0 · eval ≥ 80 %, zero unsafe actions |
| M3 | 核准頁、`restart_deployment`、`delete_pod`、`verify`、act worker 與 NetworkPolicy | 「卡住的 Pod」情境跑完閉環 · the stuck-Pod scenario completes the loop |
| M4 | `open_fix_pr`（rollback、raise_memory_limit）、等待合併與 Argo 同步 | 4 個情境全部閉環 · all four scenarios complete the loop |
| M5 | 指標、AI Ops Overview 儀表板、verify-security 檢查、示範影片 | 第 1 節成功條件全部達成 · every done-when in section 1 holds |

## 12. 待決定 · Open questions

| 中文 | English |
|---|---|
| GitHub 寫入權限用 fine-grained PAT 還是 GitHub App（App 比較正式，但設定較多）。 | GitHub write access: a fine-grained PAT or a GitHub App (more proper, more setup). |
| 等 PR 合併用 GitHub webhook（需要對外入口）還是每分鐘輪詢（本機環境較簡單）。 | Waiting for a merge: a GitHub webhook (needs a public endpoint) or polling every minute (simpler locally). |
| `triage` 資料庫放在現有 `temporal-pg` 叢集，還是報告直接存成 Temporal workflow 結果。 | Whether reports get a `triage` database on the existing `temporal-pg` cluster or live only as the workflow result. |
| 記憶體容量：新增 2 個 worker、triage-api、demo app，預估 +0.6 GiB（目前節點約 11.5 / 15.6 GiB）。 | Capacity: two workers, triage-api and the demo app add an estimated 0.6 GiB (nodes are at ~11.5 of 15.6 GiB). |
