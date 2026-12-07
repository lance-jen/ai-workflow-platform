#!/usr/bin/env bash
# Replace the REPO_URL placeholder in every Argo CD Application and AppProject,
# once the GitHub repo exists.
# Usage: ./scripts/set-repo-url.sh https://github.com/<you>/ai-workflow-platform.git
set -euo pipefail
url="${1:?usage: $0 <git-repo-url>}"
cd "$(dirname "$0")/.."
grep -rl 'REPO_URL' deploy/root | while read -r f; do
  sed -i '' "s#REPO_URL#${url}#g" "$f"
  echo "updated $f"
done
echo "Commit and push, then run ./scripts/bootstrap.sh"
