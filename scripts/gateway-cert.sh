#!/usr/bin/env bash
# TLS for the Gateway: a local CA (kept outside the repo, ~/.config/aiops-ca) signs a wildcard
# certificate for *.aiops.localhost. Only the SealedSecret of the leaf certificate is committed.
#
#   scripts/gateway-cert.sh            # create the CA once, issue and seal the certificate
#   scripts/gateway-cert.sh --renew    # issue a new leaf certificate (397 days) with the same CA
#
# Browsers trust the certificate after you add the CA to the login keychain yourself:
#   security add-trusted-cert -r trustRoot -k ~/Library/Keychains/login.keychain-db ~/.config/aiops-ca/ca.crt
set -euo pipefail
cd "$(dirname "$0")/.."
ca_dir="$HOME/.config/aiops-ca"
out=deploy/platform/secrets/gateway-aiops-tls.yaml
mkdir -p "$ca_dir" && chmod 700 "$ca_dir"

if [ ! -f "$ca_dir/ca.key" ]; then
  openssl ecparam -name prime256v1 -genkey -noout -out "$ca_dir/ca.key"
  chmod 600 "$ca_dir/ca.key"
  openssl req -x509 -new -key "$ca_dir/ca.key" -sha256 -days 3650 \
    -subj "/CN=aiops local CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -out "$ca_dir/ca.crt"
  echo "created CA $ca_dir/ca.crt"
fi

if [ -f "$out" ] && [ "${1:-}" != --renew ]; then echo "keep   $out"; exit 0; fi

tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
openssl ecparam -name prime256v1 -genkey -noout -out "$tmp/tls.key"
openssl req -new -key "$tmp/tls.key" -subj "/CN=*.aiops.localhost" -out "$tmp/tls.csr"
cat > "$tmp/ext.cnf" <<'EOF'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=serverAuth
subjectAltName=DNS:*.aiops.localhost,DNS:aiops.localhost
EOF
openssl x509 -req -in "$tmp/tls.csr" -CA "$ca_dir/ca.crt" -CAkey "$ca_dir/ca.key" \
  -CAcreateserial -days 397 -sha256 -extfile "$tmp/ext.cnf" -out "$tmp/tls.crt" 2>/dev/null
cat "$tmp/tls.crt" "$ca_dir/ca.crt" > "$tmp/chain.crt"

kubectl create secret tls aiops-tls --namespace gateway \
  --cert="$tmp/chain.crt" --key="$tmp/tls.key" --dry-run=client -o yaml \
  | kubeseal --context kind-aiops --controller-namespace kube-system \
      --controller-name sealed-secrets-controller --format yaml > "$out"
echo "sealed $out (expires $(openssl x509 -enddate -noout -in "$tmp/tls.crt" | cut -d= -f2))"
