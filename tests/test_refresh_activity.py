import importlib.util
import io
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

FILE = Path(__file__).resolve().parents[1] / "scripts" / "refresh-activity.py"
spec = importlib.util.spec_from_file_location("profile_activity", FILE)
activity = importlib.util.module_from_spec(spec)
spec.loader.exec_module(activity)

TODAY = date(2026, 12, 16)  # Wednesday, to exercise a midweek update.
SNAPSHOT = {"date": "2026-12-08", "rank": "B-"}
FIELDS = "".join(f'<text data-testid="{key}">{count}</text>' for count, key in enumerate(
    ("stars", "commits", "prs", "issues", "contribs"), 1))
RANK_SVG = (f'<svg><title>os233\'s GitHub Stats, Rank: B</title><style>'
            f'.rail{{stroke-dashoffset: 100;}}.ring{{stroke-dashoffset: 70;}}'
            f'</style>{FIELDS}</svg>').encode()


class ProfileActivity(unittest.TestCase):
    def setUp(self):
        self.days = {TODAY - timedelta(days=i): 1 for i in range(57)}
        self.days[TODAY] = 991

    def test_rolling_window_ends_yesterday_even_midweek(self):
        weeks, active = activity.summarize(self.days, TODAY)
        self.assertEqual(weeks[0][0], TODAY - timedelta(days=56))
        self.assertEqual(weeks[-1][0] + timedelta(days=6), TODAY - timedelta(days=1))
        self.assertEqual(sum(n for _, n in weeks), 56)
        self.assertEqual(active, 56)
        svg = activity.activity_graph(self.days, weeks, "dark")
        self.assertIn("10/21 – 12/15", svg)
        self.assertNotIn("991", svg)

    def test_missing_calendar_date_cannot_publish_zeroes(self):
        del self.days[TODAY - timedelta(days=4)]
        with self.assertRaisesRegex(ValueError, "incomplete"):
            activity.summarize(self.days, TODAY)

    def test_incomplete_calendar_leaves_existing_files_untouched(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "assets").mkdir()
            old_chart = root / "assets" / "activity-dark.svg"
            rank = root / "assets" / "rank-snapshot.json"
            old_chart.write_text("last chart")
            rank.write_text("last rank")
            cal = root / "calendar.html"
            cal.write_text("<html></html>")
            with patch.object(activity, "ROOT", root), patch.object(activity, "RANK_FILE", rank), patch.object(
                sys, "argv", ["refresh", "--calendar", str(cal), "--as-of", TODAY.isoformat(), "--refresh-rank"]
            ), patch.object(activity, "download_rank") as download:
                with self.assertRaisesRegex(ValueError, "incomplete"):
                    activity.main()
                download.assert_not_called()
            self.assertEqual(old_chart.read_text(), "last chart")
            self.assertEqual(rank.read_text(), "last rank")

    def test_fresh_rank_does_not_contact_service(self):
        recent = {**SNAPSHOT, "date": TODAY.isoformat()}
        with patch.object(activity, "download_rank") as download:
            self.assertIs(activity.refresh_rank(recent, TODAY), recent)
        download.assert_not_called()

    def test_rank_refreshes_the_next_day(self):
        due = {**SNAPSHOT, "date": (TODAY - timedelta(days=1)).isoformat()}
        with patch.object(activity, "download_rank", return_value=io.BytesIO(RANK_SVG)):
            result = activity.refresh_rank(due, TODAY)
        self.assertEqual(result["rank"], "B")
        self.assertEqual(result["ring"], 0.3)
        self.assertEqual(result["date"], TODAY.isoformat())

    def test_bad_rank_inputs_keep_last_valid_snapshot(self):
        with patch.object(activity, "download_rank", side_effect=OSError):
            self.assertIs(activity.refresh_rank(SNAPSHOT, TODAY), SNAPSHOT)
        for body in (b"{broken}", b"<svg><title>rate limit</title></svg>", RANK_SVG.replace(b"os233", b"another")):
            with patch.object(activity, "download_rank", return_value=io.BytesIO(body)):
                self.assertIs(activity.refresh_rank(SNAPSHOT, TODAY), SNAPSHOT)

    def test_language_shares_include_languages_outside_top_three(self):
        repos = [{"language": lang} for lang in ("Python", "Python", "Go", "C", "Rust", None)]
        for compact in (False, True):
            svg = activity.metric_cards(repos, None, "light", compact)
            self.assertIn("5 个仓库", svg)
            self.assertIn(">40%</text>", svg)
            self.assertEqual(svg.count(">20%</text>"), 2)
            self.assertNotIn("Rust", svg)
            empty = activity.metric_cards([], None, "dark", compact)
            self.assertIn("0 个仓库", empty)

    def test_peak_uses_only_completed_days(self):
        self.days[TODAY - timedelta(days=1)] = 12
        weeks, _ = activity.summarize(self.days, TODAY)
        graph = activity.activity_graph(self.days, weeks, "dark", compact=True)
        self.assertIn("单日最高 12 次", graph)
        self.assertEqual(graph.count("<circle "), 1)
