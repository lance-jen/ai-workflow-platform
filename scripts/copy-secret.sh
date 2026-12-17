#!/usr/bin/env bash
# Copy one value of a cluster Secret to the macOS clipboard without printing it, for pasting
# into a login form or a UI (the Open WebUI admin password, an approver key).
# Usage: scripts/copy-secret.sh <namespace> <secret> <key>
#   e.g. scripts/copy-secret.sh open-webui open-webui-credentials WEBUI_ADMIN_PASSWORD
#        scripts/copy-secret.sh apps triage-approvers oncall-1
# The clipboard is cleared after 60 s.
set -euo pipefail
ns=${1:?namespace}; name=${2:?secret}; key=${3:?key}
kubectl --context kind-aiops -n "$ns" get secret "$name" -o "jsonpath={.data.$key}" \
  | base64 -d | tr -d '\n' | pbcopy
echo "copied $ns/$name $key to the clipboard (cleared in 60 s)"
( sleep 60; pbcopy </dev/null ) >/dev/null 2>&1 &
