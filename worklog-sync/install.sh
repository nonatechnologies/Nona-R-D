#!/bin/bash
# Installs the Work Log to Notion lab note sync as a background job that runs every
# 5 minutes while you're logged in. Run it again after changing the script.
#   ./install.sh            install or update, and start the schedule
#   ./install.sh --files    copy the files only, without starting the schedule
#   ./install.sh --remove   stop the schedule (keeps the record of what was sent)
set -euo pipefail
LABEL="local.worklog.notionsync"
APP="$HOME/Library/Application Support/Work Log Sync"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$HOME/Library/Logs/Work Log Notion sync.log"
HERE="$(cd "$(dirname "$0")" && pwd)"

if [ "${1:-}" = "--remove" ]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  echo "The schedule is off. Nothing in Work Log or Notion was changed."
  exit 0
fi

mkdir -p "$APP"
chmod 700 "$APP"
cp "$HERE/worklog_notion_sync.py" "$APP/"
[ -f "$APP/config.json" ] || cp "$HERE/config.json" "$APP/"
if [ "${1:-}" = "--files" ]; then echo "Files copied. The schedule was not started."; exit 0; fi

if ! security find-generic-password -s "Work Log Notion sync" >/dev/null 2>&1; then
  echo "No Notion token in the Keychain yet. See README.md, \"Setup: background job\"."
  exit 1
fi

mkdir -p "$(dirname "$PLIST")"
cat > "$PLIST" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array>
    <string>/usr/bin/python3</string>
    <string>$APP/worklog_notion_sync.py</string>
  </array>
  <key>StartInterval</key><integer>300</integer>
  <key>RunAtLoad</key><true/>
  <key>ProcessType</key><string>Background</string>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict></plist>
P
plutil -lint "$PLIST" >/dev/null
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "The sync is on and checks every 5 minutes. Status: ~/Work Log/Lab note sync - status.txt"
