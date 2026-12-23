# Work Log to Notion lab note sync

Copies lab notes from the Work Log app into the matching experiment in the Notion Lab Note Entries database. One way only: Work Log is never changed.

## How a note gets matched

- Only **Note** and **Test result** entries with an **Experiment code** are looked at. Tasks, meetings, reminders and notes without a code never leave the Mac.
- The code must be exactly the same as one in the Notion entry's Experiment codes, and at least one project must be the same. Capitals don't matter.
- A note with several codes goes to each matching entry.
- If nothing matches, the project differs, or two Notion entries share the code and project, nothing is sent and the note is listed in `~/Work Log/Lab note sync - status.txt`.

## What it writes in Notion

Each note becomes one collapsible block under **Lab notes**, titled with its date, time and title. When the note changes in Work Log, the contents of that block are replaced. Blocks made by people are never changed or removed. If someone edits the copy in Notion, it is left alone and listed in the status file. Deleting a note in Work Log does not delete its Notion copy.

Attachments are uploaded up to 20 MB, or the workspace's own limit if that is lower. Larger files and types Notion doesn't take are listed by name.

## Setup

1. Add the code field to Notes in Work Log: `./add_codes_to_notes.py <each copy of worklog.html>`. Run it again after installing a newer Work Log version.
2. A Notion workspace owner creates an internal connection at https://app.notion.com/developers/connections with the API token method and only read, update and insert content permissions, then gives it access to the Lab Note Entries database only. Save the token in the Keychain (it asks for the token and shows nothing while you paste):

   `security add-generic-password -U -a "$USER" -s "Work Log Notion sync" -w`
3. `./install.sh` starts the background job. `./install.sh --remove` stops it.

To see what would be sent without sending: `./worklog_notion_sync.py --dry-run`

The token is only ever in the Keychain. The record of what was sent is in `~/Library/Application Support/Work Log Sync/state.json`; without it, notes are sent again, reusing copies whose title is unchanged.

## Tests

`python3 -m unittest discover -s worklog-sync/tests` runs against a stand-in for Notion, with made-up notes.
