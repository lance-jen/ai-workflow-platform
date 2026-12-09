# Memory budget (24 GB Apple Silicon)

Unified memory: the Metal GPU, macOS and the Docker Desktop VM all draw from the same 24 GB.
Measured on 2026-12-09 with `ollama ps`, `kubectl top` (metrics-server) and `memory_pressure`.

## Host

| Consumer | Measured | Notes |
|---|---|---|
| `qwen3:8b`, context 4096 | 4.8 GB | flash attention + `q8_0` KV cache (set by the Homebrew service) |
| `qwen3:8b`, context 8192 | 5.6 GB | RAG answers; set per request through LiteLLM, not globally |
| `qwen3:8b`, context 16384 | 6.3 GB | avoid |
| `bge-m3` | 0.7 GB | embeddings |
| Docker Desktop VM | up to 11.7 GB | do not raise it: it would starve Ollama |
| macOS, Claude, browser | ~5-6 GB | |

**Budget at full build-out:** 11.7 + 6.3 (8k chat + embeddings) + 5.5 = 23.5 GB. That is the ceiling, so every in-cluster component has a memory limit and the plan below stays inside ~9.5 GB of the VM.

Fallback if `memory_pressure` stays under 20 % free: switch chat to `qwen3:4b` (~2.6 GB), or let `OLLAMA_KEEP_ALIVE` (default 5 min) unload models while the cluster is busy.

## Cluster (inside the 11.7 GB VM)

| Component | Measured / planned limit |
|---|---|
| Control plane (apiserver with audit, etcd, controller-manager, scheduler) | ~1.2-1.6 GiB measured; the apiserver alone grew from 0.8 to 1.2 GiB over two days (watch cache for Cilium/Kyverno/Argo CD CRDs) |
| Cilium agents (2) + operator + Hubble | ~1.3 GiB measured |
| Falco (2) + sidekick | ~0.5 GiB measured |
| Argo CD | ~0.4 GiB measured |
| Kyverno (admission controller only) | ~0.15 GiB |
| Sealed Secrets, metrics-server | ~0.1 GiB |
| kubelet, containerd, page cache per node | ~0.8 GiB each |
| **Platform today** | **~4.0 GiB pods, ~5.6 GiB nodes** |
| Temporal (frontend, history, matching, worker, UI) + CloudNativePG | planned ~1.0 GiB |
| kube-prometheus-stack (2-day retention, 60 s scrape) | planned ~1.2 GiB |
| Loki (single binary) + OTel Collector | planned ~0.5 GiB |
| Phoenix (traces and evals; replaces Tempo) | planned ~0.4 GiB |
| LiteLLM | planned ~0.5 GiB |
| Workers (2) | planned ~0.5 GiB |
| **Full build-out** | **~9.5 GiB nodes** |

## Savings already taken

- Kyverno background, cleanup and reports controllers disabled (~210 Mi).
- Tempo dropped: OpenTelemetry traces go to Phoenix only (~300 Mi).
- Memory limits on every chart we control; the Cilium agent keeps requests only, because an OOM kill would cut the node's networking.

## How to check

```bash
./scripts/check-prereqs.sh            # includes macOS memory pressure
kubectl --context kind-aiops top pods -A --sort-by=memory
ollama ps
```
