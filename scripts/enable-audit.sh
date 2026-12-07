#!/usr/bin/env bash
# Turn on API server audit logging in the aiops cluster (idempotent).
# Same change as on the CKS exam: copy the policy to the node, add flags and hostPath volumes
# to the kube-apiserver static Pod manifest, wait for the API server to come back.
set -euo pipefail

cd "$(dirname "$0")/.."
node=aiops-control-plane
manifest=/etc/kubernetes/manifests/kube-apiserver.yaml
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

docker exec "$node" mkdir -p /etc/kubernetes/audit /var/log/kubernetes/audit
docker cp cluster/audit-policy.yaml "$node":/etc/kubernetes/audit/policy.yaml

docker cp "$node":"$manifest" "$tmp/kube-apiserver.yaml"
if grep -q -- '--audit-policy-file' "$tmp/kube-apiserver.yaml"; then
  echo "audit already enabled"
  exit 0
fi

yq -i '
  .spec.containers[0].command += [
    "--audit-policy-file=/etc/kubernetes/audit/policy.yaml",
    "--audit-log-path=/var/log/kubernetes/audit/audit.log",
    "--audit-log-maxage=7",
    "--audit-log-maxbackup=3",
    "--audit-log-maxsize=50"
  ] |
  .spec.containers[0].volumeMounts += [
    {"name": "audit-policy", "mountPath": "/etc/kubernetes/audit", "readOnly": true},
    {"name": "audit-log", "mountPath": "/var/log/kubernetes/audit"}
  ] |
  .spec.volumes += [
    {"name": "audit-policy", "hostPath": {"path": "/etc/kubernetes/audit", "type": "DirectoryOrCreate"}},
    {"name": "audit-log", "hostPath": {"path": "/var/log/kubernetes/audit", "type": "DirectoryOrCreate"}}
  ]
' "$tmp/kube-apiserver.yaml"

# Write in place (cat >) so the kubelet sees one atomic change to the same file.
docker exec -i "$node" sh -c "cat > $manifest" < "$tmp/kube-apiserver.yaml"

echo "waiting for the API server to restart with auditing..."
sleep 10
for _ in $(seq 1 60); do
  kubectl --context kind-aiops get --raw /readyz >/dev/null 2>&1 && break
  sleep 3
done
kubectl --context kind-aiops get --raw /readyz >/dev/null
docker exec "$node" test -s /var/log/kubernetes/audit/audit.log && echo "audit log is being written"
