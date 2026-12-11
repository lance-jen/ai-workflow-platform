#!/usr/bin/env bash
# Copy one value of a cluster Secret to the macOS clipboard without printing it, for pasting
# into a UI that has to hold its own copy (Dify's model provider key, the RAG API token).
# Usage: scripts/copy-secret.sh <namespace> <secret> <key>
#   e.g. scripts/copy-secret.sh apps rag-api-token RAG_API_TOKEN
#        scripts/copy-secret.sh dify dify-litellm LITELLM_API_KEY
# The clipboard is cleared after 60 s.
set -euo pipefail
ns=${1:?namespace}; name=${2:?secret}; key=${3:?key}
kubectl --context kind-aiops -n "$ns" get secret "$name" -o "jsonpath={.data.$key}" \
  | base64 -d | tr -d '\n' | pbcopy
echo "copied $ns/$name $key to the clipboard (cleared in 60 s)"
( sleep 60; pbcopy </dev/null ) >/dev/null 2>&1 &
