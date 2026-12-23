# Nona R&D

Tools and setup records for Nona R&D lab work.

## Notion Lab Notes (`notion/lab-notes/`)

A lab note system in the Notion **Lab note** teamspace, first modelled on the Test result entry of the Work Log app. Each experiment is one live entry, created when the experiment starts and updated until it ends, named `Project_Date_Code_Keywords` (Date as YYYYMMDD; one or more keywords separated by commas).

- Hub page: https://app.notion.com/p/43a1045f381781089d90cb3b66f4212f
- Database (Lab Note Entries): https://app.notion.com/p/43a1045f381781f1bab2cee9192f7168

It was built on 2026-12-18 through the Notion MCP connector (Claude Code). The files here record what was sent to Notion, so the setup can be reviewed or rebuilt:

| File | What it is |
| --- | --- |
| `schema.sql` | Database fields and the two name formulas, in the DDL the Notion MCP tools take, step by step |
| `page-layout.json` | Which fields are pinned at the top of each entry |
| `views.json` | The six views (Timeline, Live experiments, By status, By project, Calendar, My notes) |
| `templates/experiment.md` | The Experiment template: Pretest, In-operando, Observations, Post-mortem, Test result, Lab notes, Files |
| `hub-page.md` | Text of the Lab Notes hub page |

### Fields

Entry Name (title), Name check and Suggested name (formulas), Entry type (multi: Lab note, Pretest, In-operando, Observation, Post-mortem, Test result), Projects (multi), Date, Experiment codes, Keywords (multi), Status (Planned, On-going, Paused, Completed, Cancelled), Author (automatic, created by), Result (short summary text), Outcome (pass, fail, mixed, inconclusive), Priority, Due date, Reminder, Attachments, Links, Entry ID (LABNOTE-n), Created, Last updated.

### Name check

`Suggested name` builds `Project_Date_Code_Keywords` from the first selected project, the start date, the first experiment code and all keywords in TitleCase, joined by commas. `Name check` splits the typed Entry Name on `_` and shows OK in green only when the project matches a selected project, the date matches Date, the code is one of the Experiment codes, and every comma separated keyword is ticked in Keywords. Capitals, spaces, hyphens and a trailing s are ignored. Otherwise it says in red which part is wrong, or lists the keywords that are not ticked.

### Rebuilding

With the Notion MCP connector, in order:

1. Create the hub page in the teamspace with `hub-page.md` as content.
2. `notion-create-database` inline under that page with the `CREATE TABLE` in `schema.sql`, then `notion-update-data-source` with the `ADD COLUMN` lines and `page-layout.json`.
3. `notion-create-pages` with `as_template: true` and `templates/experiment.md` as content (Entry Name "Experiment").
4. Rename the default view to Timeline and create the others from `views.json`.

The view and page IDs in these files point at the live Notion objects; a rebuild makes new ones.

### Set in the Notion app, not here

- Experiment as the default template for new entries, and a template default of "Today" for Date.
- Notion AI autofill for Result, if wanted (property settings in the Notion app; the API cannot turn it on).

## Work Log to Notion sync (`worklog-sync/`)

Copies lab notes from the Work Log app into the matching Notion experiment entry, by project and experiment code. See `worklog-sync/README.md`.

## Scripts (`scripts/`)

- `survey-worklog.sh`: read only commands used to study the Work Log app's entry format before building the Notion page.
