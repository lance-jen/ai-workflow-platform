#!/usr/bin/env bash
# Week-1 check: can Pods resolve and reach what the platform needs?
# - github.com             (Argo CD repo-server pulls the repo)
# - host.docker.internal   (LiteLLM calls Ollama on the Mac)
set -u
ctx=kind-aiops
img=curlimages/curl:8.11.1
run() {
  kubectl --context "$ctx" -n default run "dnscheck-$1" --rm -i --restart=Never --quiet \
    --image="$img" --command -- sh -c "$2" 2>&1 | tail -1
}
printf "github.com:            %s\n" "$(run gh 'curl -s -o /dev/null -w %{http_code} https://github.com')"
printf "host.docker.internal:  %s\n" "$(run ollama 'curl -s http://host.docker.internal:11434/api/version')"
