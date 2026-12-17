# 記憶體預算 · Memory budget (24 GB laptop + 16 GB inference node)

Ollama 跑在另一台 Mac mini 上，所以筆電的 24 GB 只需要容納 macOS 和 Docker Desktop VM。
數據在 2026-12-09 和 2026-12-10 用 `ollama ps`、`kubectl top`（metrics-server）和 `memory_pressure` 實測。

Ollama runs on a separate Mac mini, so the laptop's 24 GB only holds macOS and the Docker Desktop VM.
Measured on 2026-12-09 and 2026-12-10 with `ollama ps`, `kubectl top` (metrics-server) and `memory_pressure`.

## 主機（這台 Mac）· Host (this Mac)

| 使用者 · Consumer | 記憶體 · Memory | 說明 · Notes |
|---|---|---|
| Docker Desktop VM | 最多 11.7 GB · up to 11.7 GB | 可以再調高：Ollama 已不跟這台機器共用記憶體<br/>Can now be raised: Ollama no longer shares this machine |
| macOS、Claude、瀏覽器 · macOS, Claude, browser | ~5-6 GB | |
| 連到推論節點的 SSH tunnel · SSH tunnel to the inference node | ~10 MB | `scripts/ollama-tunnel.sh` |

搬移後於 2026-12-10 實測：52 % 可用（`memory_pressure`），本機不跑 Ollama。
Measured on 2026-12-10 after the move: 52 % free (`memory_pressure`), no local Ollama.

## 推論節點 · Inference node (Mac mini M4, 16 GB)

Ollama 0.40.6（Homebrew service，開啟 flash attention 和 `q8_0` KV cache），只綁 127.0.0.1。
Ollama 0.40.6 (Homebrew service, flash attention + `q8_0` KV cache), bound to 127.0.0.1 only.

| 模型 · Model | 記憶體 · Memory | 說明 · Notes |
|---|---|---|
| `qwen3:8b`, context 4096 | 4.8 GB | |
| `qwen3:8b`, context 8192 | 5.2 GB | 2026-12-17 前的設定。100 % GPU；節點上約 20 tok/s，經 tunnel 暖機後約 34 tok/s<br/>Setting before 2026-12-17. 100 % GPU; ~20 tok/s on the node, ~34 tok/s warm through the tunnel |
| `qwen3:8b`, context 16384 | 5.9 GB | **目前設定**（2026-12-17 起，`num_ctx` 16384）。10,487 token 的 prompt 61 秒、開頭的資訊沒有被截掉；100 % GPU，系統記憶體 49 % 可用<br/>**Current setting** (since 2026-12-17, `num_ctx` 16384). A 10,487-token prompt took 61 s and kept its opening line; 100 % GPU, 49 % of system memory free |
| `bge-m3` | 0.7 GB | embedding，1024 維 · embeddings, 1024 dimensions |

- **還有空間換更大的模型：** 兩個模型都載入後，節點仍有約 45 % 可用，所以可以考慮 `qwen3:14b`（約 9-10 GB）。
- **搬移前：** 對話模型和 11.7 GB 的 VM 共用筆電的 24 GB，預算是 23.5 GB。

- **Room for a larger model:** with both models loaded the node is ~45 % free, so `qwen3:14b` (~9-10 GB) is an option.
- **Before the move:** the chat model shared the 24 GB laptop with the 11.7 GB VM, and the budget was 23.5 GB.

## 叢集（11.7 GB VM 內）· Cluster (inside the 11.7 GB VM)

| 元件 · Component | 實測 / 規劃上限 · Measured / planned limit |
|---|---|
| Control plane（含 audit 的 apiserver、etcd、controller-manager、scheduler） | 實測約 1.2-1.6 GiB；apiserver 兩天內從 0.8 長到 1.2 GiB（Cilium/Kyverno/Argo CD CRD 的 watch cache）<br/>~1.2-1.6 GiB measured; the apiserver alone grew from 0.8 to 1.2 GiB over two days (watch cache for Cilium/Kyverno/Argo CD CRDs) |
| Cilium agents (2) + operator + Hubble | 實測 · measured ~1.3 GiB |
| Falco (2) + sidekick | 實測 · measured ~0.5 GiB |
| Argo CD | 20 個 Application 實測約 0.7 GiB；controller 上限 512 MiB → 1 GiB → 1.5 GiB（28 個 Application、7 個同時同步時在 1 GiB 被 OOMKill）<br/>~0.7 GiB measured with 20 Applications; controller limit 512 MiB → 1 GiB → 1.5 GiB (OOMKilled at 1 GiB with 28 Applications, 7 syncing at once) |
| Kyverno（只跑 admission controller · admission controller only） | ~0.15 GiB |
| Sealed Secrets, metrics-server | ~0.1 GiB |
| 每個節點的 kubelet、containerd、page cache · kubelet, containerd, page cache per node | 各約 · each ~0.8 GiB |
| **目前平台 · Platform today** | **Pod 約 4.0 GiB，節點約 5.6 GiB · ~4.0 GiB pods, ~5.6 GiB nodes** |
| Temporal（frontend、history、matching、worker、UI、admintools）+ CloudNativePG operator + Postgres | 閒置實測 · measured (idle) ~0.4 GiB |
| kube-prometheus-stack（保留 2 天、60 s scrape · 2-day retention, 60 s scrape） | 實測約 1.2 GiB（Prometheus 0.46、Grafana + sidecars 0.51）<br/>~1.2 GiB measured (Prometheus 0.46, Grafana + sidecars 0.51) |
| Loki (single binary) + Alloy (2) + OTel Collector | 實測 · measured ~0.6 GiB |
| Phoenix（LLM traces 和 evals · LLM traces and evals） | 實測 · measured ~0.45 GiB |
| Tempo（單一 binary，保留 72 小時，2 Gi PVC · single binary, 72 h retention, 2 Gi PVC）；2026-12-16 為分散式 tracing 加回 · re-added 2026-12-16 for distributed tracing | 實測 · measured 73Mi（上限 · limit 384 Mi） |
| LiteLLM（1 worker，用 Postgres · 1 worker, Postgres-backed） | 實測約 0.7 GiB，上限 1.5 GiB；Prisma migration Job 峰值超過 1 GiB（上限 2 GiB，只在 sync 時執行）<br/>~0.7 GiB measured, limit 1.5 GiB; its Prisma migration Job peaks above 1 GiB (limit 2 GiB, runs only on sync) |
| Workers (2) | 規劃 · planned ~0.5 GiB |
| **2026-12-10 實測（不含 LiteLLM 和 worker）· Measured 2026-12-10 (everything but LiteLLM and workers)** | **Pod 約 7.0 GiB，節點約 8.3 GiB；單 kube-apiserver 1.7 GiB · ~7.0 GiB pods, ~8.3 GiB nodes; kube-apiserver alone 1.7 GiB** |
| **2026-12-10 實測（含 LiteLLM 和 Gateway）· Measured 2026-12-10 with LiteLLM and the Gateway** | **節點約 9.0 / 11.7 GiB；筆電 54 % 可用 · ~9.0 GiB nodes of 11.7; laptop 54 % free** |
| Dify（api、worker、beat、web、proxy、sandbox、ssrf-proxy、plugin-daemon、redis）+ rag-api | 2026-12-11 閒置實測約 1.8 GiB（api 0.6、worker 0.4，其餘各 < 0.15）；上限合計約 5 GiB<br/>~1.8 GiB measured idle on 2026-12-11 (api 0.6, worker 0.4, the rest < 0.15 each); limits add up to ~5 GiB |
| **2026-12-11 實測（含 Dify）· Measured 2026-12-11 with Dify** | **節點約 11.5 / 15.6 GiB；Docker VM 從 11.7 調到 15.6 GiB · ~11.5 GiB nodes of 15.6; Docker VM raised from 11.7 to 15.6 GiB** |
| Open WebUI（1 Pod，取代 Dify 的 9 個 · one Pod, replacing Dify's nine） | 2026-12-17 實測約 0.34 GiB，上限 1 GiB；Dify 移除後釋出約 1.5 GiB<br/>~0.34 GiB measured on 2026-12-17, limit 1 GiB; removing Dify freed ~1.5 GiB |
| **全部建好 · Full build-out** | **節點約 · nodes ~12 GiB** |

## 已經做的節省 · Savings already taken

| 中文 | English |
|---|---|
| 關掉 Kyverno 的 background、cleanup、reports controller（約 210 Mi）。 | Kyverno background, cleanup and reports controllers disabled (~210 Mi). |
| Tempo 曾經拿掉省約 300 Mi；2026-12-16 為分散式 tracing 加回，記憶體上限壓在 384 Mi、保留 72 小時。 | Tempo was dropped to save ~300 Mi and re-added on 2026-12-16 for distributed tracing, capped at 384 Mi with 72 h retention. |
| 我們能控制的 chart 都設了記憶體上限；Cilium agent 只設 request，因為它被 OOM kill 會切斷節點網路。 | Memory limits on every chart we control; the Cilium agent keeps requests only, because an OOM kill would cut the node's networking. |

## 如何檢查 · How to check

```bash
./scripts/check-prereqs.sh            # 含 macOS 記憶體壓力 · includes macOS memory pressure
kubectl --context kind-aiops top pods -A --sort-by=memory
ssh <inference-node> ollama ps   # 或 · or: scripts/ollama-tunnel.sh status
```
