#!/usr/bin/env python3
"""Show Work Log's "Experiment codes" field on Notes, not only on Test results.

Usage: add_codes_to_notes.py worklog.html [another worklog.html ...]
Changes three exact places, and refuses to touch a file where any of them is not
found exactly once. Run it again after installing a newer Work Log version.
"""
import sys
from pathlib import Path

EDITS = [
    # the field in the entry form
    ('${t==="test"?f("fCodes","Experiment codes (comma separated)",',
     '${t==="test"||t==="note"?f("fCodes",t==="note"?"Experiment codes (lab notes: sends this note to Notion)":"Experiment codes (comma separated)",'),
    ('"e.g. EXP-0142, RUN-7B")', '"e.g. 20261222A, 20261222B")'),
    # saving it
    ('if(dr.type==="test"){ meta.result=dr.result; meta.codes=dr.codes||""; }',
     'if(dr.type==="test"){ meta.result=dr.result; meta.codes=dr.codes||""; }\n  if(dr.type==="note") meta.codes=dr.codes||"";'),
]


def patched(text):
    if EDITS[0][1] in text:
        return None
    for old, new in EDITS:
        if text.count(old) != 1:
            raise SystemExit(f"Not changed: this Work Log version differs near: {old[:60]}")
        text = text.replace(old, new)
    return text


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    # check every file before changing any of them
    work = [(Path(a), patched(Path(a).read_text(encoding="utf-8"))) for a in sys.argv[1:]]
    for path, text in work:
        if text is None:
            print("Already done:", path)
        else:
            path.write_text(text, encoding="utf-8")
            print("Updated:", path)
