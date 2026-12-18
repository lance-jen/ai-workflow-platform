#!/usr/bin/env bash
# Secrets for the ops MCP server and the Ansible worker (docs/mcp.md). Plain values never touch
# the repo or the terminal: they go straight into kubeseal; the SSH private key lives in a temp
# dir that is removed on exit.
#
#   scripts/ops-secrets.sh clients [--force]   token per MCP client -> apps-ops-mcp-clients.yaml
#   scripts/ops-secrets.sh ansible [--force]   SSH key for the Ollama host -> apps-ops-ansible-ssh.yaml,
#                                              prints the authorized_keys line to install on the host
# Env: OPS_MCP_CLIENTS (default "opencode"); for "ansible", ANSIBLE_HOST and ANSIBLE_USER (the
#      Ollama host's LAN address and SSH user, required, so the repo names neither) and
#      ANSIBLE_FROM (source address the host sees; default this Mac's en0 address).
set -euo pipefail
cd "$(dirname "$0")/.."
what=${1:?usage: scripts/ops-secrets.sh clients|ansible [--force]}
dir=deploy/platform/secrets
seal() { kubeseal --context kind-aiops --controller-namespace kube-system \
           --controller-name sealed-secrets-controller --format yaml > "$1"; }

case $what in
clients)
  out=$dir/apps-ops-mcp-clients.yaml
  if [ -f "$out" ] && [ "${2:-}" != --force ]; then echo "keep   $out"; exit 0; fi
  args=()
  for c in $(echo "${OPS_MCP_CLIENTS:-opencode}" | tr ',' ' '); do
    args+=("--from-literal=$c=$(openssl rand -hex 32)")
  done
  kubectl create secret generic ops-mcp-clients --namespace apps "${args[@]}" --dry-run=client -o yaml | seal "$out"
  unset args
  echo "sealed $out (clients: ${OPS_MCP_CLIENTS:-opencode})"
  ;;
ansible)
  out=$dir/apps-ops-ansible-ssh.yaml
  if [ -f "$out" ] && [ "${2:-}" != --force ]; then echo "keep   $out"; exit 0; fi
  host=${ANSIBLE_HOST:?set ANSIBLE_HOST to the Ollama host LAN address}
  user=${ANSIBLE_USER:?set ANSIBLE_USER to the SSH user on the Ollama host}
  from=${ANSIBLE_FROM:-$(ipconfig getifaddr en0)}
  tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
  ssh-keygen -q -t ed25519 -N '' -C "ops-ansible@aiops" -f "$tmp/id_ed25519"
  # Pin the host key this Mac already trusts, not whatever answers a fresh scan.
  ssh-keygen -F "$host" -f "$HOME/.ssh/known_hosts" | grep -v '^#' | grep ed25519 > "$tmp/known_hosts" \
    || { echo "no ed25519 key for $host in ~/.ssh/known_hosts: ssh to it once first" >&2; exit 1; }
  kubectl create secret generic ops-ansible-ssh --namespace apps \
      --from-file=id_ed25519="$tmp/id_ed25519" --from-file=known_hosts="$tmp/known_hosts" \
      --from-literal=host="$host" --from-literal=user="$user" --dry-run=client -o yaml | seal "$out"
  cp "$tmp/id_ed25519.pub" deploy/platform/secrets/ops-ansible.pub
  echo "sealed $out; public key in deploy/platform/secrets/ops-ansible.pub"
  echo "authorized_keys line for $user@$host (no pty, no forwarding, only from $from):"
  echo "restrict,from=\"$from\" $(cat "$tmp/id_ed25519.pub")"
  ;;
*) echo "unknown: $what" >&2; exit 1 ;;
esac
