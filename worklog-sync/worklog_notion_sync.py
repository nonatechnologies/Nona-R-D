#!/usr/bin/env python3
"""One-way sync: Work Log lab notes -> the matching experiment entry in Notion.

Reads Work Log's Note and Test result files that have an experiment code, finds the
Notion Lab Note Entry with the same code and at least one shared project, and keeps a
collapsible copy of the note under that entry's "Lab notes" heading.

It never writes to Work Log, and in Notion it only changes blocks it made itself.
Uses only modules that ship with macOS Python (3.9 or later). The Notion token is read
from the Mac's Keychain and is never written to a file or a log.
"""
import argparse
import colorsys
import fcntl
import hashlib
import json
import mimetypes
import os
import re
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

API = "https://api.notion.com/v1"
API_VERSION = "2026-03-11"
APP_DIR = Path.home() / "Library/Application Support/Work Log Sync"
DEFAULTS = {
    "worklog_dir": str(Path.home() / "Library/Application Support/Work Log"),
    "status_file": str(Path.home() / "Work Log/Lab note sync - status.txt"),
    "keychain_service": "Work Log Notion sync",
    "section": "Lab notes",
    "data_source_id": "",
}
TYPES = {"task": "Task", "note": "Note", "meeting": "Meeting", "test": "Test result"}
SYNCED_TYPES = ("note", "test")
SETTLE_SECONDS = 20          # leave a note alone while it is being saved
DIRECT_UPLOAD_LIMIT = 20 * 1024 * 1024
IMAGE_EXT = {"gif", "heic", "jpeg", "jpg", "png", "svg", "tif", "tiff", "webp", "bmp"}
OTHER_EXT = set("""pdf txt csv json py doc docx xls xlsx ppt pptx rtf md html htm xml odt ods odp
ics tsv zip gz tar 7z rar mp3 m4a wav aac mp4 mov m4v avi mkv webm dwg dxf dwf rvt 3dm step stp
iges igs stl obj 3mf""".split())


# ---------------------------------------------------------------- Work Log files

def split_list(value):
    return [s.strip() for s in re.sub(r"^\[|\]$", "", str(value or "")).split(",") if s.strip()]


def squash(value):
    return re.sub(r"\s+", " ", str(value or "").strip())


def norm_project(value):
    return squash(value).upper()


def norm_code(value):
    return squash(value).lower()


def parse_file(text):
    """Same reading rules as Work Log's own parseFile()."""
    text = text.lstrip("\ufeff")
    m = re.match(r"^---\r?\n([\s\S]*?)\r?\n---[ \t]*\r?\n?([\s\S]*)$", text)
    if not m:
        return {}, text
    meta = {}
    for line in re.split(r"\r?\n", m.group(1)):
        key, sep, value = line.partition(":")
        if not sep or not key.strip():
            continue
        value = value.strip()
        if len(value) > 1 and value[0] == value[-1] == '"':
            value = value[1:-1].replace('\\"', '"')
        meta[key.strip().lower()] = value
    return meta, re.sub(r"^\r?\n", "", m.group(2)).replace("\r", "")


def split_attachments(body):
    m = re.search(r"(^|\n)## Attachments[ \t]*\n([\s\S]*)$", body)
    if not m:
        return body, []
    items = []
    for line in m.group(2).split("\n"):
        if not line.strip():
            continue
        x = re.match(r"^\s*[-*]\s+\[([^\]]*)\]\(<?([^)>]+)>?\)\s*$", line)
        if not x:
            return body, []
        items.append((x.group(1), x.group(2).strip()))
    return body[:m.start()].rstrip(), items


class Note:
    def __init__(self, path, root):
        self.file = path
        self.key = path.relative_to(root).as_posix()
        meta, body = parse_file(path.read_text(encoding="utf-8", errors="replace"))
        self.type = meta.get("type") if meta.get("type") in TYPES else "note"
        self.title = squash(meta.get("title")) or path.stem
        self.date = squash(meta.get("date"))
        self.time = squash(meta.get("time"))
        self.projects = [norm_project(p) for p in split_list(meta.get("project"))]
        self.codes = []
        for code in split_list(meta.get("codes")):
            if norm_code(code) not in map(norm_code, self.codes):
                self.codes.append(squash(code))
        self.result = squash(meta.get("result"))
        self.main, atts = split_attachments(body)
        self.links, self.files = [], []
        allowed = (root / "attachments").resolve()
        for label, target in atts:
            if re.match(r"^(https?:|mailto:)", target, re.I):
                self.links.append((label, target))
                continue
            f = (path.parent / target).resolve()
            # only files inside Work Log's own attachments folder may ever be uploaded
            self.files.append((label, f if allowed in f.parents else None))

    @property
    def heading(self):
        return " · ".join(x for x in (" ".join(y for y in (self.date, self.time) if y), self.title) if x)

    def fingerprint(self):
        files = []
        for label, f in self.files:
            st = f.stat() if f and f.is_file() else None
            files.append([label, f.name if f else "", st.st_size if st else -1, int(st.st_mtime) if st else 0])
        data = [self.type, self.heading, self.result, self.main, self.links, files]
        return hashlib.sha256(json.dumps(data, ensure_ascii=False).encode()).hexdigest()


def read_notes(root, only=None, settle=SETTLE_SECONDS):
    notes = []
    for path in sorted((root / "entries").rglob("*.md")):
        if only and only not in path.name:
            continue
        if settle and time.time() - path.stat().st_mtime < settle:
            continue
        note = Note(path, root)
        if note.type in SYNCED_TYPES and note.codes:
            notes.append(note)
    return notes


# ---------------------------------------------------------------- Markdown -> Notion blocks

SUP = dict(zip("0123456789+-=()ni", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ"))
SUB = dict(zip("0123456789+-=()aeoxhklmnpst", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₕₖₗₘₙₚₛₜ"))
INLINE = re.compile(
    r"`(?P<code>[^`]+)`"
    r"|<(?P<tag>u|sup|sub)>(?P<tagged>[\s\S]*?)</(?P=tag)>"
    r'|<span style="color:\s*(?P<color>#[0-9a-fA-F]{3,6})">(?P<colored>[\s\S]*?)</span>'
    r"|==(?P<mark>[^=]+)=="
    r"|~~(?P<strike>[^~]+)~~"
    r"|\*\*(?P<bold>[^*]+)\*\*"
    r"|(?<![*\w])\*(?P<italic>[^*\s][^*]*)\*"
    r"|\[(?P<label>[^\]]+)\]\((?P<href>(?:https?:|mailto:)[^)\s]+)\)"
    r"|(?<![^\s(])(?P<url>https?://[^\s<)]+)")


def notion_color(hexa):
    h = hexa.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return "default"
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    hue, light, sat = colorsys.rgb_to_hls(r, g, b)
    if sat < 0.15:
        return "gray" if light > 0.25 else "default"
    deg = hue * 360
    if deg < 15 or deg >= 345:
        return "red"
    if deg < 45:
        return "brown" if light < 0.3 else "orange"
    if deg < 70:
        return "yellow"
    if deg < 170:
        return "green"
    if deg < 255:
        return "blue"
    return "purple" if deg < 300 else "pink"


def text_item(content, style=None, href=None):
    item = {"type": "text", "text": {"content": content}}
    if href and len(href) <= 2000:
        item["text"]["link"] = {"url": href}
    if style:
        item["annotations"] = dict(style)
    return item


def rich(text, style=None, href=None):
    """Work Log's inline formatting as Notion rich text, never dropping any text."""
    style, out, pos = style or {}, [], 0

    def plain(s, st=style, link=href):
        for i in range(0, len(s), 1900):
            out.append(text_item(s[i:i + 1900], st, link))

    for m in INLINE.finditer(text):
        plain(text[pos:m.start()])
        pos = m.end()
        g = m.groupdict()
        if g["code"] is not None:
            plain(g["code"], {**style, "code": True})
        elif g["tag"] == "u":
            out += rich(g["tagged"], {**style, "underline": True}, href)
        elif g["tag"]:
            table, mark = (SUP, "^") if g["tag"] == "sup" else (SUB, "_")
            s = "°" if mark == "^" and g["tagged"].lower() == "o" else g["tagged"]
            plain(s if s == "°" else "".join(table[c] for c in s) if all(c in table for c in s) else f"{mark}({s})")
        elif g["color"]:
            out += rich(g["colored"], {**style, "color": notion_color(g["color"])}, href)
        elif g["mark"] is not None:
            out += rich(g["mark"], {**style, "color": "yellow_background"}, href)
        elif g["strike"] is not None:
            out += rich(g["strike"], {**style, "strikethrough": True}, href)
        elif g["bold"] is not None:
            out += rich(g["bold"], {**style, "bold": True}, href)
        elif g["italic"] is not None:
            out += rich(g["italic"], {**style, "italic": True}, href)
        elif g["href"]:
            out += rich(g["label"], style, g["href"])
        else:
            plain(g["url"], style, g["url"])
    plain(text[pos:])
    return out


def block(kind, rich_text, **extra):
    return {"object": "block", "type": kind, kind: {"rich_text": rich_text, **extra}}


def blocks_for(kind, rich_text, **extra):
    """One block, or several when there are more than Notion's 100 text pieces."""
    return [block(kind, rich_text[i:i + 100], **extra) for i in range(0, max(len(rich_text), 1), 100)]


TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")


def table_cells(line):
    t = line.strip()
    if t.startswith("|"):
        t = t[1:]
    if t.endswith("|") and not t.endswith("\\|"):
        t = t[:-1]
    return [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", t)]


def indent_of(line):
    return len(re.match(r"^[ \t]*", line).group(0).replace("\t", "    "))


def to_blocks(src):
    """Same structure rules as Work Log's renderMd(). Children sit under "_children"."""
    out, para, code, stack = [], [], None, []
    lines = src.replace("\r", "").split("\n")

    def flush():
        if para:
            out.extend(blocks_for("paragraph", rich("\n".join(para))))
            para.clear()

    def add_item(indent, blk):
        while stack and indent < stack[-1][0]:
            stack.pop()
        if stack and indent > stack[-1][0]:
            siblings = stack[-1][1][-1].setdefault("_children", [])
            stack.append((indent, siblings))
        elif not stack:
            stack.append((indent, out))
        stack[-1][1].extend(blk)

    i = 0
    while i < len(lines):
        line = lines[i]
        if code is not None:
            if re.match(r"^\s*```", line):
                out.extend(blocks_for("code", [text_item(s) for s in chunks("\n".join(code))], language="plain text"))
                code = None
            else:
                code.append(line)
            i += 1
            continue
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if "|" in line and TABLE_SEP.match(nxt) and len(re.findall(r"-{3,}", nxt)) == len(table_cells(line)):
            flush()
            stack.clear()
            head = table_cells(line)
            rows, i = [head], i + 2
            while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                rows.append((table_cells(lines[i]) + [""] * len(head))[:len(head)])
                i += 1
            made = [{"object": "block", "type": "table_row", "table_row": {"cells": [rich(c) for c in r]}} for r in rows]
            out.append({"object": "block", "type": "table", "table": {
                "table_width": len(head), "has_column_header": True, "has_row_header": False,
                "children": made[:100]}, "_rows": made[100:]})
            continue
        i += 1
        if re.match(r"^\s*```", line):
            flush()
            stack.clear()
            code = []
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            flush()
            stack.clear()
            if len(m.group(1)) <= 2:
                out.extend(blocks_for("heading_3", rich(m.group(2))))
            else:
                out.extend(blocks_for("paragraph", rich(m.group(2), {"bold": True})))
            continue
        m = re.match(r"^\s*[-*+]\s+(?:\[([ xX])\]\s*)?(.*)$", line)
        if m:
            flush()
            if m.group(2).strip():
                if m.group(1) is not None:
                    add_item(indent_of(line), blocks_for("to_do", rich(m.group(2)), checked=m.group(1) in "xX"))
                else:
                    add_item(indent_of(line), blocks_for("bulleted_list_item", rich(m.group(2))))
            continue
        m = re.match(r"^\s*\d+[.)]\s+(.*)$", line)
        if m:
            flush()
            add_item(indent_of(line), blocks_for("numbered_list_item", rich(m.group(1))))
            continue
        if not line.strip():
            flush()
            stack.clear()
            continue
        stack.clear()
        para.append(line)
    if code is not None:
        out.extend(blocks_for("code", [text_item(s) for s in chunks("\n".join(code))], language="plain text"))
    flush()
    return out


def chunks(s, size=1900):
    return [s[i:i + size] for i in range(0, len(s), size)] or [""]


# ---------------------------------------------------------------- Notion

class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code = status, code


class Offline(Exception):
    pass


class Notion:
    def __init__(self, token):
        self._token = token
        self._ssl = ssl.create_default_context(cafile="/etc/ssl/cert.pem" if os.path.exists("/etc/ssl/cert.pem") else None)
        self._last = 0.0

    def request(self, method, path, body=None, raw=None, content_type="application/json"):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        for attempt in range(6):
            time.sleep(max(0.0, 0.36 - (time.time() - self._last)))   # about 3 requests a second
            req = urllib.request.Request(API + path, data=data, method=method, headers={
                "Authorization": "Bearer " + self._token, "Notion-Version": API_VERSION})
            if data is not None:
                req.add_header("Content-Type", content_type)
            try:
                with urllib.request.urlopen(req, timeout=90, context=self._ssl) as r:
                    return json.loads(r.read() or b"{}")
            except urllib.error.HTTPError as e:
                try:
                    info = json.loads(e.read() or b"{}")
                except ValueError:
                    info = {}
                again = e.code in (429, 529) or (e.code >= 500 and method in ("GET", "DELETE"))
                if again and attempt < 5:
                    wait = e.headers.get("Retry-After", "")
                    time.sleep(min(int(wait) if wait.isdigit() else 2 ** attempt, 60))
                    continue
                raise ApiError(e.code, info.get("code", ""), info.get("message", ""))
            except (urllib.error.URLError, OSError) as e:
                raise Offline(str(getattr(e, "reason", e)))
            finally:
                self._last = time.time()

    def pages(self, method, path, body=None):
        cursor = None
        while True:
            if method == "GET":
                res = self.request("GET", path + "?page_size=100" + (f"&start_cursor={cursor}" if cursor else ""))
            else:
                res = self.request(method, path, {**(body or {}), "page_size": 100, **({"start_cursor": cursor} if cursor else {})})
            yield from res["results"]
            cursor = res.get("next_cursor")
            if not res.get("has_more") or not cursor:
                return

    def children(self, block_id):
        return [b for b in self.pages("GET", f"/blocks/{block_id}/children") if not b.get("in_trash")]

    def upload(self, file):
        mime = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        made = self.request("POST", "/file_uploads", {"filename": file.name, "content_type": mime})
        edge = uuid.uuid4().hex
        name = file.name.replace("\\", "_").replace('"', "_")
        head = (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                f"Content-Type: {mime}\r\n\r\n").encode()
        self.request("POST", f"/file_uploads/{made['id']}/send", raw=head + file.read_bytes() + f"\r\n--{edge}--\r\n".encode(),
                     content_type=f"multipart/form-data; boundary={edge}")
        return made["id"]


def plain(items):
    return "".join(t.get("plain_text", (t.get("text") or {}).get("content", "")) for t in items or [])


def block_text(b):
    return plain((b.get(b["type"]) or {}).get("rich_text"))


def read_entries(api, data_source_id):
    out = []
    for page in api.pages("POST", f"/data_sources/{data_source_id}/query"):
        if page.get("object") != "page" or page.get("in_trash"):
            continue
        p = page["properties"]
        title = next((plain(v["title"]) for v in p.values() if v.get("type") == "title"), "")
        codes = plain(p["Experiment codes"].get("rich_text"))
        out.append({"id": page["id"], "title": title or "(no name)",
                    "projects": [norm_project(o["name"]) for o in p["Projects"].get("multi_select", [])],
                    "codes": {norm_code(c) for c in re.split(r"[,;\n]", codes) if c.strip()}})
    return out


def match(note, entries):
    """(entries to update, problems). A code must be exact and a project shared."""
    found, problems = [], []
    for code in note.codes:
        with_code = [e for e in entries if norm_code(code) in e["codes"]]
        good = [e for e in with_code if set(e["projects"]) & set(note.projects)]
        if len(good) == 1:
            if good[0] not in found:
                found.append(good[0])
        elif good:
            problems.append(f"{code}: more than one Notion entry has this code and project; not sent")
        elif with_code:
            theirs = ", ".join(with_code[0]["projects"]) or "no project"
            problems.append(f"{code}: the Notion entry is under {theirs}, this note is under {', '.join(note.projects) or 'no project'}")
        else:
            problems.append(f"{code}: no Notion entry has this code")
    return found, problems


class Sync:
    def __init__(self, api, state, save, bot_id, upload_limit, section="Lab notes"):
        self.api, self.state, self.save, self.bot, self.limit = api, state, save, bot_id, upload_limit
        self.section = section
        self.warnings = []

    # -- building the copy
    def content(self, note):
        about = f"From Work Log ({TYPES[note.type]}). Edit it there and this copy updates by itself."
        out = blocks_for("paragraph", [text_item(about, {"color": "gray"})])
        if note.result:
            out += blocks_for("paragraph", [text_item("Result: ", {"bold": True}), text_item(note.result)])
        out += to_blocks(note.main)
        if note.links or note.files:
            out += blocks_for("paragraph", [text_item("Attachments", {"bold": True})])
        for label, url in note.links:
            out += blocks_for("bulleted_list_item", [text_item((label or url)[:1900], None, url)])
        for label, file in note.files:
            out += self.attachment(note, label, file)
        return out

    def attachment(self, note, label, file):
        why = None
        ext = file.suffix.lower().lstrip(".") if file else ""
        if not file or not file.is_file():
            why = "file not found in Work Log"
        elif ext not in IMAGE_EXT | OTHER_EXT:
            why = "Notion doesn't take this file type"
        elif file.stat().st_size > self.limit:
            why = f"larger than {self.limit // (1024 * 1024)} MB"
        if not why:
            try:
                fid = self.api.upload(file)
                kind = "image" if ext in IMAGE_EXT else "pdf" if ext == "pdf" else "file"
                body = {"type": "file_upload", "file_upload": {"id": fid}}
                if label and label != file.name:
                    body["caption"] = [text_item(label[:1900])]
                return [{"object": "block", "type": kind, kind: body}]
            except ApiError as e:
                if e.status != 400:
                    raise
                why = "Notion refused the file"
        self.warnings.append(f"{note.heading}: \"{label}\" was not uploaded ({why})")
        return blocks_for("bulleted_list_item", [text_item(f"{label} (kept in Work Log: {why})"[:1900])])

    # -- writing it
    def append(self, parent, items, after=None):
        for i in range(0, len(items), 50):
            batch = items[i:i + 50]
            body = {"children": [{k: v for k, v in b.items() if not k.startswith("_")} for b in batch]}
            if after:
                body["position"] = {"type": "after_block", "after_block": {"id": after}}
            made = self.api.request("PATCH", f"/blocks/{parent}/children", body)["results"]
            if len(made) != len(batch):
                raise ApiError(0, "unexpected_reply", "Notion returned a different number of blocks")
            for b, new in zip(batch, made):
                kids = b.get("_children") or b.get("_rows")
                if kids:
                    self.append(new["id"], kids)
            after = made[-1]["id"] if after else None

    def touched_by_person(self, b):
        if b["created_by"]["id"] != self.bot or b["last_edited_by"]["id"] != self.bot:
            return True
        return bool(b.get("has_children")) and any(self.touched_by_person(c) for c in self.api.children(b["id"]))

    def section_block(self, page_id):
        for b in self.api.children(page_id):
            if b["type"].startswith("heading_") and squash(block_text(b)).lower() == self.section.lower():
                return b if b[b["type"]].get("is_toggleable") else None
        return None

    def live_toggle(self, block_id):
        try:
            b = self.api.request("GET", f"/blocks/{block_id}")
        except ApiError as e:
            if e.status == 404:
                return None
            raise
        return None if b.get("in_trash") else b

    def note_to_entry(self, note, entry):
        """Returns "added", "updated", "same", or a sentence saying why nothing was sent."""
        copies = self.state.setdefault("notes", {}).setdefault(note.key, {})
        rec = copies.get(entry["id"]) or {}
        mark = note.fingerprint()
        if rec.get("hash") == mark:
            return "same"
        toggle = self.live_toggle(rec["toggle"]) if rec.get("toggle") else None
        added = toggle is None
        old = []
        if toggle is None:
            section = self.section_block(entry["id"])
            if section is None:
                return f'{entry["title"]} has no collapsible "{self.section}" heading'
            known = {r.get("toggle") for c in self.state["notes"].values() for r in c.values()}
            # a copy made just before a lost connection is picked up again instead of doubled
            toggle = next((b for b in self.api.children(section["id"]) if b["type"] == "toggle"
                           and b["created_by"]["id"] == self.bot and b["id"] not in known
                           and block_text(b) == note.heading), None)
            if toggle is None:
                toggle = self.api.request("PATCH", f"/blocks/{section['id']}/children",
                                          {"children": blocks_for("toggle", chunk_items(note.heading))})["results"][0]
            rec = {"toggle": toggle["id"], "title": note.heading}
            copies[entry["id"]] = rec
            self.save()
        if toggle.get("has_children"):
            old = [b for b in self.api.children(toggle["id"]) if b["created_by"]["id"] == self.bot]
            if any(self.touched_by_person(b) for b in old):
                return (f'the copy in {entry["title"]} was edited in Notion, so it was left alone. To take the Work Log '
                        "version, delete that copy in Notion")
        new = self.content(note)          # uploads happen here, before anything is replaced
        self.append(toggle["id"], new, old[-1]["id"] if old else None)
        for b in old:
            self.api.request("DELETE", f"/blocks/{b['id']}")
        if rec.get("title") != note.heading:
            self.api.request("PATCH", f"/blocks/{toggle['id']}", {"toggle": {"rich_text": chunk_items(note.heading)}})
        rec.update(hash=mark, title=note.heading, entry=entry["title"], synced=datetime.now().isoformat(timespec="seconds"))
        self.save()
        return "added" if added else "updated"


def chunk_items(text):
    return [text_item(s) for s in chunks(text)]


# ---------------------------------------------------------------- running it

def run(api, cfg, state, save, only=None, dry=False, settle=SETTLE_SECONDS):
    """One pass. Returns (done, waiting, warnings) as lists of sentences."""
    root = Path(cfg["worklog_dir"])
    notes = read_notes(root, only, settle)
    done, waiting = [], []
    if not notes:
        return done, waiting, []
    me = api.request("GET", "/users/me")
    limit = min(DIRECT_UPLOAD_LIMIT, ((me.get("bot") or {}).get("workspace_limits") or {}).get("max_file_upload_size_in_bytes") or DIRECT_UPLOAD_LIMIT)
    entries = read_entries(api, cfg["data_source_id"])
    sync = Sync(api, state, save, me["id"], limit, cfg["section"])
    for note in notes:
        found, problems = match(note, entries)
        waiting += [f"{note.heading}: {p}" for p in problems]
        ids = {e["id"] for e in found}
        for pid, rec in state.get("notes", {}).get(note.key, {}).items():
            if pid not in ids and rec.get("hash") and any(e["id"] == pid for e in entries):
                waiting.append(f"{note.heading}: an earlier copy is still in {rec.get('entry')}, which no longer matches. Delete it in Notion if it's not needed")
        for entry in found:
            if dry:
                rec = state.get("notes", {}).get(note.key, {}).get(entry["id"], {})
                if rec.get("hash") != note.fingerprint():
                    done.append(f"would send: {note.heading} -> {entry['title']}")
                continue
            try:
                res = sync.note_to_entry(note, entry)
            except ApiError as e:
                if e.status == 401:
                    raise
                res = f"Notion returned an error ({e.status} {e.code}); it will be tried again"
            if res in ("added", "updated"):
                done.append(f"{res}: {note.heading} -> {entry['title']}")
            elif res != "same":
                waiting.append(f"{note.heading}: {res}")
    return done, waiting, sync.warnings


def token_from_keychain(service):
    r = subprocess.run(["/usr/bin/security", "find-generic-password", "-s", service, "-w"], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser(description="Copy Work Log lab notes into matching Notion lab note entries.")
    ap.add_argument("--dry-run", action="store_true", help="show what would be sent; change nothing in Notion")
    ap.add_argument("--only", help="only notes whose file name contains this text")
    ap.add_argument("--worklog", help="use another Work Log data folder (for tests)")
    ap.add_argument("--app-dir", default=str(APP_DIR), help="folder with config.json and state.json")
    args = ap.parse_args()
    app = Path(args.app_dir)
    app.mkdir(parents=True, exist_ok=True)
    cfg = dict(DEFAULTS)
    if (app / "config.json").exists():
        cfg.update(json.loads((app / "config.json").read_text(encoding="utf-8")))
    if args.worklog:
        cfg["worklog_dir"] = args.worklog
    lock = open(app / "lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("Another sync is running.")
        return 0
    state_file = app / "state.json"
    state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
    save = lambda: write_atomic(state_file, json.dumps(state, indent=1, ensure_ascii=False))
    done, waiting, warnings, problem = [], [], [], ""
    token = token_from_keychain(cfg["keychain_service"])
    if not token:
        problem = "No Notion token in the Keychain yet."
    elif not cfg["data_source_id"]:
        problem = "config.json has no data_source_id."
    else:
        try:
            done, waiting, warnings = run(Notion(token), cfg, state, save, args.only, args.dry_run)
        except Offline:
            problem = "Couldn't reach Notion. It will try again."
        except ApiError as e:
            problem = {401: "Notion didn't accept the token. It may have expired or been replaced.",
                       404: "Notion can't find the Lab Note Entries database. Add the connection to it in Notion.",
                       403: "The Notion connection is missing a permission (it needs read, update and insert content)."
                       }.get(e.status, f"Notion returned an error ({e}). It will try again.")
    for line in ([problem] if problem else []) + done + ["check: " + w for w in waiting] + ["file: " + w for w in warnings]:
        print(datetime.now().strftime("%Y-%m-%d %H:%M"), line)
    if not (args.dry_run or args.only or args.worklog):
        recent = ([datetime.now().strftime("%Y-%m-%d %H:%M ") + d for d in done] + state.get("recent", []))[:30]
        # an upload problem is only seen when a note is sent, so it is kept until that note is sent again
        kept = [w for w in state.get("files", []) if not any(w.split(': "')[0] in d for d in done)] + warnings
        state.update(recent=recent, files=kept)
        save()
        out = ["Work Log to Notion lab note sync", "Last check: " + datetime.now().strftime("%Y-%m-%d %H:%M"), ""]
        out += ["PROBLEM: " + problem, ""] if problem else []
        out += ["Needs your attention:"] + (["- " + w for w in waiting] or ["- nothing"]) + [""]
        out += (["Attachments not uploaded:"] + ["- " + w for w in kept] + [""]) if kept else []
        out += ["Recently sent:"] + (["- " + r for r in recent] or ["- nothing yet"])
        write_atomic(Path(cfg["status_file"]), "\n".join(out) + "\n")
    return 1 if problem else 0


if __name__ == "__main__":
    sys.exit(main())
