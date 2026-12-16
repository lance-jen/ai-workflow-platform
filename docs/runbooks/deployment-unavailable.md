# Runbook：Deployment 可用副本不足 · Deployment has unavailable replicas

告警 · Alerts：`ShopApiUnavailable`、`KubeDeploymentReplicasMismatch`。

## 症狀 · Symptoms

| 中文 | English |
|---|---|
| Pod 是 Running，但 readiness probe 失敗（`/healthz` 回 503），所以 Service 沒有 endpoint。 | Pods are Running but fail their readiness probe (`/healthz` returns 503), so the Service has no endpoints. |
| Log 出現 deadlock、worker 全部卡住之類訊息，依賴（DB、下游服務）健康，而且最近的 rollout 之後原本正常。 | Logs show a deadlock or all workers blocked while dependencies (DB, downstream services) are healthy, and the current revision was working before. |

## 判斷 · Decide

| 情況 · Situation | 動作 · Action |
|---|---|
| 程序卡住、依賴已恢復、最近沒有 rollout · the process is stuck, dependencies are back, no recent rollout | `restart_deployment`（重新啟動通常就會恢復 · a fresh start usually fixes it） |
| 只有一個 Pod 卡住、其他正常 · only one Pod is stuck | `delete_pod` |
| 問題在新 rollout 之後才出現 · it started right after a rollout | `rollback_deployment`（GitOps PR） |
| 節點問題、依賴還沒恢復 · node trouble, or the dependency is still down | `escalate`：重啟沒有用 · a restart will not help |
