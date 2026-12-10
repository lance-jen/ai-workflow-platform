# ADR 0002：Ollama 跑在 macOS 主機上，經 LiteLLM 存取 · Ollama on the macOS host, behind LiteLLM

## 狀態 · Status
已採用，2026-12-07
Accepted, 2026-12-07

## 背景 · Context
Apple Silicon 上的 Docker 用不到 Metal GPU。如果把 Ollama 放進叢集，只能用 CPU 推論。

Docker on Apple Silicon cannot use the Metal GPU, so an in-cluster Ollama would run on CPU only.

## 決策 · Decision
Ollama 直接跑在主機上。
- 叢集透過 ExternalName Service（`ollama.ai-platform`）連到它。
- Worker 一律只跟 LiteLLM proxy 溝通。

Run Ollama natively on the host.
- The cluster reaches it through an ExternalName Service (`ollama.ai-platform`).
- Workers only talk to a LiteLLM proxy.

## 影響 · Consequences

| 中文 | English |
|---|---|
| 本機推論有 GPU 加速：qwen3:8b 負責對話，bge-m3 負責多語 embedding。 | GPU-accelerated local inference: qwen3:8b for chat, bge-m3 for multilingual embeddings. |
| 換成 Amazon Bedrock 或叢集內的 vLLM，只要改 LiteLLM 設定，不用改程式。 | Switching to Amazon Bedrock or an in-cluster vLLM is a LiteLLM config change, not a code change. |
| 主機上的服務不在 GitOps 管理範圍內，改由 `scripts/check-prereqs.sh` 檢查。 | The host service is outside GitOps; `scripts/check-prereqs.sh` verifies it. |

## 更新 2026-12-10：獨立的推論節點 · Update 2026-12-10: separate inference node

Ollama 搬到一台 Mac mini（M4、16 GB）上：
- **為什麼只綁 loopback：** Ollama 沒有身分驗證，所以維持只綁 loopback。
- **筆電怎麼連：** 透過 SSH tunnel（`scripts/ollama-tunnel.sh`，一個會自動重連的 LaunchAgent）。
- **叢集端不用改：** ExternalName Service 仍指向 `host.docker.internal:11434`。

這個架構對應到雲端的 GPU node pool 或 Bedrock 這類託管端點：平台和推論各自擴展，也各自故障。

Ollama moved to a Mac mini (M4, 16 GB):
- **Why loopback only:** Ollama has no authentication, so it keeps its loopback-only bind.
- **How the laptop reaches it:** through an SSH tunnel (`scripts/ollama-tunnel.sh`, a LaunchAgent with auto-reconnect).
- **No change on the cluster side:** the ExternalName Service still points at `host.docker.internal:11434`.

This mirrors a GPU node pool or a managed endpoint such as Bedrock: the platform and inference scale and fail independently.
