#!/usr/bin/env bash
# Run inference on a second Mac (the "inference node") without exposing Ollama on the LAN.
#
#   cluster Pod -> ollama.ai-platform (ExternalName) -> host.docker.internal:11434
#     -> this Mac 127.0.0.1:11434 -> SSH tunnel -> inference node 127.0.0.1:11434 (Ollama)
#
# Ollama has no authentication, so on the inference node it keeps its default bind
# (127.0.0.1). The only way in is SSH with a key. Nothing in the cluster changes.
#
# Usage: scripts/ollama-tunnel.sh install <ssh-host-alias|user@host>   # LaunchAgent, auto-reconnect
#        (key, user and IdentitiesOnly come from ~/.ssh/config)
#        scripts/ollama-tunnel.sh uninstall
#        scripts/ollama-tunnel.sh status
set -euo pipefail

LABEL=dev.aiops.ollama-tunnel
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/$LABEL.log"

case "${1:-}" in
  install)
    target="${2:?ssh host alias or user@host required}"
    if lsof -nP -iTCP:11434 -sTCP:LISTEN | grep -qv ssh; then
      echo "Port 11434 is taken by a local process (local Ollama?). Stop it first:" >&2
      echo "  brew services stop ollama" >&2
      exit 1
    fi
    mkdir -p "$(dirname "$PLIST")"
    cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/ssh</string>
    <string>-N</string>
    <string>-o</string><string>BatchMode=yes</string>
    <string>-o</string><string>ExitOnForwardFailure=yes</string>
    <string>-o</string><string>ServerAliveInterval=15</string>
    <string>-o</string><string>ServerAliveCountMax=3</string>
    <string>-L</string><string>127.0.0.1:11434:127.0.0.1:11434</string>
    <string>$target</string>
  </array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
EOF
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    for _ in $(seq 1 15); do curl -sf localhost:11434/api/version >/dev/null && break; sleep 1; done
    "$0" status
    ;;
  uninstall)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    rm -f "$PLIST"
    echo "tunnel removed"
    ;;
  status)
    launchctl print "gui/$(id -u)/$LABEL" 2>/dev/null | grep -E "state =|pid =" || echo "not loaded"
    curl -sf localhost:11434/api/version && echo || echo "Ollama not reachable on 127.0.0.1:11434"
    ;;
  *) sed -n '2,14p' "$0"; exit 1 ;;
esac
