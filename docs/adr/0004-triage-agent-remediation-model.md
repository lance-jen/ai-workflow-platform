# ADR 0004：告警分流 agent 的修復模型 · Remediation model for the alert-triage agent

## 狀態 · Status
提議中，2026-12-16
Proposed, 2026-12-16

## 背景 · Context
告警分流 agent（[triage-agent.md](../triage-agent.md)）會在人核准後修復 `apps` 裡的工作負載。有三個限制：
- Argo CD 對 `apps` 開了 `selfHeal`，直接用 `kubectl` 改 image 或資源上限，幾秒內就會被改回 Git 裡的版本。
- Agent 會讀 log 和事件，這些內容不可信，可能夾帶 prompt injection。
- 修復必須能稽核，而且當機重跑時不能重複執行。

The alert-triage agent ([triage-agent.md](../triage-agent.md)) remediates workloads in `apps` after a human approves. Three constraints apply:
- Argo CD runs `selfHeal` on `apps`, so a direct `kubectl` change to an image or a resource limit is reverted to the Git version within seconds.
- The agent reads logs and events, which are untrusted and may carry prompt injection.
- Remediation must be auditable and must not repeat when a run is retried after a crash.

評估過的選項 · Options considered:

| 選項 · Option | 中文 | English |
|---|---|---|
| A. 全部用 kubectl · All via kubectl | 最快，但設定類修改會被 selfHeal 改回；要關 selfHeal 就破壞 GitOps。 | Fastest, but selfHeal reverts config changes; turning selfHeal off breaks GitOps. |
| B. 全部開 PR · All via PR | 最乾淨，但重啟 Pod 這種沒有設定變更的動作也要開 PR，很奇怪又慢。 | Cleanest, but a Pod restart, which changes no config, would need a PR: odd and slow. |
| C. 依類型分流 · Split by kind | 執行期動作（重啟、刪 Pod）用 API；設定變更（rollback、調資源）開 PR。 | Runtime actions (restart, delete a Pod) use the API; config changes (rollback, resources) open a PR. |

## 決策 · Decision
採用 C，並且：
- **兩個 worker、兩個 task queue**：讀取和 LLM 在 `triage-read`，用唯讀 SA；修復在 `triage-act`，用 remediator SA，沒有 LLM 金鑰。
- **LLM 只選動作，不選目標**：目標從告警標籤取；允許與否由確定性的 `check_policy` 決定。
- **每個 workflow 最多執行一個動作**；驗證失敗就升級給人，不自動再試別的動作。
- 設定類動作的「核准」就是合併 PR。

Option C, plus:
- **Two workers, two task queues**: reads and LLM calls run on `triage-read` with the read-only SA; remediation runs on `triage-act` with the remediator SA and no LLM key.
- **The LLM picks the action, never the target**: the target comes from the alert labels, and deterministic `check_policy` code decides what is allowed.
- **At most one action per workflow**; if verification fails the run escalates to a human instead of trying another action.
- For config actions, approval is merging the PR.

## 影響 · Consequences

| 中文 | English |
|---|---|
| Git 一直是唯一的真實來源；設定修復有 PR review 和歷史。 | Git stays the single source of truth; config fixes get PR review and history. |
| 被 prompt injection 影響的程式碼所在的 Pod 沒有寫入權限。 | Code that prompt injection can reach runs in a Pod with no write access. |
| `restartedAt` annotation 要加進 Argo CD `ignoreDifferences`。 | The `restartedAt` annotation must be added to Argo CD `ignoreDifferences`. |
| 需要一個 GitHub 寫入憑證（SealedSecret），新增一個要保護的機密。 | A GitHub write credential (SealedSecret) is one more secret to protect. |
| 設定類修復比 kubectl 慢（要等 PR 合併和 Argo 同步），本機環境約多 1–3 分鐘。 | Config fixes are slower than kubectl (PR merge plus Argo sync), about 1–3 extra minutes locally. |
