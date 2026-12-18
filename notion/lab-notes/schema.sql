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
