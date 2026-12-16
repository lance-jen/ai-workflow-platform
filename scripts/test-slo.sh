#!/usr/bin/env bash
# Unit-test the SLO alerts with promtool: synthetic series in, expected alerts out.
# The rules live in a PrometheusRule (deploy/platform/slo); promtool wants plain rule groups,
# so spec.groups is extracted into a temporary rules.yaml next to the tests.
set -euo pipefail
cd "$(dirname "$0")/../deploy/platform/slo"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
python3 -c 'import sys, yaml; yaml.safe_dump({"groups": yaml.safe_load(open(sys.argv[1]))["spec"]["groups"]}, open(sys.argv[2], "w"), sort_keys=False)' rag-api-slo.yaml "$work/rules.yaml"
cp tests/*.test.yaml "$work/"
chmod 755 "$work" && chmod 644 "$work"/*   # promtool in Docker runs as nobody
if command -v promtool >/dev/null; then
  (cd "$work" && promtool check rules rules.yaml && promtool test rules ./*.test.yaml)
else
  docker run --rm -v "$work:/w" -w /w --entrypoint promtool prom/prometheus:v3.5.0 check rules rules.yaml
  docker run --rm -v "$work:/w" -w /w --entrypoint sh prom/prometheus:v3.5.0 -c 'promtool test rules ./*.test.yaml'
fi
