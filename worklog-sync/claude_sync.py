#!/usr/bin/env python3
"""Local half of the lab note sync when a scheduled Claude task does the Notion half.

This script reads Work Log (never writes to it), decides which notes go to which Notion
entry, and prepares the exact text. Claude then makes the Notion changes through the
Notion connector and reports each one back here. See TASK.md for the steps.

  start                      is there anything to do?
  plan ENTRIES.json          match notes to the Notion entries Claude listed
  upload JOB FILE REPLY.json send one attachment to the upload address Notion gave
  check JOB CURRENT.md       does the copy in Notion still say what was sent?
  record JOB sent|edited|failed [reason]
  finish                     write the status file and print a summary
"""
import argparse
import html
import json
import mimetypes
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

import worklog_notion_sync as w

BASE = Path.home() / "Documents/GitHub/.worklog-sync"
UPLOAD_HOSTS = ("notion.com", "notion.so")


# ---------------------------------------------------------------- blocks -> Notion Markdown

def escape(text):
    text = re.sub(r"([\\*_~`\[\]<>$|{}^])", r"\\\1", text)
    return re.sub(r"&(?=#?\w+;)", r"\\&", text)          # "&lt;" typed in a note stays as typed


def inline(items):
    out = []
    for t in items:
        text, a = t["text"]["content"], t.get("annotations", {})
        link = (t["text"].get("link") or {}).get("url")
        if a.get("code"):
            fence = "`" * (max([len(x) for x in re.findall(r"`+", text)] or [0]) + 1)
            s = f"{fence}{text}{fence}"
        else:
            s = text if link == text else escape(text).replace("\n", "\\\n")
        for key, tag in (("bold", "b"), ("italic", "i"), ("strikethrough", "s"), ("underline", "u")):
            if a.get(key):
                s = f"<{tag}>{s}</{tag}>"
        color = a.get("color", "default").replace("_background", "_bg")
        if color != "default":
            s = f'<span color="{color}">{s}</span>'
        out.append(f"[{s}]({link})" if link and link != text else s)
    return "".join(out)


def line_start(s):
    """Keep a paragraph line from turning into a list, heading or rule."""
    s = re.sub(r"(?m)^(\s*)([-+#>=])", r"\1\\\2", s)
    return re.sub(r"(?m)^(\s*\d+)([.)])(?=\s)", r"\1\\\2", s)


def markdown(blocks, depth=0):
    out, prev_list = [], False
    pad = "    " * depth
    for b in blocks:
        kind = b["type"]
        body = b[kind]
        is_list = kind in ("bulleted_list_item", "numbered_list_item", "to_do")
        if out and not (is_list and prev_list):
            out.append("")
        prev_list = is_list
        if is_list:
            mark = {"bulleted_list_item": "- ", "numbered_list_item": "1. "}.get(kind) or ("- [x] " if body["checked"] else "- [ ] ")
            out.append(pad + mark + line_start(inline(body["rich_text"])).replace("\n", "\n" + pad + "    "))
            if b.get("_children"):
                out.append(markdown(b["_children"], depth + 1))
        elif kind == "heading_3":
            out.append("### " + inline(body["rich_text"]))
        elif kind == "code":
            text = "".join(t["text"]["content"] for t in body["rich_text"])
            fence = "`" * max(3, max([len(x) for x in re.findall(r"`+", text)] or [0]) + 1)
            out.append(f"{fence}plain text\n{text}\n{fence}")
        elif kind == "table":
            rows = [r["table_row"]["cells"] for r in body["children"] + b.get("_rows", [])]
            lines = ["| " + " | ".join(inline(c) for c in r) + " |" for r in rows]
            lines.insert(1, "|" + " --- |" * body["table_width"])
            out.append("\n".join(lines))
        else:
            out.append(line_start(inline(body["rich_text"])))
    return "\n".join(out)


def note_markdown(note):
    """(Markdown for the collapsible copy, attachments to upload). Files appear as UPLOAD-n."""
    parts = [f'<p color="gray">From Work Log ({w.TYPES[note.type]}). Edit it there and this copy updates by itself.</p>']
    if note.result:
        parts.append("<b>Result:</b> " + escape(note.result))
    if note.main.strip():
        parts.append(markdown(w.to_blocks(note.main)))
    files, warnings = [], []
    if note.links or note.files:
        parts.append("<b>Attachments</b>")
    links = [f"- [{escape(label or url)}]({url})" for label, url in note.links]
    if links:
        parts.append("\n".join(links))
    for label, f in note.files:
        ext = f.suffix.lower().lstrip(".") if f else ""
        why = ("file not found in Work Log" if not f or not f.is_file()
               else "Notion doesn't take this file type" if ext not in w.IMAGE_EXT | w.OTHER_EXT
               else "larger than 20 MB" if f.stat().st_size > w.DIRECT_UPLOAD_LIMIT else None)
        if why:
            warnings.append(f'"{label}" was not uploaded ({why})')
            parts.append(f"- {escape(label)} (kept in Work Log: {why})")
            continue
        n = len(files) + 1
        tag = "image" if ext in w.IMAGE_EXT else "pdf" if ext == "pdf" else "file"
        files.append({"n": n, "path": str(f), "name": f.name})
        parts.append(f'<{tag} source="UPLOAD-{n}">{escape(label)}</{tag}>')
    return f"<toggle>\n{escape(note.heading)}\n\n" + "\n\n".join(parts) + "\n</toggle>", files, warnings


def gist(md):
    """The words, numbers and ticks of a piece of Notion Markdown, ignoring how it is written."""
    t = md.replace("\\\n", "\n")
    t = re.sub(r"<(image|pdf|file|audio|video|embed)\b[^>]*/?>", r" \1block ", t)
    t = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r" imageblock \1 ", t)
    t = re.sub(r'<todo checked="true"[^>]*>|(?m:^\s*[-*]\s+\[[xX]\])', " tickedbox ", t)
    t = re.sub(r'<todo checked="false"[^>]*>|(?m:^\s*[-*]\s+\[ \])', " openbox ", t)
    t = re.sub(r"(?m)^\s*\d+\.\s", " ", t)
    t = re.sub(r"(?m)^\s*(`{3,}).*$", " ", t)
    t = re.sub(r"(?<!\\)</?[a-z][^>]*>", " ", t)
    t = re.sub(r"\\(.)", r"\1", t)
    t = html.unescape(t)
    return re.findall(r"-?\w[\w.,]*\w|-?\w|[%°±≤≥<>=/]", t)


# ---------------------------------------------------------------- keeping track

class Store:
    def __init__(self, base):
        self.base, self.run = base, base / "run"
        base.mkdir(parents=True, exist_ok=True)
        self.state = self.load(base / "state.json", {"notes": {}, "recent": [], "clear": {}})
        self.jobs = self.load(self.run / "jobs.json", {})

    @staticmethod
    def load(path, default):
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default

    def save(self):
        w.write_atomic(self.base / "state.json", json.dumps(self.state, indent=1, ensure_ascii=False))
        if self.jobs:
            w.write_atomic(self.run / "jobs.json", json.dumps(self.jobs, indent=1, ensure_ascii=False))

    def job(self, n):
        for j in self.jobs.get("jobs", []):
            if j["job"] == n:
                return j
        raise SystemExit(f"There is no job {n} in this run.")


def signature(note):
    return "|".join([note.fingerprint(), ",".join(note.codes), ",".join(note.projects)])


def start(store, notes):
    if store.run.exists():
        shutil.rmtree(store.run)
    store.jobs = {}
    open_notes = [n for n in notes if store.state["clear"].get(n.key) != signature(n)]
    if not open_notes:
        return "NOTHING TO DO"
    return f"CHECK NOTION: {len(open_notes)} note(s) with an experiment code are new, changed or not matched yet."


def read_entries(raw):
    out = []
    for e in raw:
        pid = re.sub(r"[^0-9a-f]", "", str(e["id"]).split("/")[-1].split("?")[0].lower())
        if len(pid) != 32:
            raise SystemExit(f"Not a Notion page id: {e['id']}")
        codes = e["codes"] if isinstance(e["codes"], str) else ",".join(e["codes"])
        out.append({"id": pid, "title": str(e["title"]).replace("\\_", "_"), "projects": [w.norm_project(p) for p in e["projects"]],
                    "codes": {w.norm_code(c) for c in re.split(r"[,;\n]", codes) if c.strip()}})
    return out


def plan(store, notes, entries):
    jobs, waiting, signatures = [], [], {}
    store.run.mkdir(parents=True, exist_ok=True)
    for note in notes:
        copies = store.state["notes"].get(note.key, {})
        found, problems = w.match(note, entries)
        waiting += [f"{note.heading}: {p}" for p in problems]
        ids = {e["id"] for e in found}
        stale = [r for pid, r in copies.items() if pid not in ids and any(e["id"] == pid for e in entries)]
        waiting += [f"{note.heading}: an earlier copy is still in {r['entry']}, which no longer matches. Delete it in Notion if it's not needed" for r in stale]
        signatures[note.key] = {"sig": signature(note), "ok": not problems and not stale}
        for e in found:
            rec = copies.get(e["id"])
            mark = note.fingerprint()
            if rec and rec["hash"] == mark:
                continue
            md, files, warnings = note_markdown(note)
            n = len(jobs) + 1
            job = {"job": n, "action": "update" if rec else "add", "page_id": e["id"], "entry": e["title"],
                   "block_title": note.heading, "text_file": str(store.run / f"job-{n}.md"), "uploads": files,
                   "note": note.key, "hash": mark, "warnings": warnings, "status": "open"}
            if rec:
                job["old_block_title"] = rec["title"]
            (store.run / f"job-{n}.md").write_text(md, encoding="utf-8")
            jobs.append(job)
    store.jobs = {"jobs": jobs, "waiting": waiting, "signatures": signatures}
    store.save()
    return [{k: v for k, v in j.items() if k not in ("note", "hash", "status")} for j in jobs]


def check(store, n, current):
    """For an update: compare with what was sent before. For an add: with what is about to be sent."""
    job = store.job(n)
    rec = store.state["notes"].get(job["note"], {}).get(job["page_id"])
    want = rec["sent"] if rec else Path(job["text_file"]).read_text(encoding="utf-8")
    return "SAME" if gist(current) == gist(want) else "EDITED"


def record(store, n, status, reason=""):
    job = store.job(n)
    job["status"], job["reason"] = status, reason
    if status == "sent":
        sent = Path(job["text_file"]).read_text(encoding="utf-8")
        if re.search(r'source="UPLOAD-\d+"', sent):
            raise SystemExit("Not recorded: this job still has attachments that were not uploaded.")
        store.state["notes"].setdefault(job["note"], {})[job["page_id"]] = {
            "hash": job["hash"], "title": job["block_title"], "entry": job["entry"], "sent": sent,
            "synced": datetime.now().isoformat(timespec="seconds")}
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        store.state["recent"] = ([f"{stamp} {'updated' if job['action'] == 'update' else 'added'}: {job['block_title']} -> {job['entry']}"]
                                 + store.state["recent"])[:30]
    store.save()


def finish(store):
    jobs, waiting = store.jobs.get("jobs", []), list(store.jobs.get("waiting", []))
    sent = [j for j in jobs if j["status"] == "sent"]
    for j in jobs:
        if j["status"] == "edited":
            waiting.append(f"{j['block_title']}: the copy in {j['entry']} was edited in Notion, so it was left alone. "
                           "To take the Work Log version, delete that copy in Notion")
        elif j["status"] != "sent":
            waiting.append(f"{j['block_title']}: not sent to {j['entry']} ({j.get('reason') or 'the run stopped early'}). It will be tried again")
        waiting += [f"{j['block_title']}: {x}" for x in j["warnings"]] if j["status"] == "sent" else []
    not_done = {j["note"] for j in jobs if j["status"] != "sent"}
    for key, s in store.jobs.get("signatures", {}).items():
        if s["ok"] and key not in not_done:
            store.state["clear"][key] = s["sig"]
    if store.jobs:
        store.state["waiting"] = waiting
    store.save()
    lines = ["Work Log to Notion lab note sync", "Last check: " + datetime.now().strftime("%Y-%m-%d %H:%M"), "", "Needs your attention:"]
    lines += ["- " + x for x in store.state.get("waiting", [])] or ["- nothing"]
    lines += ["", "Recently sent:"] + (["- " + x for x in store.state["recent"]] or ["- nothing yet"])
    w.write_atomic(store.base / "status.txt", "\n".join(lines) + "\n")
    if store.run.exists():
        shutil.rmtree(store.run)
    return f"Sent {len(sent)} of {len(jobs)}.\n" + "\n".join(lines[3:])


# ---------------------------------------------------------------- attachments

def upload(store, n, k, reply):
    """POST the file to the address Notion's create-file-upload tool returned."""
    job = store.job(n)
    item = next((f for f in job["uploads"] if f["n"] == k), None)
    if not item:
        raise SystemExit(f"Job {n} has no attachment {k}.")
    url = reply["upload_url"]
    host = urllib.parse.urlparse(url)
    if host.scheme != "https" or not any(host.hostname == h or (host.hostname or "").endswith("." + h) for h in UPLOAD_HOSTS):
        raise SystemExit(f"Refused: {host.hostname} is not a Notion address.")
    path = Path(item["path"])
    edge = uuid.uuid4().hex
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    name = path.name.replace('"', "_")
    data = (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: {mime}\r\n\r\n').encode() \
        + path.read_bytes() + f"\r\n--{edge}--\r\n".encode()
    req = urllib.request.Request(url, data=data, method="POST", headers={**(reply.get("upload_headers") or {}),
                                                                       "Content-Type": f"multipart/form-data; boundary={edge}"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            answer = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Upload failed ({e.code}): {e.read()[:300].decode(errors='replace')}")
    f = Path(job["text_file"])
    text = f.read_text(encoding="utf-8")
    f.write_text(text.replace(f'source="UPLOAD-{k}"', f'source="{answer["markdown_source"]}"'), encoding="utf-8")
    return f"Uploaded {path.name}. The text in {f} now points to it."


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["start", "plan", "upload", "check", "record", "finish"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--base", default=str(BASE))
    ap.add_argument("--worklog", default=w.DEFAULTS["worklog_dir"], help="another Work Log data folder (for tests)")
    o = ap.parse_args()
    store = Store(Path(o.base))
    a = o.args
    if o.command in ("start", "plan"):
        notes = w.read_notes(Path(o.worklog))
    if o.command == "start":
        print(start(store, notes))
    elif o.command == "plan":
        raw = json.loads(Path(a[0]).read_text(encoding="utf-8"))
        print(json.dumps(plan(store, notes, read_entries(raw)), indent=1, ensure_ascii=False))
    elif o.command == "upload":
        print(upload(store, int(a[0]), int(a[1]), json.loads(Path(a[2]).read_text(encoding="utf-8"))))
        Path(a[2]).unlink()          # holds a short-lived upload address
    elif o.command == "check":
        print(check(store, int(a[0]), Path(a[1]).read_text(encoding="utf-8")))
    elif o.command == "record":
        if a[1] not in ("sent", "edited", "failed"):
            raise SystemExit("Status must be sent, edited or failed.")
        record(store, int(a[0]), a[1], " ".join(a[2:]))
        print("Recorded.")
    else:
        print(finish(store))
    return 0


if __name__ == "__main__":
    sys.exit(main())
