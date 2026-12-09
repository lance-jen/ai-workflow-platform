#!/usr/bin/env bash
# Publish the Gateway on this Mac: 127.0.0.1:443 -> aiops-worker:8443 (Cilium Envoy, host
# network mode). kind has no LoadBalancer and the cluster was created without port mappings;
# this tiny container on the "kind" Docker network does the mapping without recreating it.
# Bound to 127.0.0.1 only: nothing is reachable from the LAN.
#
# Usage: scripts/edge.sh [start|stop|status]
set -euo pipefail
name=aiops-edge
image=alpine/socat:1.8.0.3
case "${1:-start}" in
  start)
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker run -d --name "$name" --restart unless-stopped --network kind \
      --read-only --cap-drop ALL --security-opt no-new-privileges --memory 32m \
      -p 127.0.0.1:443:8443 "$image" \
      tcp-listen:8443,fork,reuseaddr tcp-connect:aiops-worker:8443 >/dev/null
    "$0" status ;;
  stop) docker rm -f "$name" >/dev/null && echo "stopped" ;;
  status)
    docker ps --filter name="^$name$" --format '{{.Names}} {{.Status}} {{.Ports}}'
    curl -s -o /dev/null -m 5 -w "https://grafana.aiops.localhost -> %{http_code}\n" \
      --cacert "$HOME/.config/aiops-ca/ca.crt" https://grafana.aiops.localhost/api/health || true ;;
  *) sed -n '2,8p' "$0"; exit 1 ;;
esac
