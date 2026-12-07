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
