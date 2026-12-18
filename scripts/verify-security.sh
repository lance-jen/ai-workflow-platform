#!/usr/bin/env bash
# Behavioural tests of the aiops security baseline: admission, network policy, RBAC, audit.
# Applies the baseline manifests directly, so it also works before Argo CD is wired to the repo.
set -u
cd "$(dirname "$0")/.."
K="kubectl --context kind-aiops"
pass=0; fail=0
ok()  { echo "PASS  $*"; pass=$((pass+1)); }
bad() { echo "FAIL  $*"; fail=$((fail+1)); }

$K apply -f deploy/platform/security-baseline/ -f deploy/platform/admission-policies/ \
  -f deploy/platform/ollama-external/ -f deploy/apps/triage-agent/ >/dev/null || bad "apply baseline"
sleep 5

echo "--- VAP type checking"
$K get validatingadmissionpolicy -o jsonpath='{range .items[*]}{.metadata.name}{" warnings="}{.status.typeChecking.expressionWarnings}{"\n"}{end}'

pod() { # name ns image labels(json) automount(true|false|omit) limits(yes|no)
  local name=$1 ns=$2 image=$3 labels=$4 automount=$5 limits=$6
  local am="" res=""
  [ "$automount" != omit ] && am="automountServiceAccountToken: $automount"
  [ "$limits" = yes ] && res='resources: {requests: {cpu: 10m, memory: 16Mi}, limits: {memory: 64Mi}}'
  cat <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: $name
  namespace: $ns
  labels: $labels
spec:
  $am
  securityContext:
    runAsNonRoot: true
    runAsUser: 100
    seccompProfile: {type: RuntimeDefault}
  containers:
    - name: c
      image: $image
      command: ["sleep", "3600"]
      securityContext:
        allowPrivilegeEscalation: false
        capabilities: {drop: ["ALL"]}
      $res
EOF
}
expect_deny() { # desc manifest
  if out=$(echo "$2" | $K apply --dry-run=server -f - 2>&1); then bad "$1 (was allowed)"; else ok "$1 -> $(echo "$out" | grep -oE 'denied request: .{0,80}|violates PodSecurity.{0,60}' | head -1)"; fi
}

echo "--- admission"
IMG=curlimages/curl:8.11.1
expect_deny "apps: :latest image denied"      "$(pod t1 apps curlimages/curl:latest '{}' false yes)"
expect_deny "apps: untagged image denied"     "$(pod t2 apps curlimages/curl '{}' false yes)"
expect_deny "apps: missing limits denied"     "$(pod t3 apps $IMG '{}' false no)"
expect_deny "apps: explicit SA token denied"   "$(pod t4 apps $IMG '{}' true yes)"
# MutatingAdmissionPolicy default-no-sa-token: an unspecified token becomes false.
am=$(pod t8 apps $IMG '{}' omit yes | $K apply --dry-run=server -o jsonpath='{.spec.automountServiceAccountToken}' -f - 2>/dev/null || true)
if [ "$am" = false ]; then ok "apps: unspecified SA token defaulted to false"; else bad "apps: unspecified SA token not defaulted (got '${am}')"; fi
priv=$(pod t5 apps $IMG '{}' false yes | sed 's/allowPrivilegeEscalation: false/privileged: true/')
expect_deny "apps: privileged denied by PSA"  "$priv"
if pod t6 apps $IMG '{}' false yes | $K apply --dry-run=server -f - >/dev/null 2>&1; then ok "apps: compliant pod allowed"; else bad "apps: compliant pod denied"; fi
if pod t7 apps $IMG '{"aiops/needs-kube-api": "true"}' omit yes | $K apply --dry-run=server -f - >/dev/null 2>&1; then ok "apps: kube-api pod may mount token"; else bad "apps: kube-api pod denied"; fi

echo "--- network policy (real pods)"
$K -n apps delete pod plain worker --ignore-not-found --now >/dev/null 2>&1   # only our probes
$K -n ai-platform delete pod probe-litellm --ignore-not-found --now >/dev/null 2>&1
pod plain apps $IMG '{}' false yes | $K apply -f - >/dev/null
pod worker apps $IMG '{"aiops/role": "temporal-worker"}' false yes | $K apply -f - >/dev/null
pod probe-litellm ai-platform $IMG '{"app.kubernetes.io/name": "litellm"}' false yes | $K apply -f - >/dev/null
# observability has no egress policy, so this pod isolates the database namespace's ingress policy.
$K -n observability delete pod outsider --now >/dev/null 2>&1
pod outsider observability $IMG '{}' false yes | $K apply -f - >/dev/null
$K -n apps wait --for=condition=Ready pod/plain pod/worker --timeout=120s >/dev/null
$K -n ai-platform wait --for=condition=Ready pod/probe-litellm --timeout=120s >/dev/null
$K -n observability wait --for=condition=Ready pod/outsider --timeout=120s >/dev/null
try() { $K -n "$1" exec "$2" -- curl -s -m 5 -o /dev/null -w '%{http_code}' "$3" 2>/dev/null || true; }
reach() { local c; c=$(try "$1" "$2" "$3"); if [ -n "$c" ] && [ "$c" != 000 ]; then ok "$4 (http $c)"; else bad "$4 (blocked)"; fi; }
block() { local c; c=$(try "$1" "$2" "$3"); if [ -z "$c" ] || [ "$c" = 000 ]; then ok "$4"; else bad "$4 (got http $c)"; fi; }
if $K -n apps exec plain -- nslookup kubernetes.default.svc.cluster.local >/dev/null 2>&1 || \
   $K -n apps exec plain -- curl -s -m 5 -o /dev/null https://kubernetes.default.svc 2>&1 | grep -qv "Could not resolve"; then ok "apps: DNS allowed"; fi
block apps plain   https://github.com                         "apps: plain pod cannot reach internet"
block apps worker  https://github.com                         "apps: worker cannot reach internet"
block apps worker  http://host.docker.internal:11434/api/version "apps: worker cannot reach Ollama directly"
block apps worker  http://ollama.ai-platform:11434/api/version   "apps: worker cannot reach Ollama via service"
reach ai-platform probe-litellm http://host.docker.internal:11434/api/version "ai-platform: litellm reaches Ollama host"
# The path LiteLLM really uses. Needs 200, not just a reply: Ollama answers 403 to Host headers it
# does not trust (the short name ollama.ai-platform), and the CNP must allow the queried FQDN.
c=$(try ai-platform probe-litellm http://ollama.ai-platform.svc.cluster.local:11434/api/version)
if [ "$c" = 200 ]; then ok "ai-platform: litellm reaches Ollama via service FQDN (http 200)"; else bad "ai-platform: litellm via service FQDN (got ${c:-none})"; fi
block ai-platform probe-litellm https://github.com                  "ai-platform: litellm cannot reach internet"
block ai-platform probe-litellm http://1.1.1.1                      "ai-platform: litellm cannot reach raw IPs"

echo "--- temporal isolation"
TF=temporal-frontend.temporal.svc
# Reached = anything but a timeout: a gRPC server keeps a telnet:// connection open (looks like a
# drop), so send a TLS ClientHello instead; plaintext and mTLS servers both answer at once.
tcp() { local rc=0; $K -n "$1" exec "$2" -- curl -sk -m 5 -o /dev/null https://$3 >/dev/null 2>&1 || rc=$?; [ "$rc" != 28 ]; }
if tcp apps worker $TF:7233; then ok "temporal: labelled worker reaches the frontend"; else bad "temporal: labelled worker cannot reach the frontend"; fi
if tcp apps plain $TF:7233; then bad "temporal: unlabelled pod in apps reached the frontend"; else ok "temporal: unlabelled pod in apps cannot reach the frontend"; fi
if tcp observability outsider $TF:7233; then bad "temporal: pod in observability reached the frontend"; else ok "temporal: pod in observability cannot reach the frontend"; fi
if tcp observability outsider temporal-history-headless.temporal.svc:7234; then bad "temporal: outside pod reached history"; else ok "temporal: outside pod cannot reach history"; fi
# mTLS: reaching the port is not enough. A labelled pod without a client certificate must be
# refused during the TLS handshake (TLS 1.3 "certificate required" alert).
out=$($K -n apps exec worker -- curl -sS -k -m 5 https://$TF:7233 2>&1 || true)
if echo "$out" | grep -qiE "certificate required|alert|handshake"; then ok "temporal: client without certificate refused by mTLS"
else bad "temporal: client without certificate was not refused ($(echo "$out" | head -c 120))"; fi
if $K -n apps get deploy rag-worker >/dev/null 2>&1; then
  if $K -n apps logs deploy/rag-worker --since=24h 2>/dev/null | grep -q "worker started on task queue"; then
    ok "temporal: rag-worker connected with its client certificate"; else bad "temporal: rag-worker has not connected"; fi
fi

echo "--- open-webui isolation"
if $K get ns open-webui >/dev/null 2>&1 && $K -n apps get deploy rag-api >/dev/null 2>&1; then
  $K -n open-webui delete pod probe-plain probe-owui --ignore-not-found --now >/dev/null 2>&1
  pod probe-plain open-webui $IMG '{}' false yes | $K apply -f - >/dev/null
  pod probe-owui open-webui $IMG '{"app.kubernetes.io/name": "open-webui"}' false yes | $K apply -f - >/dev/null
  $K -n open-webui wait --for=condition=Ready pod/probe-plain pod/probe-owui --timeout=120s >/dev/null
  RA=http://rag-api.apps.svc.cluster.local:8082
  reach open-webui probe-owui  $RA/healthz      "open-webui: Open WebUI reaches the RAG API"
  block open-webui probe-plain $RA/healthz      "open-webui: other pods in the namespace cannot reach the RAG API"
  block apps worker            $RA/healthz      "apps: workers cannot call the RAG API"
  c=$(try open-webui probe-owui $RA/v1/models)
  [ "$c" = 401 ] && ok "open-webui: RAG API without bearer token gets 401" || bad "open-webui: RAG API without token (got ${c:-none})"
  reach open-webui probe-owui  http://litellm.ai-platform.svc:4000/health/liveliness "open-webui: Open WebUI reaches LiteLLM"
  block open-webui probe-plain http://litellm.ai-platform.svc:4000/health/liveliness "open-webui: other pods cannot call LiteLLM"
  block open-webui probe-owui  https://github.com "open-webui: Open WebUI cannot reach the internet"
  block open-webui probe-owui  http://temporal-frontend.temporal.svc:7233 "open-webui: Open WebUI cannot reach Temporal directly"
  block open-webui probe-owui  http://triage-api.apps.svc:8080/healthz "open-webui: Open WebUI cannot reach the triage API"
  $K -n open-webui delete pod probe-plain probe-owui --now >/dev/null 2>&1
else
  echo "skip  open-webui checks (Open WebUI or the RAG API is not deployed)"
fi

echo "--- database isolation"
PG=temporal-pg-rw.database.svc
# curl telnet:// connects and returns at once on success; a dropped SYN times out (exit 28).
if $K -n observability exec outsider -- curl -s -m 5 telnet://$PG:5432 </dev/null >/dev/null 2>&1; then
  bad "database: pod outside temporal reached Postgres"; else ok "database: pod outside temporal cannot reach Postgres"; fi
if $K -n temporal exec deploy/temporal-admintools -- nc -z -w 5 $PG 5432 >/dev/null 2>&1; then
  ok "database: temporal reaches Postgres"; else bad "database: temporal cannot reach Postgres"; fi
# Only the RAG worker may reach Postgres from apps; a generic Temporal worker may not.
if $K -n apps exec worker -- curl -s -m 5 telnet://$PG:5432 </dev/null >/dev/null 2>&1; then
  bad "database: generic worker in apps reached Postgres"; else ok "database: generic worker in apps cannot reach Postgres"; fi
if $K -n apps get deploy rag-worker >/dev/null 2>&1; then
  if $K -n apps exec deploy/rag-worker -- python -c "import socket; socket.create_connection(('$PG', 5432), 5)" >/dev/null 2>&1; then
    ok "database: rag-worker reaches Postgres"; else bad "database: rag-worker cannot reach Postgres"; fi
  if $K -n apps exec deploy/rag-worker -- python -c "import socket; socket.create_connection(('1.1.1.1', 443), 5)" >/dev/null 2>&1; then
    bad "apps: rag-worker reached the internet"; else ok "apps: rag-worker cannot reach the internet"; fi
fi
# Role isolation inside the shared instance: litellm may not read Temporal's tables.
lpw=$($K -n database get secret litellm-db-credentials -o jsonpath='{.data.password}' | base64 -d)
out=$($K -n database exec temporal-pg-1 -c postgres -- env PGPASSWORD="$lpw" psql -h 127.0.0.1 -U litellm -d temporal -tAc 'select count(*) from executions' 2>&1 || true)
unset lpw
if echo "$out" | grep -qiE "permission denied|not permitted|no pg_hba|does not exist"; then ok "database: litellm role cannot read Temporal tables"; else bad "database: litellm role read Temporal tables ($out)"; fi
rpw=$($K -n database get secret rag-db-credentials -o jsonpath='{.data.password}' 2>/dev/null | base64 -d)
if [ -n "$rpw" ]; then
  out=$($K -n database exec temporal-pg-1 -c postgres -- env PGPASSWORD="$rpw" psql -h 127.0.0.1 -U rag -d litellm -tAc 'select count(*) from "LiteLLM_VerificationToken"' 2>&1 || true)
  if echo "$out" | grep -qiE "permission denied|not permitted|no pg_hba|does not exist"; then ok "database: rag role cannot read LiteLLM keys"; else bad "database: rag role read LiteLLM keys ($out)"; fi
fi
unset rpw

echo "--- gateway (https://*.aiops.localhost, scripts/edge.sh)"
CA="$HOME/.config/aiops-ca/ca.crt"
if [ -f "$CA" ] && docker ps --format '{{.Names}}' | grep -qx aiops-edge; then
  c=$(curl -s -o /dev/null -m 10 --cacert "$CA" -w '%{http_code}' https://grafana.aiops.localhost/api/health || true)
  [ "$c" = 200 ] && ok "gateway: TLS verifies against the local CA (grafana 200)" || bad "gateway: grafana via TLS (got $c)"
  c=$(curl -s -o /dev/null -m 10 --cacert "$CA" -w '%{http_code}' https://unknown.aiops.localhost/ || true)
  [ "$c" = 404 ] && ok "gateway: unknown host gets 404" || bad "gateway: unknown host (got $c)"
  c=$(curl -s -o /dev/null -m 10 --cacert "$CA" -w '%{http_code}' https://litellm.aiops.localhost/key/list || true)
  [ "$c" = 401 ] && ok "gateway: LiteLLM admin API needs a key (401)" || bad "gateway: LiteLLM /key/list without key (got $c)"
  c=$(curl -s -o /dev/null -m 10 --cacert "$CA" -w '%{http_code}' -X POST -H 'content-type: application/json' \
        -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' https://mcp.aiops.localhost/mcp || true)
  [ "$c" = 401 ] && ok "gateway: ops MCP server needs a client token (401)" || bad "gateway: MCP without token (got $c)"
  # Routes from namespaces outside the allow-list must not attach.
  cat <<EOF | $K apply -f - >/dev/null
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata: { name: rogue, namespace: apps }
spec:
  parentRefs: [{ name: aiops, namespace: gateway }]
  hostnames: ["rogue.aiops.localhost"]
  rules: [{ backendRefs: [{ name: kubernetes, port: 443 }] }]
EOF
  sleep 5
  st=$($K -n apps get httproute rogue -o jsonpath='{.status.parents[0].conditions[?(@.type=="Accepted")].reason}')
  [ "$st" = NotAllowedByListeners ] && ok "gateway: route from apps namespace rejected ($st)" || bad "gateway: route from apps namespace (reason ${st:-none})"
  $K -n apps delete httproute rogue >/dev/null 2>&1
else
  echo "skip  gateway checks (run scripts/gateway-cert.sh and scripts/edge.sh start)"
fi

echo "--- RBAC"

can() { $K auth can-i "$@" 2>/dev/null; }
r=system:serviceaccount:apps:triage-reader; m=system:serviceaccount:apps:triage-remediator
[ "$(can list pods -A --as $r)" = yes ] && ok "reader can list pods" || bad "reader cannot list pods"
[ "$(can get pods --subresource=log -n kube-system --as $r)" = yes ] && ok "reader can read logs" || bad "reader cannot read logs"
[ "$(can get secrets -A --as $r)" = no ] && ok "reader cannot read secrets" || bad "reader can read secrets"
[ "$(can create pods/exec -n apps --as $r)" = no ] && ok "reader cannot exec" || bad "reader can exec"
[ "$(can patch deployments -n apps --as $m)" = yes ] && ok "remediator can patch deployments in apps" || bad "remediator cannot patch"
[ "$(can patch deployments -n kube-system --as $m)" = no ] && ok "remediator cannot patch kube-system" || bad "remediator can patch kube-system"
[ "$(can get secrets -n apps --as $m)" = no ] && ok "remediator cannot read secrets" || bad "remediator can read secrets"
o=system:serviceaccount:apps:ops-mcp
[ "$(can get pods --subresource=log -n apps --as $o)" = yes ] && ok "ops-mcp can read logs in apps" || bad "ops-mcp cannot read logs in apps"
[ "$(can list pods -n kube-system --as $o)" = no ] && ok "ops-mcp cannot read outside apps" || bad "ops-mcp can read kube-system"
[ "$(can delete pods -n apps --as $o)" = no ] && ok "ops-mcp cannot delete pods (requests go through approval)" || bad "ops-mcp can delete pods"
[ "$(can get secrets -n apps --as $o)" = no ] && ok "ops-mcp cannot read secrets" || bad "ops-mcp can read secrets"

[ "$(can patch deployments -n apps --as $r)" = no ] && ok "reader cannot patch deployments" || bad "reader can patch deployments"
[ "$(can delete pods -n observability --as $m)" = no ] && ok "remediator cannot delete pods outside apps" || bad "remediator can delete pods outside apps"

echo "--- triage agent network (docs/triage-agent.md §8)"
# Probe pods carry the same labels as the real workers, so the same policies select them.
$K -n apps delete pod probe-act probe-read --ignore-not-found --now >/dev/null 2>&1
pod probe-act apps $IMG '{"aiops/role": "temporal-client", "aiops/needs-kube-api": "true", "app.kubernetes.io/name": "triage-worker-act"}' false yes | $K apply -f - >/dev/null
pod probe-read apps $IMG '{"aiops/role": "temporal-worker", "aiops/needs-kube-api": "true", "app.kubernetes.io/name": "triage-worker-read"}' false yes | $K apply -f - >/dev/null
$K -n apps wait --for=condition=Ready pod/probe-act pod/probe-read --timeout=120s >/dev/null
TA=http://triage-api.apps.svc:8080
block apps probe-act http://litellm.ai-platform.svc:4000/health/liveliness "triage: act worker cannot reach LiteLLM"
reach apps probe-read http://litellm.ai-platform.svc:4000/health/liveliness "triage: read worker reaches LiteLLM"
reach apps probe-read http://kube-prometheus-stack-prometheus.observability.svc:9090/-/ready "triage: read worker reaches Prometheus"
block apps probe-act http://kube-prometheus-stack-prometheus.observability.svc:9090/-/ready "triage: act worker cannot query Prometheus"
# Slack ChatOps bot: Slack by FQDN, nothing else outside Temporal/OTel.
$K -n apps delete pod probe-slack --ignore-not-found --now >/dev/null 2>&1
pod probe-slack apps $IMG '{"aiops/role": "temporal-client", "app.kubernetes.io/name": "triage-slack"}' false yes | $K apply -f - >/dev/null
$K -n apps wait --for=condition=Ready pod/probe-slack --timeout=120s >/dev/null
reach apps probe-slack https://slack.com/api/api.test "slack: bot reaches the Slack API by FQDN"
block apps probe-slack https://github.com "slack: bot cannot reach other sites"
block apps probe-slack http://litellm.ai-platform.svc:4000/health/liveliness "slack: bot cannot reach LiteLLM"
block apps probe-slack http://kube-prometheus-stack-prometheus.observability.svc:9090/-/ready "slack: bot cannot query Prometheus"
$K -n apps delete pod probe-slack --now >/dev/null 2>&1
# Ops MCP server and Ansible worker: MCP reads Prometheus but no LLM; only the Ansible worker
# reaches the Ollama host's SSH port.
$K -n apps delete pod probe-mcp probe-ansible --ignore-not-found --now >/dev/null 2>&1
pod probe-mcp apps $IMG '{"aiops/role": "temporal-client", "aiops/needs-kube-api": "true", "app.kubernetes.io/name": "ops-mcp"}' false yes | $K apply -f - >/dev/null
pod probe-ansible apps $IMG '{"aiops/role": "temporal-client", "app.kubernetes.io/name": "ops-ansible"}' false yes | $K apply -f - >/dev/null
$K -n apps wait --for=condition=Ready pod/probe-mcp pod/probe-ansible --timeout=120s >/dev/null
reach apps probe-mcp http://kube-prometheus-stack-prometheus.observability.svc:9090/-/ready "mcp: server reaches Prometheus"
block apps probe-mcp http://litellm.ai-platform.svc:4000/health/liveliness "mcp: server cannot reach LiteLLM"
block apps probe-mcp https://github.com "mcp: server cannot reach the internet"
# The host address comes from the live policy, so the script names no LAN address.
OLLAMA_LAN=$($K -n apps get ciliumnetworkpolicy ops-ansible-egress -o jsonpath='{.spec.egress[0].toCIDR[0]}' | cut -d/ -f1)
if tcp apps probe-ansible "$OLLAMA_LAN:22"; then ok "ansible: worker reaches the Ollama host on 22"; else bad "ansible: worker cannot reach the Ollama host"; fi
if tcp apps probe-mcp "$OLLAMA_LAN:22"; then bad "ansible: MCP server reached the Ollama host's SSH"; else ok "ansible: other pods cannot reach the Ollama host's SSH"; fi
block apps probe-ansible https://github.com "ansible: worker cannot reach the internet"
$K -n apps delete pod probe-mcp probe-ansible --now >/dev/null 2>&1
if $K -n apps get deploy triage-api >/dev/null 2>&1; then
  AM=alertmanager-kube-prometheus-stack-alertmanager-0
  # Retried: the Alertmanager image's busybox wget sometimes segfaults (exit 139) on its own.
  am_ok=""
  for _ in 1 2 3 4 5 6; do
    if $K -n observability exec $AM -c alertmanager -- wget -qO- -T 5 $TA/healthz >/dev/null 2>&1; then am_ok=1; break; fi
    sleep 2
  done
  if [ -n "$am_ok" ]; then
    ok "triage: Alertmanager reaches the webhook"; else bad "triage: Alertmanager cannot reach the webhook"; fi
  block observability outsider $TA/healthz "triage: other observability pods cannot reach the webhook"
  block apps plain $TA/healthz "triage: other apps pods cannot reach the webhook"
  block apps probe-read http://triage-api.apps.svc:8090/healthz "triage: approval page is not reachable inside the cluster"
  c=$($K -n observability exec $AM -c alertmanager -- wget -S -qO- -T 5 --post-data='{}' $TA/v1/alertmanager 2>&1 | grep -o 'HTTP/1.[01] [0-9]*' | tail -1 || true)
  case "$c" in *401) ok "triage: webhook rejects requests without the token";; *) bad "triage: webhook without token got '$c'";; esac
else
  echo "skip  triage-api checks (not deployed)"
fi
$K -n apps delete pod probe-act probe-read --now >/dev/null 2>&1

echo "--- PII redaction (OTel Collector, docs/security.md LLM02)"
# Masking at the collector only works if it is on every pipeline and nothing can go around it.
pii_pipes=$($K -n observability get cm otel-collector -o jsonpath='{.data.relay}' | python3 -c '
import sys, yaml
p = yaml.safe_load(sys.stdin)["service"]["pipelines"]
print(" ".join(n for n in ("traces", "logs") if "transform/pii-redact" in p.get(n, {}).get("processors", [])))')
[ "$pii_pipes" = "traces logs" ] && ok "pii: redaction runs on the traces and logs pipelines" || bad "pii: redaction missing from a pipeline ($pii_pipes)"
if tcp apps worker phoenix-svc.observability.svc:6006; then bad "pii: worker reached Phoenix directly (bypasses redaction)"; else ok "pii: worker cannot write to Phoenix directly"; fi
if tcp apps worker loki.observability.svc:3100; then bad "pii: worker reached Loki directly (bypasses redaction)"; else ok "pii: worker cannot write to Loki directly"; fi
if tcp observability outsider phoenix-svc.observability.svc:6006; then bad "pii: other observability pod reached Phoenix"; else ok "pii: other observability pods cannot reach Phoenix"; fi
if tcp observability outsider loki.observability.svc:3100; then bad "pii: other observability pod reached Loki"; else ok "pii: other observability pods cannot reach Loki"; fi
pii_tempo=$($K -n observability get cm otel-collector -o jsonpath='{.data.relay}' | python3 -c '
import sys, yaml
p = yaml.safe_load(sys.stdin)["service"]["pipelines"]
tempo = [v for k, v in p.items() if k.startswith("traces") and any(e.endswith("/tempo") for e in v["exporters"])]
print(bool(tempo) and all("transform/pii-redact" in v["processors"] for k, v in p.items() if k.startswith("traces")))')
[ "$pii_tempo" = "True" ] && ok "pii: every traces pipeline (Phoenix, sampled Tempo) masks PII" || bad "pii: a traces pipeline skips redaction or Tempo is not fed"
# A refused connection also counts as "reached" in tcp(), so a crashed Tempo would show up as
# three bypasses: check it is up first.
if [ "$($K -n observability get pod tempo-0 -o jsonpath='{.status.containerStatuses[0].ready}' 2>/dev/null)" = true ]; then
  ok "tempo: running (the isolation checks below are meaningful)"; else bad "tempo: not ready, so the Tempo isolation checks below cannot pass"; fi
if tcp apps worker tempo.observability.svc:4317; then bad "pii: worker reached Tempo directly (bypasses redaction)"; else ok "pii: worker cannot write to Tempo directly"; fi
if tcp observability outsider tempo.observability.svc:4317; then bad "pii: other observability pod reached Tempo ingest"; else ok "pii: other observability pods cannot write to Tempo"; fi
if tcp observability outsider tempo.observability.svc:3200; then bad "pii: other observability pod queried Tempo"; else ok "pii: other observability pods cannot query Tempo"; fi

echo "--- audit"
# The API server rotates the audit log at 50 MB (every ~30 min here), so search the rotated files too.
AUDIT='/var/log/kubernetes/audit/audit*.log'
if docker exec aiops-control-plane sh -c "grep -qs '\"user\":{\"username\":\"system:serviceaccount:apps:triage-reader\"' $AUDIT"; then
  ok "impersonated triage-reader requests are in the audit log"
else
  # can-i uses SubjectAccessReview by the admin; look for impersonation instead
  docker exec aiops-control-plane sh -c "grep -qs triage-reader $AUDIT" && ok "triage-reader appears in the audit log" || bad "triage-reader missing from audit log"
fi
docker exec aiops-control-plane sh -c "cat $AUDIT | grep -c '\"objectRef\":{\"resource\":\"secrets\"'" | xargs -I{} echo "info  secret events logged: {}"
if docker exec aiops-control-plane sh -c "cat $AUDIT | grep '\"objectRef\":{\"resource\":\"secrets\"'" | grep -q '"requestObject"'; then bad "secret payload leaked into audit log"; else ok "no secret payloads in audit log"; fi

$K -n apps delete pod plain worker --now >/dev/null 2>&1
$K -n ai-platform delete pod probe-litellm --now >/dev/null 2>&1
$K -n observability delete pod outsider --now >/dev/null 2>&1
echo "=== $pass passed, $fail failed"
