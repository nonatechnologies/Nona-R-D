"""Tests for the local half of the Claude-run sync. No network, no real notes."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import claude_sync as c  # noqa: E402
import worklog_notion_sync as w  # noqa: E402

A, B = "a" * 32, "b" * 32


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "entries/2026").mkdir(parents=True)
        (self.root / "attachments/2026").mkdir(parents=True)
        self.entries = c.read_entries([
            {"id": "https://app.notion.com/p/" + A, "title": "T\\_A", "projects": ["TEST A"], "codes": "20260101A"},
            {"id": B, "title": "T_B", "projects": ["TEST A"], "codes": ["20260101B"]}])

    def tearDown(self):
        self.tmp.cleanup()

    def note(self, body="Hello", codes="20260101A", type="note", title="First"):
        (self.root / "entries/2026/n.md").write_text(
            f"---\ntype: {type}\ntitle: {title}\ndate: 2026-01-01\ntime: 09:00\nproject: TEST A\ncodes: {codes}\n---\n\n{body}\n")

    def notes(self):
        return w.read_notes(self.root, settle=0)

    def store(self):
        return c.Store(self.root / "base")

    def cycle(self, status="sent"):
        s = self.store()
        if c.start(s, self.notes()) == "NOTHING TO DO":
            return None
        jobs = c.plan(s, self.notes(), self.entries)
        for j in jobs:
            c.record(s, j["job"], status)
        c.finish(s)
        return jobs

    def test_add_then_nothing_then_update(self):
        self.note()
        jobs = self.cycle()
        self.assertEqual([(j["action"], j["page_id"]) for j in jobs], [("add", A)])
        self.assertIsNone(self.cycle())
        self.note(body="Changed", title="Second")
        jobs = self.cycle()
        self.assertEqual((jobs[0]["action"], jobs[0]["old_block_title"], jobs[0]["block_title"]),
                         ("update", "2026-01-01 09:00 · First", "2026-01-01 09:00 · Second"))
        self.assertIsNone(self.cycle())

    def test_failed_or_stopped_job_is_tried_again(self):
        self.note()
        self.cycle("failed")
        self.assertEqual(len(self.cycle()), 1)

    def test_tasks_never_listed(self):
        self.note(type="task")
        self.assertIsNone(self.cycle())

    def test_unmatched_is_reported_and_rechecked(self):
        self.note(codes="20260101Z")
        self.assertEqual(self.cycle(), [])
        self.assertIn("no Notion entry", (self.root / "base/status.txt").read_text())
        self.entries[0]["codes"].add("20260101z")
        self.assertEqual(len(self.cycle()), 1)
        self.assertNotIn("no Notion entry", (self.root / "base/status.txt").read_text())

    def test_moved_note_keeps_old_copy_and_says_so(self):
        self.note()
        self.cycle()
        self.note(codes="20260101B")
        self.assertEqual([j["page_id"] for j in self.cycle()], [B])
        self.assertIn("earlier copy is still in T_A", (self.root / "base/status.txt").read_text())

    def test_check_sees_edits_not_formatting(self):
        self.note(body="**Flow** is 5.5 GPM\nsecond line\n\n- [ ] do_it\n- one\n  - two -5 V")
        self.cycle()
        self.note(body="new")
        s = self.store()
        c.start(s, self.notes())
        c.plan(s, self.notes(), self.entries)
        there = ("<toggle>\n2026-01-01 09:00 · First\n\n<p color=\"gray\">\nFrom Work Log (Note). Edit it there and this copy updates by itself.\n</p>\n\n"
                 "**Flow** is 5.5 GPM\\\nsecond line\n\n- [ ] do\\_it\n- one\n  - two -5 V\n</toggle>")
        self.assertEqual(c.check(s, 1, there), "SAME")
        for a, b in (("5.5", "5.6"), ("-5", "5"), ("[ ]", "[x]"), ("two", "two and more")):
            self.assertEqual(c.check(s, 1, there.replace(a, b)), "EDITED", a)

    def test_markdown(self):
        md = c.markdown(w.to_blocks("## H_1\n1 < 2 * 3\n# not\n\n- a\n  1. b\n    - c\n- [x] d\n\n| V | I |\n|---|---|\n| 1\\|2 | ==x== |\n\n```\na_b\n```"))
        self.assertEqual(md, "### H\\_1\n\n1 \\< 2 \\* 3\n\n### not\n\n- a\n    1. b\n        - c\n- [x] d\n\n| V | I |\n| --- | --- |\n"
                             '| 1\\|2 | <span color="yellow_bg">x</span> |\n\n```plain text\na_b\n```')

    def test_attachment_must_be_uploaded_before_recording(self):
        (self.root / "attachments/2026/a.png").write_bytes(b"x")
        self.note(body="T\n\n## Attachments\n\n- [a.png](../../attachments/2026/a.png)\n- [gone](../../attachments/2026/no.pdf)")
        s = self.store()
        c.start(s, self.notes())
        jobs = c.plan(s, self.notes(), self.entries)
        self.assertEqual([u["name"] for u in jobs[0]["uploads"]], ["a.png"])
        self.assertEqual(len(jobs[0]["warnings"]), 1)
        with self.assertRaises(SystemExit):
            c.record(s, 1, "sent")

    def test_upload_only_to_notion(self):
        (self.root / "attachments/2026/a.png").write_bytes(b"x")
        self.note(body="T\n\n## Attachments\n\n- [a.png](../../attachments/2026/a.png)")
        s = self.store()
        c.start(s, self.notes())
        c.plan(s, self.notes(), self.entries)
        for url in ("https://evil.example/x", "http://api.notion.com/x", "https://notion.com.evil.example/x"):
            with self.assertRaises(SystemExit):
                c.upload(s, 1, 1, {"upload_url": url})


if __name__ == "__main__":
    unittest.main()
