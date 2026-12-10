#!/usr/bin/env bash
# Client certificate for the Temporal CLI, ingest and eval scripts on this Mac.
# The Temporal frontend requires mTLS (deploy/platform/temporal-pki): this copies the
# cert-manager-issued `local-cli` certificate and the payload encryption key out of the cluster
# into ~/.config/aiops-ca/temporal/. Nothing is printed.
# Run it once after bootstrap and again after cert-manager renews the certificate (90 days).
#
#   scripts/temporal-client-cert.sh
#   source scripts/temporal-env.sh && temporal workflow list
set -euo pipefail
K="kubectl --context kind-aiops -n temporal"
dir="$HOME/.config/aiops-ca/temporal"
mkdir -p "$dir" && chmod 700 "$dir"
$K wait --for=condition=Ready certificate/local-cli --timeout=120s >/dev/null
umask 077
for f in ca.crt tls.crt tls.key; do
  $K get secret temporal-local-cli-tls -o "jsonpath={.data.${f//./\\.}}" | base64 -d > "$dir/$f"
done
# The payload encryption key (workers/rag/codec.py), so local clients can read results.
kubectl --context kind-aiops -n apps get secret temporal-payload-keys \
  -o 'jsonpath={.data.TEMPORAL_PAYLOAD_KEYS}' | base64 -d > "$dir/payload-keys"
chmod 600 "$dir"/*
echo "wrote $dir/{ca.crt,tls.crt,tls.key,payload-keys}, valid until $(openssl x509 -in "$dir/tls.crt" -noout -enddate | cut -d= -f2)"
