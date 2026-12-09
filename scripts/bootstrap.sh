#!/usr/bin/env bash
# Create the aiops kind cluster, enable audit logging, install Cilium and Argo CD.
# The root app-of-apps is registered only after ./scripts/set-repo-url.sh has been run.
set -euo pipefail

cd "$(dirname "$0")/.."
CILIUM_VERSION="${CILIUM_VERSION:-1.20.5}"
ARGOCD_CHART_VERSION="${ARGOCD_CHART_VERSION:-10.20.4}"

if ! kind get clusters | grep -qx aiops; then
  kind create cluster --config cluster/kind-config.yaml
fi
kubectl config use-context kind-aiops

./scripts/enable-audit.sh

helm repo add cilium https://helm.cilium.io >/dev/null
helm repo add argo https://argoproj.github.io/argo-helm >/dev/null
helm repo update cilium argo >/dev/null

helm upgrade --install cilium cilium/cilium --version "$CILIUM_VERSION" \
  --namespace kube-system \
  --values deploy/platform/cilium/values.yaml \
  --set k8sServiceHost=aiops-control-plane \
  --wait
kubectl -n kube-system rollout status ds/cilium --timeout=300s
kubectl -n kube-system rollout status deploy/coredns --timeout=300s

# Namespaces with Pod Security Admission labels must exist before anything lands in them.
kubectl apply -f deploy/platform/security-baseline/namespaces.yaml

helm upgrade --install argocd argo/argo-cd --version "$ARGOCD_CHART_VERSION" \
  --namespace argocd \
  --values deploy/platform/argocd/values.yaml \
  --wait

# AppProjects must exist before the root app; afterwards the root app manages them.
kubectl apply -f deploy/root/apps/projects.yaml

if grep -q 'repoURL: REPO_URL' deploy/root/root-app.yaml; then
  echo "Repo URL not set yet: skipping the root app-of-apps (run ./scripts/set-repo-url.sh first)."
else
  kubectl apply -f deploy/root/root-app.yaml
fi

echo
echo "Argo CD admin password (rotate it, then delete the initial secret):"
echo "  kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d"
echo "UI: kubectl -n argocd port-forward svc/argocd-server 8080:80  ->  http://localhost:8080"
