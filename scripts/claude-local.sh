#!/usr/bin/env bash
# Run Claude Code in THIS terminal against the local model (qwen3-8b-32k on the Mac mini, through
# LiteLLM's Anthropic-compatible /v1/messages). Plain `claude` elsewhere keeps using Claude, and the
# Claude Desktop app is not touched. The LiteLLM key (claude-desktop: qwen3-8b models only, $2/30d,
# 60 rpm) is read from the cluster into this process's environment only; nothing is written or printed.
# Extra arguments go to claude, e.g.  scripts/claude-local.sh -p "用一句話解釋 Temporal"
# Expect minutes per turn: Claude Code's prompt is long and the Mac mini reads ~130 tokens/s.
set -euo pipefail
key=$(kubectl --context kind-aiops -n apps get secret claude-desktop-litellm \
  -o jsonpath='{.data.LITELLM_API_KEY}' | base64 -d)
export ANTHROPIC_AUTH_TOKEN="$key"; unset key
unset ANTHROPIC_API_KEY                        # would take precedence over the token above
export ANTHROPIC_BASE_URL="${AIOPS_LLM_BASE:-https://litellm.aiops.localhost}"
model="${AIOPS_LOCAL_MODEL:-qwen3-8b-32k}"     # the 8k alias cannot hold Claude Code's prompt
export ANTHROPIC_MODEL="$model"
# Every tier maps to the same alias: switching num_ctx makes Ollama reload the model.
export ANTHROPIC_DEFAULT_OPUS_MODEL="$model" ANTHROPIC_DEFAULT_SONNET_MODEL="$model"
export ANTHROPIC_DEFAULT_HAIKU_MODEL="$model" ANTHROPIC_SMALL_FAST_MODEL="$model"
export NODE_EXTRA_CA_CERTS="$HOME/.config/aiops-ca/ca.crt"   # *.aiops.localhost uses the local CA
export API_TIMEOUT_MS=900000                   # a 26k-token prompt took 205 s in testing
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
exec claude "$@"
