#!/usr/bin/env bash
# Start OpenCode against this platform (docs/mcp.md): model qwen3-8b through LiteLLM, tools from
# the ops MCP server. The two credentials are read from the cluster at start-up into this
# process's environment only (opencode.json refers to them as {env:...}); nothing is written to
# disk or printed. Extra arguments go to opencode, e.g.  scripts/opencode.sh run "shop-api 正常嗎？"
set -euo pipefail
cd "$(dirname "$0")/.."
get() { kubectl --context kind-aiops -n apps get secret "$1" -o jsonpath="{.data.$2}" | base64 -d; }
LITELLM_API_KEY=$(get opencode-litellm LITELLM_API_KEY); export LITELLM_API_KEY
OPS_MCP_TOKEN=$(get ops-mcp-clients opencode); export OPS_MCP_TOKEN
export NODE_EXTRA_CA_CERTS="$HOME/.config/aiops-ca/ca.crt"   # *.aiops.localhost is signed by the local CA
# --standalone: a private server that inherits this environment. Without it OpenCode 2.x talks to
# its shared background service, which keeps whatever environment it was first started with.
# Override to debug, e.g. AIOPS_LLM_URL=http://127.0.0.1:18080/v1 for a local logging proxy.
export AIOPS_LLM_URL="${AIOPS_LLM_URL:-https://litellm.aiops.localhost/v1}"
exec opencode --standalone "$@"
