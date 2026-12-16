# Runbook：Pod CrashLoopBackOff · Pod is crash looping

告警 · Alerts：`AppsPodCrashLooping`、`KubePodCrashLooping`。

## 先看 · Look first

| 中文 | English |
|---|---|
| **上一個容器**的 log（`logs:<pod>:previous`）：退出前最後一行通常就是原因。 | The **previous container's** logs (`logs:<pod>:previous`): the last line before exit usually names the cause. |
| `lastState.terminated.reason`：`Error`（程式退出）或 `OOMKilled`（見 container-oomkilled runbook）。 | `lastState.terminated.reason`: `Error` (the program exited) or `OOMKilled` (see the container-oomkilled runbook). |
| Rollout 歷史：crash 是不是從最新 revision 才開始。 | Rollout history: did the crashes start with the latest revision? |

## 判斷 · Decide

| 情況 · Situation | 動作 · Action |
|---|---|
| 新 revision 之後才 crash，舊版正常 · crashes began with the newest revision | `rollback_deployment`（GitOps PR） |
| 設定檢查失敗，但原因是 Pod 本機狀態（例如 emptyDir 裡殘留的檔案），換一個新 Pod 就好 · a start-up check fails because of Pod-local state (for example a stale file in an emptyDir); a new Pod starts clean | `delete_pod` |
| Secret 或外部依賴錯誤 · a wrong Secret or a missing dependency | `escalate`：重啟無效，要人修設定 · restarting will not help, a human must fix the config |
