# Memory budget (24 GB laptop + 16 GB inference node)

Ollama runs on a separate Mac mini, so the laptop's 24 GB only holds macOS and the Docker Desktop VM.
Measured on 2026-12-09 and 2026-12-10 with `ollama ps`, `kubectl top` (metrics-server) and `memory_pressure`.

## Host (this Mac)

| Consumer | Memory | Notes |
|---|---|---|
| Docker Desktop VM | up to 11.7 GB | can now be raised: Ollama no longer shares this machine |
| macOS, Claude, browser | ~5-6 GB | |
| SSH tunnel to the inference node | ~10 MB | `scripts/ollama-tunnel.sh` |

Measured on 2026-12-10 after the move: 52 % free (`memory_pressure`), no local Ollama.

## Inference node (Mac mini M4, 16 GB)

Ollama 0.40.6 (Homebrew service, flash attention + `q8_0` KV cache), bound to 127.0.0.1 only.

| Model | Memory | Notes |
|---|---|---|
| `qwen3:8b`, context 4096 | 4.8 GB | |
| `qwen3:8b`, context 8192 | 5.2 GB | 100 % GPU; ~20 tok/s on the node, ~34 tok/s warm through the tunnel |
| `qwen3:8b`, context 16384 | 6.3 GB | fits now |
| `bge-m3` | 0.7 GB | embeddings, 1024 dimensions |

Both models loaded leave the node ~45 % free, so `qwen3:14b` (~9-10 GB) is an option.
Before the move the chat model shared the 24 GB laptop with the 11.7 GB VM and the budget was 23.5 GB.

## Cluster (inside the 11.7 GB VM)

| Component | Measured / planned limit |
|---|---|
| Control plane (apiserver with audit, etcd, controller-manager, scheduler) | ~1.2-1.6 GiB measured; the apiserver alone grew from 0.8 to 1.2 GiB over two days (watch cache for Cilium/Kyverno/Argo CD CRDs) |
| Cilium agents (2) + operator + Hubble | ~1.3 GiB measured |
| Falco (2) + sidekick | ~0.5 GiB measured |
| Argo CD | ~0.7 GiB measured with 20 Applications (controller limit raised to 1 GiB after an OOMKill at 512 MiB) |
| Kyverno (admission controller only) | ~0.15 GiB |
| Sealed Secrets, metrics-server | ~0.1 GiB |
| kubelet, containerd, page cache per node | ~0.8 GiB each |
| **Platform today** | **~4.0 GiB pods, ~5.6 GiB nodes** |
| Temporal (frontend, history, matching, worker, UI, admintools) + CloudNativePG operator + Postgres | ~0.4 GiB measured (idle) |
| kube-prometheus-stack (2-day retention, 60 s scrape) | ~1.2 GiB measured (Prometheus 0.46, Grafana + sidecars 0.51) |
| Loki (single binary) + Alloy (2) + OTel Collector | ~0.6 GiB measured |
| Phoenix (traces and evals; replaces Tempo) | ~0.45 GiB measured |
| LiteLLM (1 worker, Postgres-backed) | ~0.7 GiB measured, limit 1.5 GiB; its Prisma migration Job peaks above 1 GiB (limit 2 GiB, runs only on sync) |
| Workers (2) | planned ~0.5 GiB |
| **Measured 2026-12-10 (everything but LiteLLM and workers)** | **~7.0 GiB pods, ~8.3 GiB nodes; kube-apiserver alone 1.7 GiB** |
| **Measured 2026-12-10 with LiteLLM and the Gateway** | **~9.0 GiB nodes of 11.7; laptop 54 % free** |
| **Full build-out** | **~9.5 GiB nodes** |

## Savings already taken

- Kyverno background, cleanup and reports controllers disabled (~210 Mi).
- Tempo dropped: OpenTelemetry traces go to Phoenix only (~300 Mi).
- Memory limits on every chart we control; the Cilium agent keeps requests only, because an OOM kill would cut the node's networking.

## How to check

```bash
./scripts/check-prereqs.sh            # includes macOS memory pressure
kubectl --context kind-aiops top pods -A --sort-by=memory
ssh <inference-node> ollama ps   # or: scripts/ollama-tunnel.sh status
```
