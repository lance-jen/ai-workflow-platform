#!/usr/bin/env bash
# Verify the local toolchain and the Ollama host service.
set -u

fail=0
need() {
  if command -v "$1" >/dev/null 2>&1; then
    printf "ok      %s\n" "$1"
  else
    printf "MISSING %s\n" "$1"; fail=1
  fi
}

for t in docker kind kubectl helm argocd kubeseal temporal ollama uv jq yq; do need "$t"; done

mem=$(docker info --format '{{.MemTotal}}' 2>/dev/null || echo 0)
mem_gb=$(( mem / 1024 / 1024 / 1024 ))
if [ "$mem_gb" -ge 10 ]; then
  printf "ok      docker memory %s GB\n" "$mem_gb"
else
  printf "LOW     docker memory %s GB (want >= 10)\n" "$mem_gb"; fail=1
fi

# Ollama may run locally or on an inference node behind scripts/ollama-tunnel.sh: see docs/capacity.md.
free_pct=$(memory_pressure 2>/dev/null | awk -F': ' '/free percentage/ {gsub("%","",$2); print $2}')
if [ -n "$free_pct" ] && [ "$free_pct" -ge 20 ]; then
  printf "ok      macOS memory %s%% free\n" "$free_pct"
else
  printf "LOW     macOS memory %s%% free (want >= 20; see docs/capacity.md)\n" "${free_pct:-?}"; fail=1
fi

if curl -sf http://localhost:11434/api/version >/dev/null; then
  printf "ok      ollama server on host\n"
else
  printf "DOWN    ollama on 127.0.0.1:11434 (scripts/ollama-tunnel.sh status, or brew services start ollama)\n"; fail=1
fi

for m in qwen3:8b bge-m3; do
  if ollama list 2>/dev/null | awk '{print $1}' | grep -qx "${m}\(:latest\)\{0,1\}"; then
    printf "ok      model %s\n" "$m"
  else
    printf "MISSING model %s (ollama pull %s)\n" "$m" "$m"; fail=1
  fi
done

# Containers (and therefore kind nodes) must reach the host's Ollama.
if docker run --rm curlimages/curl:8.11.1 -sf http://host.docker.internal:11434/api/version >/dev/null 2>&1; then
  printf "ok      ollama reachable from containers\n"
else
  printf "FAIL    ollama not reachable via host.docker.internal\n"; fail=1
fi

exit "$fail"
