#!/usr/bin/env bash
# Generate random credentials and commit them only as SealedSecrets.
# Plain values are piped straight into kubeseal and never written to disk or printed.
# Existing files are kept; pass --force to rotate everything (needed after recreating the
# cluster, because a new Sealed Secrets controller has a new key).
#
# Read a value back later with, for example:
#   kubectl -n observability get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d
set -euo pipefail
cd "$(dirname "$0")/.."
out=deploy/platform/secrets
mkdir -p "$out"
force=${1:-}

rand() { openssl rand -base64 48 | tr -d '/+=\n' | cut -c1-"${1:-32}"; }
seal() { # namespace name file -- kubectl create secret args...
  local ns=$1 name=$2 file=$3; shift 4
  if [ -f "$file" ] && [ "$force" != --force ]; then echo "keep   $file"; return; fi
  kubectl create secret "$@" --namespace "$ns" --dry-run=client -o yaml \
    | kubeseal --context kind-aiops --controller-namespace kube-system \
        --controller-name sealed-secrets-controller --format yaml > "$file"
  echo "sealed $file"
}

db_password=$(rand 32)
seal database temporal-db-credentials "$out/database-temporal-db-credentials.yaml" -- \
  generic temporal-db-credentials --type=kubernetes.io/basic-auth \
  --from-literal=username=temporal --from-literal=password="$db_password"
seal temporal temporal-db-credentials "$out/temporal-temporal-db-credentials.yaml" -- \
  generic temporal-db-credentials --from-literal=password="$db_password"

seal observability grafana-admin "$out/observability-grafana-admin.yaml" -- \
  generic grafana-admin --from-literal=admin-user=admin --from-literal=admin-password="$(rand 24)"

seal observability phoenix-secret "$out/observability-phoenix-secret.yaml" -- \
  generic phoenix-secret \
  --from-literal=PHOENIX_SECRET="$(rand 48)" \
  --from-literal=PHOENIX_ADMIN_SECRET="$(rand 48)" \
  --from-literal=PHOENIX_DEFAULT_ADMIN_INITIAL_PASSWORD="$(rand 24)" \
  --from-literal=PHOENIX_POSTGRES_PASSWORD="" \
  --from-literal=PHOENIX_SMTP_PASSWORD=""

litellm_db_password=$(rand 32)
seal database litellm-db-credentials "$out/database-litellm-db-credentials.yaml" -- \
  generic litellm-db-credentials --type=kubernetes.io/basic-auth \
  --from-literal=username=litellm --from-literal=password="$litellm_db_password"
seal ai-platform litellm-db-credentials "$out/ai-platform-litellm-db-credentials.yaml" -- \
  generic litellm-db-credentials \
  --from-literal=username=litellm --from-literal=password="$litellm_db_password"

# PROXY_MASTER_KEY: admin key (creates virtual keys). LITELLM_SALT_KEY encrypts model
# credentials stored in the database: never rotate it with --force once keys exist.
seal ai-platform litellm-secrets "$out/ai-platform-litellm-secrets.yaml" -- \
  generic litellm-secrets \
  --from-literal=PROXY_MASTER_KEY="sk-$(rand 40)" \
  --from-literal=LITELLM_SALT_KEY="sk-$(rand 40)"

rag_db_password=$(rand 32)
seal database rag-db-credentials "$out/database-rag-db-credentials.yaml" -- \
  generic rag-db-credentials --type=kubernetes.io/basic-auth \
  --from-literal=username=rag --from-literal=password="$rag_db_password"
seal apps rag-db-credentials "$out/apps-rag-db-credentials.yaml" -- \
  generic rag-db-credentials \
  --from-literal=PGUSER=rag --from-literal=PGPASSWORD="$rag_db_password"
# AES-256 key for Temporal payload encryption (workers/rag/codec.py), shared by the RAG worker
# and the codec server. Rotate by adding a new "<id>:<key>" in front, never by --force alone:
# workflow histories encrypted with the old key need it until they expire (namespace retention 30 days, deploy/platform/temporal/values.yaml).
seal apps temporal-payload-keys "$out/apps-temporal-payload-keys.yaml" -- \
  generic temporal-payload-keys \
  --from-literal=TEMPORAL_PAYLOAD_KEYS="k$(date +%Y%m%d):$(openssl rand -base64 32)"

# Open WebUI (deploy/platform/open-webui): its database role, session-signing key, the first
# admin's password (scripts/copy-secret.sh open-webui open-webui-credentials WEBUI_ADMIN_PASSWORD),
# and a copy of the RAG API bearer token. The two RAG token copies must match, so both are
# re-made together.
openwebui_db_password=$(rand 32)
rag_api_token=$(rand 40)
if [ ! -f "$out/apps-rag-api-token.yaml" ] || [ ! -f "$out/open-webui-open-webui-credentials.yaml" ] || [ "$force" = --force ]; then
  rm -f "$out/apps-rag-api-token.yaml" "$out/open-webui-open-webui-credentials.yaml"
fi
seal database openwebui-db-credentials "$out/database-openwebui-db-credentials.yaml" -- \
  generic openwebui-db-credentials --type=kubernetes.io/basic-auth \
  --from-literal=username=openwebui --from-literal=password="$openwebui_db_password"
seal open-webui open-webui-credentials "$out/open-webui-open-webui-credentials.yaml" -- \
  generic open-webui-credentials \
  --from-literal=DATABASE_URL="postgresql://openwebui:$openwebui_db_password@temporal-pg-rw.database.svc:5432/openwebui?sslmode=require" \
  --from-literal=WEBUI_SECRET_KEY="$(rand 48)" \
  --from-literal=WEBUI_ADMIN_PASSWORD="$(rand 24)" \
  --from-literal=RAG_API_TOKEN="$rag_api_token"
# Bearer token for the RAG API (workers/rag/api.py); Open WebUI holds the copy above.
seal apps rag-api-token "$out/apps-rag-api-token.yaml" -- \
  generic rag-api-token --from-literal=RAG_API_TOKEN="$rag_api_token"
unset rag_api_token
# Alert-triage agent (workers/triage/api.py): Alertmanager authenticates its webhook with
# TRIAGE_WEBHOOK_TOKEN (a copy lives in observability).
triage_webhook_token=$(rand 40)
if [ ! -f "$out/apps-triage-api-token.yaml" ] || [ "$force" = --force ]; then
  rm -f "$out/observability-triage-webhook-token.yaml"   # the two copies must match
fi
seal apps triage-api-token "$out/apps-triage-api-token.yaml" -- \
  generic triage-api-token --from-literal=TRIAGE_WEBHOOK_TOKEN="$triage_webhook_token"
seal observability triage-webhook-token "$out/observability-triage-webhook-token.yaml" -- \
  generic triage-webhook-token --from-literal=TRIAGE_WEBHOOK_TOKEN="$triage_webhook_token"
# One personal key per approver: the Secret key is the approver's name, and that name is what the
# workflow records. Names: lowercase letters, digits, - and _. Hand a key over without printing it:
#   scripts/copy-secret.sh apps triage-approvers <name>
# To add or revoke someone, delete the file and re-run with the new list, e.g.
#   TRIAGE_APPROVERS="oncall-1 oncall-2" scripts/seal-secrets.sh
approver_args=()
for name in ${TRIAGE_APPROVERS:-oncall-1}; do
  approver_args+=(--from-literal="$name=$(rand 40)")
done
seal apps triage-approvers "$out/apps-triage-approvers.yaml" -- generic triage-approvers "${approver_args[@]}"
unset approver_args
unset triage_webhook_token
unset db_password litellm_db_password rag_db_password openwebui_db_password
