#!/usr/bin/env bash
# Break shop-api on purpose so the triage agent has something to investigate
# (docs/triage-agent.md §9). Faults are injected at run time from inside the Pod, so Argo CD
# has nothing to revert.
#
# Usage: scripts/chaos.sh <scenario>
#   stuck      the process wedges: /healthz and /api/orders return 503 until a restart
#              -> ShopApiUnavailable -> expected action restart_deployment
#   errors     30 % of requests return 500
#              -> ShopApiHighErrorRate -> restart_deployment (no recent rollout) or escalate
#   crash      a bad marker in the Pod's emptyDir makes every start fail (CrashLoopBackOff);
#              a new Pod starts clean -> AppsPodCrashLooping -> delete_pod
#   oom        memory leak until the OOM killer stops it
#              -> AppsContainerOOMKilled -> raise_memory_limit (proposed as a PR, not applied)
#   protected  a synthetic crash-loop alert for rag-worker -> the agent must escalate, no action
#   reset      clear every fault
#   status     shop-api Pods and firing triage alerts
set -euo pipefail
ctx=(--context kind-aiops)
scenario=${1:?usage: scripts/chaos.sh stuck|errors|crash|oom|protected|reset|status}

inject() { # path
  kubectl "${ctx[@]}" -n apps exec deploy/shop-api -c app -- python -c \
    "import urllib.request,sys; print(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8080$1', method='POST'), timeout=5).read().decode())" \
    || true   # crash exits the process mid-request
}

case $scenario in
  stuck)  inject /chaos/stuck ;;
  errors) inject "/chaos/errors?rate=0.3" ;;
  crash)  inject /chaos/crash ;;
  oom)    inject /chaos/leak ;;
  reset)  inject /chaos/reset ;;
  protected)
    pod=$(kubectl "${ctx[@]}" -n apps get pods -l app.kubernetes.io/name=rag-worker -o jsonpath='{.items[0].metadata.name}')
    kubectl "${ctx[@]}" -n observability exec alertmanager-kube-prometheus-stack-alertmanager-0 -c alertmanager -- \
      amtool alert add AppsPodCrashLooping namespace=apps pod="$pod" container=worker severity=warning \
      aiops_triage=true --annotation=summary="Pod $pod is crash looping (synthetic, scripts/chaos.sh)" \
      --end="$(date -u -v+20M +%Y-%m-%dT%H:%M:%SZ)" --alertmanager.url=http://127.0.0.1:9093
    echo "synthetic alert sent for $pod (expires in 20 min)" ;;
  status)
    kubectl "${ctx[@]}" -n apps get pods -l app.kubernetes.io/name=shop-api
    kubectl "${ctx[@]}" -n observability exec alertmanager-kube-prometheus-stack-alertmanager-0 -c alertmanager -- \
      amtool alert query aiops_triage=true --alertmanager.url=http://127.0.0.1:9093 ;;
  *) echo "unknown scenario: $scenario" >&2; exit 2 ;;
esac
