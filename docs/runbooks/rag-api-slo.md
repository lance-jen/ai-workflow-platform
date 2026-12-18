# Runbook：RAG API SLO 告警 · RAG API SLO alerts

告警 · Alerts：`RagApiAvailabilityBudgetBurnFast/Slow`、`RagApiLatencyBudgetBurnFast/Slow`（`deploy/platform/slo/rag-api-slo.yaml`）。

## SLO

| SLI | 目標 · Objective | 來源 · Source |
|---|---|---|
| 可用性 · Availability | 99 % 的 `POST /v1/ask` 沒有 5xx · without a 5xx | Collector spanmetrics `traces_span_metrics_calls_total` |
| 延遲 · Latency | 95 % 在 40 秒內 · within 40 s | `traces_span_metrics_duration_milliseconds_bucket{le="40000.0"}` |

**Fast**（critical）= 1 小時內燒掉 30 天預算的 2 %（14.4 倍），5 分鐘仍在燒。**Slow**（warning）= 6 小時 6 倍，30 分鐘確認。
**Fast** (critical) = 2 % of the 30-day budget gone within 1 h (14.4x), still burning over 5 min. **Slow** (warning) = 6x over 6 h, confirmed over 30 min.

## 排查 · Triage

| # | 中文 | English |
|---|---|---|
| 1 | Grafana → Explore → Tempo，TraceQL `{resource.service.name="rag-api" && status=error}` 或 `{resource.service.name="rag-api" && duration>40s}`；tail sampling 一定會保留錯誤和慢的 trace。 | Grafana → Explore → Tempo, TraceQL `{resource.service.name="rag-api" && status=error}` or `{resource.service.name="rag-api" && duration>40s}`; tail sampling always keeps error and slow traces. |
| 2 | 看 trace 卡在哪一段：`StartWorkflow`（Temporal）、`RunActivity:*`（worker）、`litellm`（模型）。 | See which hop is slow or failing: `StartWorkflow` (Temporal), `RunActivity:*` (worker), `litellm` (model). |
| 3 | 從 span 跳到 Loki log（同一個 `trace_id`）看錯誤類型。 | Jump from the span to Loki logs (same `trace_id`) for the error type. |
| 4 | 常見原因：Ollama SSH tunnel 斷線（`scripts/ollama-tunnel.sh status`）、Mac mini 模型被換出記憶體（首次載入慢）、Temporal frontend 不健康、LiteLLM 預算或 rpm 用完（429）。 | Usual causes: the Ollama SSH tunnel is down (`scripts/ollama-tunnel.sh status`), the model was evicted on the Mac mini (slow first load), the Temporal frontend is unhealthy, or a LiteLLM budget / rpm limit was hit (429). |

## 修復 · Remediation

| 原因 · Cause | 動作 · Action |
|---|---|
| Tunnel 斷線 · Tunnel down | LaunchAgent 會自動重連；不行就 `scripts/ollama-tunnel.sh install <ssh-host>`（`~/.ssh/config` 裡推論節點的 Host 名稱 · the inference node's Host entry in `~/.ssh/config`） 重裝 · the LaunchAgent reconnects; if not, reinstall with `scripts/ollama-tunnel.sh install reborn-docker` |
| rag-worker 卡住 · rag-worker stuck | `kubectl -n apps rollout restart deploy/rag-worker` |
| LiteLLM 429 | 檢查 virtual key 預算 · check the virtual key budget（LiteLLM UI） |
| 模型冷啟動 · Model cold start | 等第一個請求載入完成；必要時在 Mac mini 設 `OLLAMA_KEEP_ALIVE` · wait for the first load; set `OLLAMA_KEEP_ALIVE` on the Mac mini if it recurs |
