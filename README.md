# Nona R&D

Tools and setup records for Nona R&D lab work.

## Notion Lab Notes (`notion/lab-notes/`)

A lab note system in the Notion **Lab note** teamspace, modelled on the Test result entry of the Work Log app.

- Hub page: https://app.notion.com/p/43a1045f381781089d90cb3b66f4212f
- Database (Lab Note Entries): https://app.notion.com/p/43a1045f381781f1bab2cee9192f7168

It was built on 2026-12-18 through the Notion MCP connector (Claude Code). The files here record what was sent to Notion, so the setup can be reviewed or rebuilt:

| File | What it is |
| --- | --- |
| `schema.sql` | Database fields, in the DDL the Notion MCP tools take (create, then the later additions) |
| `page-layout.json` | Which fields are pinned at the top of each entry |
| `views.json` | The six views (Timeline, Open items, By project, By result, Calendar, My notes) |
| `templates/*.md` | Body of each entry template: Test result, Observation, Pretest, Post-mortem, In-operando |
| `hub-page.md` | Text of the Lab Notes hub page |

### Fields

Title, Entry type, Date, Projects (multi), Tags (multi), Status, Priority, Due date, Result (pass, fail, mixed, inconclusive), Experiment codes, Author, Reminder, Attachments, Links, Entry ID (LABNOTE-n), Created.

### Rebuilding

With the Notion MCP connector, in order:

1. Create the hub page in the teamspace with `hub-page.md` as content.
2. `notion-create-database` inline under that page with the `CREATE TABLE` in `schema.sql`, then `notion-update-data-source` with the `ADD COLUMN` lines and `page-layout.json`.
3. `notion-create-pages` with `as_template: true` for each file in `templates/` (set Title and Entry type to the template name).
4. Rename the default view to Timeline and create the others from `views.json`.

The view and page IDs in these files point at the live Notion objects; a rebuild makes new ones.

### Set in the Notion app, not here

Template defaults for Date ("Today") and Author ("Me") can only be set in the Notion app.

## Scripts (`scripts/`)

- `survey-worklog.sh`: read only commands used to study the Work Log app's entry format before building the Notion page.
