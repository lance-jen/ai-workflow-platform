#!/usr/bin/env bash
# Mint a LiteLLM virtual key for one workload and commit it only as a SealedSecret.
# The key is scoped to the listed models and carries its own budget and rate limit, so a bug
# or a prompt-injection loop in one worker cannot spend more than its share (OWASP LLM10).
#
# Usage: scripts/litellm-key.sh <alias> <namespace> <models,comma> <max_budget_usd> <rpm> [--force]
#   e.g. scripts/litellm-key.sh rag-worker apps qwen3-8b,bge-m3 5 600
#
# KEY_NAME overrides the key inside the Secret (default LITELLM_API_KEY), e.g. OPENAI_API_KEY
# for tools that only read the OpenAI variable.
# The key lives in LiteLLM's database; after recreating that database run again with --force.
# The plain key never touches disk: it goes from the API response straight into kubeseal.
set -euo pipefail
cd "$(dirname "$0")/.."
alias=${1:?alias}; ns=${2:?namespace}; models=${3:?models}; budget=${4:?budget}; rpm=${5:?rpm}
out="deploy/platform/secrets/$ns-$alias-litellm.yaml"
if [ -f "$out" ] && [ "${6:-}" != --force ]; then echo "keep   $out"; exit 0; fi

ca="$HOME/.config/aiops-ca/ca.crt"
url=https://litellm.aiops.localhost
master=$(kubectl --context kind-aiops -n ai-platform get secret litellm-secrets \
  -o jsonpath='{.data.PROXY_MASTER_KEY}' | base64 -d)

body=$(jq -n --arg a "$alias" --arg m "$models" --argjson b "$budget" --argjson r "$rpm" \
  '{key_alias: $a, models: ($m | split(",")), max_budget: $b, budget_duration: "30d",
    rpm_limit: $r, metadata: {owner: $a, managed_by: "scripts/litellm-key.sh"}}')

# Replace an existing key with the same alias so there is only ever one per workload.
old=$(curl -sf --cacert "$ca" -H "Authorization: Bearer $master" "$url/key/list?key_alias=$alias" \
  | jq -r '.keys[]? | if type=="string" then . else .token end' || true)
for k in $old; do
  curl -sf --cacert "$ca" -H "Authorization: Bearer $master" -H 'Content-Type: application/json' \
    "$url/key/delete" -d "{\"keys\":[\"$k\"]}" >/dev/null && echo "revoked previous key for $alias"
done

curl -sf --cacert "$ca" -H "Authorization: Bearer $master" -H 'Content-Type: application/json' \
    "$url/key/generate" -d "$body" \
  | jq -j .key \
  | kubectl create secret generic "$alias-litellm" --namespace "$ns" \
      --from-file="${KEY_NAME:-LITELLM_API_KEY}"=/dev/stdin --dry-run=client -o yaml \
  | kubeseal --context kind-aiops --controller-namespace kube-system \
      --controller-name sealed-secrets-controller --format yaml > "$out"
unset master
echo "sealed $out ($alias: models=$models budget=\$$budget/30d rpm=$rpm)"
