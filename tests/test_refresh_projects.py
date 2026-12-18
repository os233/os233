import importlib.util
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "refresh-projects.py"
spec = importlib.util.spec_from_file_location("refresh_projects", SCRIPT)
projects = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = projects
spec.loader.exec_module(projects)

EXAMPLE = """Intro.

<!-- projects:nav:start -->
Old links
<!-- projects:nav:end -->

Details header.

<!-- projects:recent:start -->
Old updates
<!-- projects:recent:end -->

Privacy note.
"""


def fixture():
    return {
        "flow-ledger": {
            "pulls": [
                {"number": 9, "title": "chore: automation", "merged_at": "2026-12-13T23:00:00Z",
                 "user": {"type": "Bot"}},
                {"number": 8, "title": "user closed without merging", "merged_at": None},
                {"number": 7, "title": "fix(core): Keep <script> out & text intact",
                 "merged_at": "2026-12-13T03:00:00Z", "user": {"type": "User"}},
            ],
            "releases": [],
        },
        "WaterReminder": {"pulls": [], "releases": [
            {"tag_name": "draft-tag", "draft": True, "published_at": "2026-12-14T20:00:00Z"},
            {"tag_name": "v0.2.1", "published_at": "2026-12-01T09:00:00Z", "prerelease": False},
        ]},
        "ok-pp": {"pulls": [], "releases": [
            {"tag_name": "preview/v0.1", "published_at": "2026-12-13T20:00:00Z", "prerelease": True},
        ]},
    }


class ProjectUpdates(unittest.TestCase):
    def test_filters_sorts_escapes_and_labels(self):
        nav, recent = projects.render(fixture())
        self.assertLess(nav.index("ok-pp"), nav.index("Flow Ledger"))
        self.assertLess(nav.index("Flow Ledger"), nav.index("WaterReminder"))
        self.assertIn("<sub>12/14</sub>", nav)
        self.assertEqual(recent.count("<li>"), 3)
        self.assertIn("预发布 preview/v0.1", recent)
        self.assertIn("预发布 preview/v0.1", nav)
        self.assertIn("assets/icons/ok-pp.svg", nav)
        self.assertIn("Python · 星布谷地", nav)
        self.assertIn("/releases/tag/preview%2Fv0.1", recent)
        self.assertIn("/pull/7", recent)
        self.assertIn("Keep &lt;script&gt; out &amp; text intact", recent)
        self.assertNotIn("fix(core)", recent)
        self.assertNotIn("draft-tag", recent)
        self.assertNotIn("closed without merging", recent)
        self.assertNotIn("automation", recent)

    def test_nav_keeps_project_without_milestones(self):
        feed = fixture()
        feed["ok-pp"]["releases"] = []
        nav, recent = projects.render(feed)
        self.assertIn(">ok-pp</a>", nav)
        self.assertNotIn(">ok-pp</strong>", recent)

    def test_only_updates_marked_sections_and_is_idempotent(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "README.md"
            path.write_text(EXAMPLE, encoding="utf-8")
            self.assertTrue(projects.update(path, fixture))
            new = path.read_text(encoding="utf-8")
            for literal in ("Intro.", "Details header.", "Privacy note."):
                self.assertIn(literal, new)
            self.assertFalse(projects.update(path, fixture))
            self.assertEqual(path.read_text(encoding="utf-8"), new)

    def test_no_activity_is_requested_if_project_is_not_public(self):
        with patch.object(projects, "api", return_value={"full_name": "os233/flow-ledger", "private": True}) as api:
            with self.assertRaisesRegex(ValueError, "not a verified public repository"):
                projects.read_public()
            api.assert_called_once_with("flow-ledger")

    def test_failed_source_and_broken_markers_leave_readme_unchanged(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "README.md"
            path.write_text(EXAMPLE, encoding="utf-8")

            def unavailable():
                raise OSError("rate limited")

            with self.assertRaises(OSError):
                projects.update(path, unavailable)
            self.assertEqual(EXAMPLE, path.read_text(encoding="utf-8"))
            malformed = EXAMPLE.replace("projects:recent:end", "not the right marker")
            path.write_text(malformed, encoding="utf-8")
            with self.assertRaises(ValueError):
                projects.update(path, fixture)
            self.assertEqual(malformed, path.read_text(encoding="utf-8"))
