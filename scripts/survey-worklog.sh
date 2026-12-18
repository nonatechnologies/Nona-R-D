#!/usr/bin/env bash
# Commands used to study the Work Log app before building the Notion Lab Notes page.
# Work Log is a local web app (Safari web app at http://127.0.0.1:8724/) that keeps
# each entry as a markdown file with YAML front matter.
# Read only: nothing here changes Work Log data.
set -euo pipefail

WL="$HOME/Library/Application Support/Work Log/entries"

# Entry counts by type, status and project
echo "== Types";    grep -h "^type:"    -r "$WL" | sort | uniq -c
echo "== Statuses"; grep -h "^status:"  -r "$WL" | sort | uniq -c
echo "== Projects"; grep -h "^project:" -r "$WL" | sort | uniq -c | sort -rn | head -20

# The one "test" entry, which the Lab Notes Test result template follows
echo "== Test result entries"
grep -l "^type: test" "$WL"/*/*.md

# The app is a Safari web app wrapper; its manifest names the local server
plutil -p "/Applications/Work Log.app/Contents/Info.plist" | grep -A2 Manifest

# In the browser, on the New entry form with "Test result" selected, this
# JavaScript read the Result options and the default body template:
#   [...document.querySelectorAll('select')].map(s => [...s.options].map(o => o.text))
#   -> ["(none)", "pass", "fail", "mixed", "inconclusive"]
#   [...document.querySelectorAll('textarea')].map(t => t.value)
#   -> "## What was tested / ## Setup and conditions / ## Results /
#       ## Conclusions / ## My suggestions and next steps"
