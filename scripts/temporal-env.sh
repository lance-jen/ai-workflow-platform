# Source this to point the temporal CLI (and workers/rag/cli.py) at the cluster over mTLS:
#   source scripts/temporal-env.sh
# Needs the client certificate from scripts/temporal-client-cert.sh.
d="$HOME/.config/aiops-ca/temporal"
export TEMPORAL_ADDRESS=temporal-api.aiops.localhost:443
export TEMPORAL_TLS_SERVER_CA_CERT_PATH="$d/ca.crt"
export TEMPORAL_TLS_CLIENT_CERT_PATH="$d/tls.crt"
export TEMPORAL_TLS_CLIENT_KEY_PATH="$d/tls.key"
unset d
