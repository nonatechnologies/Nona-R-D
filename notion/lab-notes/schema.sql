-- Lab Note Entries database (Notion, Lab note teamspace)
-- Notion MCP DDL, as sent to notion-create-database and notion-update-data-source.
-- Database:    https://app.notion.com/p/43a1045f381781f1bab2cee9192f7168
-- Data source: collection://43a1045f-3817-81f2-9991-000b69011cad

-- Step 1: notion-create-database
--   parent:    Lab Notes page 43a1045f-3817-8108-9d90-cb3b66f4212f
--   is_inline: true
--   title:     Lab Note Entries
CREATE TABLE (
  "Title" TITLE,
  "Date" DATE COMMENT 'When the test was run',
  "Projects" MULTI_SELECT(
    'SEATTLE':blue, 'XIAMEN':red, 'CHARLES':green, 'LANRAN':orange,
    'BRINOVA':purple, 'HUDSON':yellow, 'ERIE':brown, 'VENICE':pink,
    'TRACY':gray, 'ELECTRODIALYSIS':blue, 'ELECTROCHEMISTRY RESEARCH':purple,
    'COOLING TOWER':green, 'CIP':orange, 'LAB MAINTENANCE':gray, 'MISC':default
  ),
  "Tags" MULTI_SELECT(
    'Brine recirculation':blue, 'Long term operation':green, 'Scaling':red,
    'RO':purple, 'CEM':orange, 'Spacer':yellow, 'I-V':pink,
    'Voltage sweep':brown, 'Tap water':gray, 'Assembly':default
  ) COMMENT 'Free tags, add new ones as you go',
  "Experiment codes" RICH_TEXT COMMENT 'Run or sample codes, comma separated, e.g. 20261004C, 20261004D',
  "Result" SELECT('pass':green, 'fail':red, 'mixed':yellow, 'inconclusive':gray),
  "Author" PEOPLE,
  "Reminder" DATE COMMENT 'Optional follow up date',
  "Attachments" FILES,
  "Entry ID" UNIQUE_ID PREFIX 'LABNOTE',
  "Created" CREATED_TIME
);

-- Step 2: notion-update-data-source (added after the entry type, due date and priority request)
ADD COLUMN "Entry type" SELECT('Observation':blue, 'Pretest':yellow, 'Post-mortem':brown, 'In-operando':green, 'Test result':purple) COMMENT 'What kind of lab note this is';
ADD COLUMN "Due date" DATE;
ADD COLUMN "Priority" SELECT('High':red, 'Medium':yellow, 'Low':gray);
ADD COLUMN "Status" STATUS('Open':gray:to_do, 'In progress':blue:in_progress, 'Done':green:complete);
ADD COLUMN "Links" RICH_TEXT COMMENT 'Links to data, drives, CAD or other pages; paste as many as needed';

-- Step 3 (2026-12-18): one live entry per experiment, checked entry names
-- Note: renaming "Result" to "Outcome" and adding a new "Result" in one call replaced
-- the select instead of renaming it, so "Outcome" was added again afterwards.
RENAME COLUMN "Title" TO "Entry Name";
ALTER COLUMN "Entry type" SET MULTI_SELECT('Lab note':gray, 'Pretest':yellow, 'In-operando':green, 'Observation':blue, 'Post-mortem':brown, 'Test result':purple) COMMENT 'Tick every kind of note this entry holds; add more as the experiment goes on';
ALTER COLUMN "Status" SET STATUS('Planned':gray:to_do, 'On-going':blue:in_progress, 'Paused':yellow:in_progress, 'Completed':green:complete, 'Cancelled':red:complete);
RENAME COLUMN "Tags" TO "Keywords";
ALTER COLUMN "Keywords" SET MULTI_SELECT COMMENT 'Add keywords so the entry is easy to find later; use one of them as the last part of Entry Name';
ALTER COLUMN "Date" SET DATE COMMENT 'Start date of the experiment; add the end date when it finishes';
ADD COLUMN "Result" RICH_TEXT COMMENT 'Brief summary of what was done and found; update as the experiment runs';
ADD COLUMN "Outcome" SELECT('pass':green, 'fail':red, 'mixed':yellow, 'inconclusive':gray);
ADD COLUMN "Last updated" LAST_EDITED_TIME;
-- Author: the manual PEOPLE field was replaced by an automatic one
DROP COLUMN "Author";
ADD COLUMN "Author" CREATED_BY;

-- Entry Name must read Project_Date_Code_Keyword (Date as YYYYMMDD, spaces as hyphens).
ADD COLUMN "Suggested name" FORMULA('lets(proj, if(empty(prop("Projects")), "PROJECT", format(prop("Projects").first()).replaceAll(" ", "-")), d, if(empty(prop("Date")), "YYYYMMDD", formatDate(dateStart(prop("Date")), "YYYYMMDD")), code, if(empty(prop("Experiment codes")), "CODE", prop("Experiment codes").replaceAll(" ", "").split(",").first()), kw, if(empty(prop("Keywords")), "Keyword", format(prop("Keywords").first()).replaceAll(" ", "-")), proj + "_" + d + "_" + code + "_" + kw)')
  COMMENT 'Built from Projects, Date, Experiment codes and Keywords; copy it into Entry Name';

ADD COLUMN "Name check" FORMULA('lets(parts, prop("Entry Name").split("_"), projs, prop("Projects").map(lower(format(current)).replaceAll(" ", "-")), d, if(empty(prop("Date")), "", formatDate(dateStart(prop("Date")), "YYYYMMDD")), codes, lower(prop("Experiment codes")).replaceAll(" ", "").split(","), kws, prop("Keywords").map(lower(format(current)).replaceAll(" ", "-")), msg, ifs(empty(prop("Entry Name")), "Type the Entry Name: Project_Date_Code_Keyword", length(parts) != 4, "Name needs 4 parts joined by _: Project_Date_Code_Keyword", empty(prop("Projects")), "Pick the project in Projects", not(includes(projs, lower(at(parts, 0)))), "Project in name does not match Projects", empty(prop("Date")), "Set the Date", at(parts, 1) != d, "Date in name does not match Date (use YYYYMMDD)", empty(prop("Experiment codes")), "Add the code in Experiment codes", not(includes(codes, lower(at(parts, 2)))), "Code in name is not in Experiment codes", empty(prop("Keywords")), "Add at least one keyword in Keywords", not(includes(kws, lower(at(parts, 3)))), "Keyword in name is not in Keywords", "OK"), if(msg == "OK", style(msg, "b", "green"), style(msg, "b", "red")))')
  COMMENT 'Checks that Entry Name matches the selected project, date, code and keyword';

-- Step 4 (2026-12-18): looser name check. Several comma separated keywords allowed at the end;
-- capitals, spaces, hyphens and a trailing s are ignored. Checked against the live Brinova entry:
-- Name check = OK, Suggested name = BRINOVA_20261218_20261218C_LongTermOperation,BrineRecirculation,TwoModules
ALTER COLUMN "Name check" SET FORMULA('lets(n, prop("Entry Name"), parts, n.split("_"), projs, prop("Projects").map(lower(format(current)).replaceAll("[ -]", "")), d, if(empty(prop("Date")), "", formatDate(dateStart(prop("Date")), "YYYYMMDD")), codes, prop("Experiment codes").split(",").map(lower(current).replaceAll("[ -]", "")), kws, prop("Keywords").map(lower(format(current)).replaceAll("[ -]", "").replace("s$", "")), nameKws, if(length(parts) == 4, at(parts, 3).split(",").filter(current.replaceAll(" ", "") != ""), []), missing, nameKws.filter(not(includes(kws, lower(current).replaceAll("[ -]", "").replace("s$", "")))), msg, ifs(empty(n), "Type the Entry Name: Project_Date_Code_Keywords", length(parts) != 4, "Name needs 4 parts joined by _: Project_Date_Code_Keywords", empty(prop("Projects")), "Pick the project in Projects", not(includes(projs, lower(at(parts, 0)).replaceAll("[ -]", ""))), "Project in name does not match Projects", empty(prop("Date")), "Set the Date", at(parts, 1) != d, "Date in name does not match Date (use YYYYMMDD)", empty(prop("Experiment codes")), "Add the code in Experiment codes", not(includes(codes, lower(at(parts, 2)).replaceAll("[ -]", ""))), "Code in name is not in Experiment codes", empty(nameKws), "Add at least one keyword at the end of the name", not(empty(missing)), "Not ticked in Keywords: " + missing.map(current.replaceAll("^ +", "")).join(", "), "OK"), if(msg == "OK", style(msg, "b", "green"), style(msg, "b", "red")))')
  COMMENT 'Checks Entry Name against Projects, Date, Experiment codes and Keywords; ignores capitals, spaces, hyphens and a trailing s; several keywords can be listed with commas';
ALTER COLUMN "Suggested name" SET FORMULA('lets(proj, if(empty(prop("Projects")), "PROJECT", format(prop("Projects").first()).replaceAll(" ", "")), d, if(empty(prop("Date")), "YYYYMMDD", formatDate(dateStart(prop("Date")), "YYYYMMDD")), code, if(empty(prop("Experiment codes")), "CODE", prop("Experiment codes").split(",").first().replaceAll(" ", "")), kw, if(empty(prop("Keywords")), "Keyword", prop("Keywords").map(format(current).split(" ").map(upper(current.substring(0, 1)) + current.substring(1)).join("")).join(",")), proj + "_" + d + "_" + code + "_" + kw)')
  COMMENT 'Built from Projects, Date, Experiment codes and all Keywords; copy it into Entry Name';
