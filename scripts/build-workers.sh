#!/usr/bin/env bash
# Build the worker image, run the tests first, and load it into the kind cluster.
# No registry: kind nodes get the image directly. Bump the tag in deploy/apps/rag-worker when
# the code changes, or the node keeps the old image (IfNotPresent).
set -euo pipefail
cd "$(dirname "$0")/../workers"
tag=${1:?image tag, e.g. 0.1.1}
uv run pytest -q
docker build -t "aiops/rag-worker:$tag" .
kind load docker-image "aiops/rag-worker:$tag" --name aiops
