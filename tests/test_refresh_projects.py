import importlib.util
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.error import HTTPError, URLError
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


def metadata(name, **kwargs):
    return {
        "name": name, "full_name": f"os233/{name}", "private": False,
        "fork": False, "archived": False, "default_branch": "main",
        "language": "Python", "description": "Example", **kwargs,
    }


def fixture():
    feeds = {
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
    for name, feed in feeds.items():
        feed["metadata"] = metadata(name)
        feed["commits"] = []
    return feeds


def commit(sha, title, date, login="os233"):
    return {
        "sha": sha * 40, "author": {"login": login}, "committer": None,
        "commit": {"message": title, "author": {"date": date}, "committer": {"date": date}},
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

    def test_new_repos_and_meaningful_updates(self):
        feed = fixture()
        feed["new-project"] = {
            "metadata": metadata("new-project", language="TypeScript",
                                 description="New <project> & notes", created_at="2026-12-10T00:00:00Z"),
            "pulls": [], "releases": [],
            "commits": [commit("a", "bot cache update", "2026-12-15T00:00:00Z", "github-actions[bot]"),
                        commit("b", "New feature", "2026-12-14T00:00:00Z")],
        }
        nav, recent = projects.render(feed)
        self.assertLess(nav.index("new-project"), nav.index("ok-pp"))
        self.assertIn("TypeScript · New &lt;project&gt; &amp; notes", nav)
        self.assertNotIn("assets/icons/new-project.svg", nav)
        self.assertIn("New feature", recent)
        self.assertNotIn("bot cache update", recent)
        self.assertIn("/commit/" + "b" * 40, recent)

    def test_discovery_excludes_private_forks_archived_self_and_wrong_owner(self):
        rows = [metadata("os233"), metadata("private", private=True),
                metadata("fork", fork=True), metadata("archived", archived=True),
                metadata("foreign", full_name="other/foreign"), metadata("new")]
        with patch.object(projects, "api", side_effect=[rows, [], [], []]) as api:
            feeds = projects.read_public()
            self.assertEqual(list(feeds), ["new"])
            self.assertEqual(api.call_count, 4)
            self.assertTrue(all("repos/os233/new/" in call.args[0] for call in api.call_args_list[1:]))

    def test_pagination_new_empty_repository_and_limits(self):
        ignored = [metadata(f"fork-{i}", fork=True) for i in range(100)]
        new = metadata("just-created", created_at="2026-12-22T00:00:00Z")
        with patch.object(projects, "api", side_effect=[ignored, [new], [], [], []]) as api:
            feeds = projects.read_public()
            self.assertIn("page=2", api.call_args_list[1].args[0])
        nav, recent = projects.render(feeds)
        self.assertIn("just-created", nav)
        self.assertIn("创建仓库", recent)
        feed = {f"repo-{i}": {"metadata": metadata(f"repo-{i}", created_at="2026-12-22T00:00:00Z"),
                "pulls": [], "releases": [], "commits": []} for i in range(20)}
        nav, recent = projects.render(feed)
        self.assertEqual(nav.count("<strong>"), projects.FEATURED_LIMIT)
        self.assertEqual(recent.count("<li>"), projects.RECENT_LIMIT)
        self.assertEqual(len(projects.public_candidates([x["metadata"] for x in feed.values()])),
                         projects.CANDIDATE_LIMIT)

    def test_empty_repo_conflict_is_creation_not_failure(self):
        row = metadata("empty", created_at="2026-12-22T00:00:00Z")
        empty = HTTPError("https://api.github.com", 409, "Conflict", {}, None)
        with patch.object(projects, "api", side_effect=[[row], [], [], empty]):
            feeds = projects.read_public()
        self.assertIn("创建仓库", projects.render(feeds)[1])

    def test_bot_history_pages_find_latest_human_commit(self):
        row = metadata("busy", created_at="2026-01-01T00:00:00Z")
        bots = [commit("a", "automated cache", "2026-12-22T00:00:00Z",
                       "github-actions[bot]")] * 100
        human = commit("b", "real improvement", "2026-12-20T00:00:00Z")
        with patch.object(projects, "api", side_effect=[[row], [], [], bots, [human]]) as api:
            feeds = projects.read_public()
        self.assertIn("&page=2", api.call_args_list[-1].args[0])
        nav, recent = projects.render(feeds)
        self.assertIn("real improvement", recent)
        self.assertIn("2026-12-20", recent)
        self.assertNotIn("automated cache", recent)
        self.assertNotIn("创建仓库", recent)

    def test_all_bot_nonempty_history_is_not_empty_repository(self):
        row = metadata("only-bots", created_at="2026-01-01T00:00:00Z")
        bots = [commit("a", "automated cache", "2026-12-22T00:00:00Z",
                       "github-actions[bot]")]
        with patch.object(projects, "api", side_effect=[[row], [], [], bots]):
            feeds = projects.read_public()
        nav, recent = projects.render(feeds)
        self.assertIn("only-bots", nav)
        self.assertNotIn("创建仓库", recent)
        self.assertNotIn("2026-01-01", recent)

    def test_history_scan_limit_preserves_existing_snapshot(self):
        row = metadata("busy", created_at="2026-01-01T00:00:00Z")
        bots = [commit("a", "automated cache", "2026-12-22T00:00:00Z",
                       "github-actions[bot]")] * 100
        with TemporaryDirectory() as directory:
            path = Path(directory) / "README.md"
            path.write_text(EXAMPLE, encoding="utf-8")
            with patch.object(projects, "api", side_effect=[[row], [], []] + [bots] * 5):
                with self.assertRaises(ValueError):
                    projects.update(path, projects.read_public)
            self.assertEqual(EXAMPLE, path.read_text(encoding="utf-8"))

    def test_transient_network_request_retries_once(self):
        from unittest.mock import MagicMock
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b"[]"
        with patch.dict("os.environ", {}, clear=True):
            with patch.object(projects.OPENER, "open", side_effect=[URLError("timeout"), response]) as op:
                self.assertEqual(projects.api("users/os233/repos"), [])
                self.assertEqual(op.call_count, 2)

    def test_offline_private_repository_never_rendered(self):
        feed = fixture()
        feed["private"] = {"metadata": metadata("private", private=True),
                           "commits": [commit("a", "secret", "2026-12-22T00:00:00Z")],
                           "pulls": [], "releases": []}
        nav, recent = projects.render(feed)
        self.assertNotIn("private", nav)
        self.assertNotIn("secret", recent)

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
