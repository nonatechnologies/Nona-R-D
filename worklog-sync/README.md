# Work Log to Notion lab note sync

Copies lab notes from the Work Log app into the matching experiment in the Notion Lab Note Entries database. One way only: Work Log is never changed.

There are two ways to run it. Use one or the other, not both, because each keeps its own record of what was sent.

- **Scheduled Claude task (in use since 2026-12-23):** `claude_sync.py` picks and prepares the notes, and Claude puts them in Notion through the Notion connector, following `TASK.md`. No token needed.
- **Background job with a Notion token (not in use):** `worklog_notion_sync.py` does everything itself every 5 minutes. It needs a connection made by a Notion workspace owner. It has been tested against a stand-in for Notion only.

## How a note gets matched

- Only **Note** and **Test result** entries with an **Experiment code** are looked at. Tasks, meetings, reminders and notes without a code never leave the Mac.
- The code must be exactly the same as one in the Notion entry's Experiment codes, and at least one project must be the same. Capitals don't matter.
- A note with several codes goes to each matching entry.
- If nothing matches, the project differs, or two Notion entries share the code and project, nothing is sent and the note is listed in the status file (`~/Work Log/Lab note sync - status.txt`).

## What it writes in Notion

Each note becomes one collapsible block under **Lab notes**, titled with its date, time and title. When the note changes in Work Log, that block is replaced. Everything else on the page is left as it is. If someone edits the copy in Notion, it is left alone and listed in the status file. Deleting a note in Work Log does not delete its Notion copy.

Attachments up to 20 MB are uploaded. Larger files and types Notion doesn't take are listed by name.

With the Claude task, new notes go at the top of Lab notes and anything typed inside a copied block counts as an edit. With the background job, new notes go at the bottom and blocks added by people inside a copy are kept.

## Setup: Work Log

Add the code field to Notes: `./add_codes_to_notes.py <each copy of worklog.html>`. Run it again after installing a newer Work Log version.

## Setup: scheduled Claude task

A scheduled task in the Claude desktop app follows `TASK.md` at about 9:00, Tuesday to Saturday. It needs the Notion connector, and runs while the app is open and the Mac is awake. If it misses its time, it runs when the app is next open. Its records are in `~/Documents/GitHub/.worklog-sync/`, outside this repo because they hold note text.

## Setup: background job


1. A Notion workspace owner creates an internal connection at https://app.notion.com/developers/connections with the API token method and only read, update and insert content permissions, then gives it access to the Lab Note Entries database only. Save the token in the Keychain (it asks for the token and shows nothing while you paste):

   `security add-generic-password -U -a "$USER" -s "Work Log Notion sync" -w`
2. `./install.sh` starts the background job. `./install.sh --remove` stops it.

To see what would be sent without sending: `./worklog_notion_sync.py --dry-run`

The token is only ever in the Keychain. The record of what was sent is in `~/Library/Application Support/Work Log Sync/state.json`; without it, notes are sent again, reusing copies whose title is unchanged.

## Tests

`python3 -m unittest discover -s worklog-sync/tests` runs both versions against made-up notes, with a stand-in for Notion.
