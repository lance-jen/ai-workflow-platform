#!/usr/bin/env bash
# Seal the Slack ChatOps bot's settings into deploy/platform/secrets/apps-triage-slack.yaml.
# Run it yourself: it asks for the tokens without echoing them, and nothing touches disk or
# the process list in plain text (kubectl reads an env file from stdin, straight into kubeseal).
#   SLACK_BOT_TOKEN   xoxb-...  OAuth & Permissions -> Bot User OAuth Token (after Install App)
#   SLACK_APP_TOKEN   xapp-...  Basic Information -> App-Level Tokens, scope connections:write
#   SLACK_CHANNEL     C...      channel details -> bottom of the About tab; /invite @aiops-triage there
#   SLACK_APPROVERS   U...=name your profile -> ... -> Copy member ID; name = approver recorded by the workflow
#   SLACK_TEAM_ID     T...      optional; requests from any other workspace are ignored
set -euo pipefail
cd "$(dirname "$0")/.."
out=deploy/platform/secrets/apps-triage-slack.yaml

read -rsp "SLACK_BOT_TOKEN (xoxb-..., hidden): " bot; echo
read -rsp "SLACK_APP_TOKEN (xapp-..., hidden): " app; echo
read -rp  "SLACK_CHANNEL (C...): " channel
read -rp  "SLACK_APPROVERS (U...=oncall-1[,U...=name]): " approvers
read -rp  "SLACK_TEAM_ID (T..., optional): " team

[[ $bot == xoxb-* ]] || { echo "bot token must start with xoxb-" >&2; exit 1; }
[[ $app == xapp-* ]] || { echo "app token must start with xapp-" >&2; exit 1; }
[[ $channel =~ ^[CG][A-Z0-9]{2,20}$ ]] || { echo "channel must look like C0123ABCD" >&2; exit 1; }
[[ $approvers =~ ^[UW][A-Z0-9]{2,20}=[a-z0-9][a-z0-9_-]*(,[UW][A-Z0-9]{2,20}=[a-z0-9][a-z0-9_-]*)*$ ]] \
  || { echo "approvers must look like U0123ABCD=oncall-1,U0456EFGH=oncall-2" >&2; exit 1; }

printf 'SLACK_BOT_TOKEN=%s\nSLACK_APP_TOKEN=%s\nSLACK_CHANNEL=%s\nSLACK_APPROVERS=%s\nSLACK_TEAM_ID=%s\n' \
    "$bot" "$app" "$channel" "$approvers" "$team" \
  | kubectl create secret generic triage-slack --namespace apps --from-env-file=/dev/stdin \
      --dry-run=client -o yaml \
  | kubeseal --context kind-aiops --controller-namespace kube-system \
      --controller-name sealed-secrets-controller --format yaml > "$out"
unset bot app
echo "sealed $out — tell Claude it is done (it enables the bot and commits the SealedSecret)"
