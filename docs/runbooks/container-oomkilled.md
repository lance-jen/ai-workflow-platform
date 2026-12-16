# Runbook：容器被 OOMKilled · Container OOMKilled

告警 · Alerts：`AppsContainerOOMKilled`、`KubeContainerOOMKilled`。

| 中文 | English |
|---|---|
| `lastState.terminated.reason=OOMKilled`，記憶體用量（`memory_vs_limit`）接近 1。 | `lastState.terminated.reason=OOMKilled` and `memory_vs_limit` close to 1. |
| Log 裡記憶體一路上升（例如 "cache size … MiB" 一直變大）代表洩漏，不是正常尖峰。 | Memory climbing steadily in the logs (for example "cache size … MiB" growing) means a leak, not a normal spike. |

## 判斷 · Decide

| 情況 · Situation | 動作 · Action |
|---|---|
| 正常負載就超過上限 · normal load exceeds the limit | `raise_memory_limit`（GitOps PR，×1.5，最高 1 GiB · capped at 1 GiB） |
| 明顯洩漏 · a clear leak | `raise_memory_limit` 只能爭取時間；同時開 issue 修程式 · only buys time; open an issue to fix the code |
| 節點記憶體壓力（多個不相關的 Pod 都被殺）· node memory pressure (unrelated Pods killed too) | `escalate` |

**注意 · Note：** 直接 `kubectl` 改記憶體會被 Argo CD selfHeal 改回去，必須改 Git。 · Changing memory with `kubectl` is reverted by Argo CD selfHeal; the change must go through Git.
