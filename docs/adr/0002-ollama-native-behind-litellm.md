# ADR 0002: Ollama on the macOS host, behind LiteLLM

## Status
Accepted, 2026-12-07

## Context
Docker on Apple Silicon cannot use the Metal GPU, so an in-cluster Ollama would run on CPU only.

## Decision
Run Ollama natively on the host. The cluster reaches it through an ExternalName Service (`ollama.ai-platform`), and workers only talk to a LiteLLM proxy.

## Consequences
- GPU-accelerated local inference (qwen3:8b for chat, bge-m3 for multilingual embeddings).
- Switching to Amazon Bedrock or an in-cluster vLLM is a LiteLLM config change, not a code change.
- The host service is outside GitOps; `scripts/check-prereqs.sh` verifies it.

## Update 2026-12-10: separate inference node
Ollama moved to a Mac mini (M4, 16 GB). It keeps its loopback-only bind because Ollama has no
authentication; the laptop reaches it through an SSH tunnel (`scripts/ollama-tunnel.sh`, a
LaunchAgent with auto-reconnect). The cluster side did not change: the ExternalName Service still
points at `host.docker.internal:11434`. This mirrors a GPU node pool or a managed endpoint such as
Bedrock: the platform and inference scale and fail independently.
