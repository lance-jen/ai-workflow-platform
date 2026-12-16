# Runbook：5xx 錯誤率升高 · High 5xx error rate

告警 · Alerts：`ShopApiHighErrorRate`。

| 中文 | English |
|---|---|
| 看 `error_ratio_5m` 和 log 裡的錯誤訊息：同一個 upstream 一直錯，還是到處都錯。 | Check `error_ratio_5m` and the error lines in the logs: one upstream failing, or everything. |
| 對照 rollout 歷史：錯誤是不是在最新 revision 上線後開始。 | Compare with the rollout history: did errors start with the newest revision? |

## 判斷 · Decide

| 情況 · Situation | 動作 · Action |
|---|---|
| 新版本上線後開始 · began after a rollout | `rollback_deployment`（GitOps PR） |
| 沒有 rollout，程序狀態壞掉（重啟前錯誤持續、重啟後消失的歷史）· no rollout, the process state is bad | `restart_deployment` |
| upstream 服務本身故障 · the upstream itself is down | `escalate`：重啟我們這邊沒有用 · restarting our side will not help |
