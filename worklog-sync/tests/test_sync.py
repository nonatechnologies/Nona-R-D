"""Tests for the sync with a stand-in for Notion. No network, no real notes.
Run: python3 -m unittest discover -s worklog-sync/tests
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import worklog_notion_sync as w  # noqa: E402

BOT, PERSON = "bot-1", "person-1"


class FakeNotion(w.Notion):
    """Keeps blocks in memory and applies the documented rules the sync relies on."""

    def __init__(self):
        self.blocks, self.kids, self.entries, self.log, self.n = {}, {}, [], [], 0
        self.fail_on = None

    def add(self, parent, body, who=BOT, after=None):
        self.n += 1
        kind = body["type"]
        inner = dict(body[kind])
        nested = inner.pop("children", [])
        for t in inner.get("rich_text", []):
            assert len(t["text"]["content"]) <= 2000
        assert len(inner.get("rich_text", [])) <= 100
        b = {"id": f"b{self.n}", "type": kind, kind: inner, "in_trash": False, "has_children": False,
             "created_by": {"id": who}, "last_edited_by": {"id": who}}
        self.blocks[b["id"]] = b
        row = self.kids.setdefault(parent, [])
        row.insert(row.index(after) + 1 if after else len(row), b["id"])
        if parent in self.blocks:
            self.blocks[parent]["has_children"] = True
        for c in nested:
            self.add(b["id"], c, who)
        return b

    def entry(self, title, projects, codes, section=True):
        pid = f"page{len(self.entries) + 1}"
        self.entries.append({"object": "page", "id": pid, "in_trash": False, "properties": {
            "Entry Name": {"type": "title", "title": [{"plain_text": title}]},
            "Projects": {"type": "multi_select", "multi_select": [{"name": p} for p in projects]},
            "Experiment codes": {"type": "rich_text", "rich_text": [{"plain_text": codes}]}}})
        self.add(pid, {"type": "heading_2", "heading_2": {"rich_text": [w.text_item("Pretest")], "is_toggleable": True}}, PERSON)
        if section:
            s = self.add(pid, {"type": "heading_2", "heading_2": {"rich_text": [w.text_item("Lab notes")], "is_toggleable": True}}, PERSON)
            self.add(s["id"], {"type": "bulleted_list_item", "bulleted_list_item": {"rich_text": [w.text_item("typed by hand")]}}, PERSON)
            return pid, s["id"]
        return pid, None

    def request(self, method, path, body=None, raw=None, content_type=None):
        self.log.append((method, path))
        if self.fail_on and self.fail_on(method, path, body):
            raise w.Offline("test")
        path = path.split("?")[0]
        if path == "/users/me":
            return {"id": BOT, "bot": {"workspace_limits": {"max_file_upload_size_in_bytes": 1000}}}
        if path.endswith("/query"):
            return {"results": self.entries, "has_more": False}
        if path.startswith("/file_uploads"):
            return {"id": "up1"}
        bid = path.split("/")[2]
        if path.endswith("/children"):
            if method == "GET":
                return {"results": [self.blocks[k] for k in self.kids.get(bid, []) if not self.blocks[k]["in_trash"]], "has_more": False}
            assert len(body["children"]) <= 100
            after, made = (body.get("position") or {}).get("after_block", {}).get("id"), []
            for c in body["children"]:
                assert not [k for k in c if k.startswith("_")]
                b = self.add(bid, c, BOT, after)
                after = b["id"] if after else None
                made.append(b)
            return {"results": made}
        b = self.blocks.get(bid)
        if not b:
            raise w.ApiError(404, "object_not_found", "")
        if method == "DELETE":
            b["in_trash"] = True
        if method == "PATCH":
            b[b["type"]].update(body[b["type"]])
        return b

    def tree(self, bid):
        out = []
        for k in self.kids.get(bid, []):
            b = self.blocks[k]
            if not b["in_trash"]:
                t = w.block_text(b)
                sub = self.tree(k)
                out.append((t or b["type"], sub) if sub else (t or b["type"]))
        return out


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "entries/2026").mkdir(parents=True)
        (self.root / "attachments/2026").mkdir(parents=True)
        self.api, self.state = FakeNotion(), {}

    def tearDown(self):
        self.tmp.cleanup()

    def note(self, name="n1", type="note", project="TEST A, TEST B", codes="20260101A", body="Hello", title="First note", extra=""):
        c = f"codes: {codes}\n" if codes else ""
        p = self.root / f"entries/2026/{name}.md"
        p.write_text(f"---\ntype: {type}\ntitle: {title}\ndate: 2026-01-01\ntime: 09:00\nproject: {project}\n{c}{extra}---\n\n{body}\n")
        return p

    def go(self, **kw):
        cfg = {"worklog_dir": str(self.root), "data_source_id": "ds", "section": "Lab notes"}
        return w.run(self.api, cfg, self.state, lambda: None, settle=0, **kw)

    def writes(self):
        return [x for x in self.api.log if x[0] != "GET" and not x[1].endswith("/query")]

    def test_sends_to_matching_entry_only(self):
        _, sec = self.api.entry("A", ["TEST A"], "20260101A")
        _, other = self.api.entry("B", ["TEST A"], "20260101B")
        self.note()
        done, waiting, _ = self.go()
        self.assertEqual((len(done), waiting), (1, []))
        t = self.api.tree(sec)
        self.assertEqual(t[0], "typed by hand")
        self.assertEqual(t[1][0], "2026-01-01 09:00 · First note")
        self.assertEqual(t[1][1][1], "Hello")
        self.assertEqual(self.api.tree(other), ["typed by hand"])

    def test_second_run_writes_nothing(self):
        self.api.entry("A", ["TEST A"], "20260101A")
        self.note()
        self.go()
        self.api.log.clear()
        self.assertEqual(self.go(), ([], [], []))
        self.assertEqual(self.writes(), [])

    def test_private_entries_never_leave(self):
        self.api.entry("A", ["TEST A"], "20260101A")
        self.note("t", type="task")
        self.note("m", type="meeting")
        self.note("n", codes="")
        self.assertEqual(self.go(), ([], [], []))
        self.assertEqual(self.api.log, [])

    def test_mismatches_are_reported_not_sent(self):
        self.api.entry("A", ["TEST C"], "20260101A")
        self.api.entry("D1", ["TEST A"], "20260101D")
        self.api.entry("D2", ["TEST A"], "20260101D")
        self.note("a")
        self.note("b", codes="20260101Z")
        self.note("c", codes="20260101D")
        self.note("d", codes="20260101")          # part of a code is not a match
        done, waiting, _ = self.go()
        self.assertEqual(done, [])
        self.assertEqual(len(waiting), 4)
        self.assertIn("TEST C", waiting[0])
        self.assertIn("no Notion entry", waiting[1])
        self.assertIn("more than one", waiting[2])
        self.assertEqual(self.writes(), [])

    def test_code_and_project_ignore_capitals(self):
        self.api.entry("A", ["Test A"], "20260101a, 20260102B")
        self.note()
        self.assertEqual(len(self.go()[0]), 1)

    def test_several_codes_go_to_several_entries(self):
        self.api.entry("A", ["TEST A"], "20260101A")
        self.api.entry("B", ["TEST B"], "20260101B")
        self.note(codes="20260101A, 20260101B")
        self.assertEqual(len(self.go()[0]), 2)

    def test_edit_replaces_only_our_blocks(self):
        _, sec = self.api.entry("A", ["TEST A"], "20260101A")
        self.note()
        self.go()
        tog = self.api.kids[sec][1]
        self.api.add(tog, {"type": "paragraph", "paragraph": {"rich_text": [w.text_item("added by a person")]}}, PERSON)
        self.note(body="Changed\n\nMore", title="Renamed")
        done, waiting, _ = self.go()
        self.assertEqual(waiting, [])
        self.assertTrue(done[0].startswith("updated"))
        t = self.api.tree(sec)
        self.assertEqual(len(t), 2)
        self.assertEqual(t[1][0], "2026-01-01 09:00 · Renamed")
        self.assertEqual(t[1][1][1:], ["Changed", "More", "added by a person"])

    def test_copy_edited_in_notion_is_left_alone(self):
        _, sec = self.api.entry("A", ["TEST A"], "20260101A")
        self.note(body="- one\n  - two")
        self.go()
        for b in self.api.blocks.values():
            if w.block_text(b) == "two":
                b["last_edited_by"] = {"id": PERSON}
        before = self.api.tree(sec)
        self.note(body="new text")
        done, waiting, _ = self.go()
        self.assertEqual(done, [])
        self.assertIn("edited in Notion", waiting[0])
        self.assertEqual(self.api.tree(sec), before)

    def test_deleted_copy_returns_only_when_note_changes(self):
        _, sec = self.api.entry("A", ["TEST A"], "20260101A")
        self.note()
        self.go()
        self.api.blocks[self.api.kids[sec][1]]["in_trash"] = True
        self.assertEqual(self.go()[0], [])
        self.note(body="edited")
        self.assertEqual(len(self.go()[0]), 1)
        self.assertEqual(len(self.api.tree(sec)), 2)

    def test_lost_connection_does_not_double(self):
        _, sec = self.api.entry("A", ["TEST A"], "20260101A")
        body = "\n\n".join(f"line {i}" for i in range(120))
        self.note(body=body)
        seen = []
        self.api.fail_on = lambda m, p, b: m == "PATCH" and (seen.append(1) or len(seen) == 3)
        with self.assertRaises(w.Offline):
            self.go()
        self.api.fail_on = None
        self.go()
        t = self.api.tree(sec)
        self.assertEqual(len(t), 2)
        self.assertEqual(t[1][1][1:], [f"line {i}" for i in range(120)])

    def test_lost_record_picks_up_unfinished_copy(self):
        _, sec = self.api.entry("A", ["TEST A"], "20260101A")
        self.note()
        self.go()
        self.state.clear()
        self.go()
        self.assertEqual(len(self.api.tree(sec)), 2)

    def test_moved_code_reports_old_copy(self):
        self.api.entry("A", ["TEST A"], "20260101A")
        self.api.entry("B", ["TEST A"], "20260101B")
        self.note()
        self.go()
        self.note(codes="20260101B", body="Hello again")
        done, waiting, _ = self.go()
        self.assertEqual(len(done), 1)
        self.assertIn("earlier copy is still in A", waiting[0])

    def test_entry_without_section(self):
        self.api.entry("A", ["TEST A"], "20260101A", section=False)
        self.note()
        done, waiting, _ = self.go()
        self.assertEqual(done, [])
        self.assertIn('no collapsible "Lab notes"', waiting[0])

    def test_attachments(self):
        _, sec = self.api.entry("A", ["TEST A"], "20260101A")
        (self.root / "attachments/2026/a.png").write_bytes(b"x")
        (self.root / "attachments/2026/big.pdf").write_bytes(b"x" * 2000)
        (self.root / "secret.txt").write_text("private")
        self.note(body="Text\n\n## Attachments\n\n- [a.png](../../attachments/2026/a.png)\n- [big.pdf](../../attachments/2026/big.pdf)\n"
                       "- [s](../../secret.txt)\n- [site](https://example.com/x)")
        _, _, warnings = self.go()
        self.assertEqual(len(warnings), 2)
        self.assertEqual(sum(p.endswith("/send") for _, p in self.api.log), 1)
        kinds = [b["type"] for b in self.api.blocks.values()]
        self.assertIn("image", kinds)

    def test_dry_run_changes_nothing(self):
        self.api.entry("A", ["TEST A"], "20260101A")
        self.note()
        self.assertEqual(len(self.go(dry=True)[0]), 1)
        self.assertEqual(self.writes(), [])


class ConvertTests(unittest.TestCase):
    def test_lists_nest(self):
        b = w.to_blocks("- a\n  - b\n    1. c\n- d\n- \n- [x] e\n- [ ] f")
        self.assertEqual([x["type"] for x in b], ["bulleted_list_item", "bulleted_list_item", "to_do", "to_do"])
        self.assertEqual(b[0]["_children"][0]["_children"][0]["type"], "numbered_list_item")
        self.assertTrue(b[2]["to_do"]["checked"])
        self.assertFalse(b[3]["to_do"]["checked"])

    def test_table(self):
        b = w.to_blocks("| V | I |\n| --- | ---: |\n| 150 | 2 \\| 3 |\n| 160 |\n\nafter")
        self.assertEqual([x["type"] for x in b], ["table", "paragraph"])
        rows = b[0]["table"]["children"]
        self.assertEqual([[w.plain(c) for c in r["table_row"]["cells"]] for r in rows], [["V", "I"], ["150", "2 | 3"], ["160", ""]])

    def test_inline(self):
        r = w.rich("**bold *not*** x<sup>2</sup> H<sub>2</sub>O ==hi== <span style=\"color:#d00000\">red</span> `c*d*` [t](https://e.com) 5*3*2 https://a.b/c")
        self.assertEqual(w.plain(r).replace("*", ""), "bold not x² H₂O hi red cd t 532 https://a.b/c")
        self.assertIn("red", [i.get("annotations", {}).get("color") for i in r])
        self.assertIn("https://e.com", [(i["text"].get("link") or {}).get("url") for i in r])

    def test_raised_text(self):
        self.assertEqual(w.plain(w.rich("25 <sup>o</sup>C, 10<sup>-3</sup>, a<sup>xy</sup>")), "25 °C, 10⁻³, a^(xy)")

    def test_long_text_is_kept(self):
        text = "x" * 9000
        b = w.to_blocks(text)
        self.assertEqual("".join(w.block_text(x) for x in b), text)

    def test_headings_and_code(self):
        b = w.to_blocks("## H\ntext\nmore\n```\n- raw\n```\n### S")
        self.assertEqual([x["type"] for x in b], ["heading_3", "paragraph", "code", "paragraph"])
        self.assertEqual(w.block_text(b[1]), "text\nmore")
        self.assertEqual(w.block_text(b[2]), "- raw")


if __name__ == "__main__":
    unittest.main()
