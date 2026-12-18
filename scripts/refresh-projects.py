"""Refresh the project's navigation row and recent milestones from public GitHub data."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html import escape
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = {"flow-ledger": "Flow Ledger", "WaterReminder": "WaterReminder", "ok-pp": "ok-pp"}
TZ = timezone(timedelta(hours=8))


@dataclass(frozen=True)
class Milestone:
    repo: str
    title: str
    url: str
    date: datetime


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = build_opener(NoRedirect())


def api(repo: str, endpoint: str = ""):
    if repo not in PROJECTS:
        raise ValueError("Unknown project")
    url = f"https://api.github.com/repos/os233/{repo}"
    if endpoint:
        url += f"/{endpoint}"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "os233-profile-projects"}
    token = os.getenv("GITHUB_TOKEN")
    credentials = [token, None] if token else [None]
    for auth in credentials:
        try:
            req_headers = headers | ({"Authorization": f"Bearer {auth}"} if auth else {})
            with OPENER.open(Request(url, headers=req_headers), timeout=8) as response:
                payload = response.read(2_000_001)
            break
        except HTTPError as error:
            if auth and error.code in {401, 403, 404, 429}:
                continue
            raise
    if len(payload) > 2_000_000:
        raise ValueError("GitHub response larger than expected")
    return json.loads(payload)


def read_public() -> dict:
    feeds = {}
    for repo in PROJECTS:
        metadata = api(repo)
        if not isinstance(metadata, dict) or metadata.get("private") is not False or (
            str(metadata.get("full_name", "")).casefold() != f"os233/{repo}".casefold()
        ):
            raise ValueError(f"Project is not a verified public repository: {repo}")
        feeds[repo] = {
            "pulls": api(repo, "pulls?state=closed&sort=updated&direction=desc&per_page=40"),
            "releases": api(repo, "releases?per_page=20"),
        }
        if any(not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)
               for rows in feeds[repo].values()):
            raise ValueError("GitHub did not return a list of records")
    return feeds


def event_date(value: str) -> datetime:
    d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("Missing timezone")
    return d.astimezone(TZ)


def latest(repo: str, feeds: dict) -> Milestone | None:
    events = []
    home = f"https://github.com/os233/{repo}"
    for row in feeds["pulls"]:
        if not row.get("merged_at"):
            continue
        user = row.get("user") or {}
        if user.get("type") == "Bot" or str(user.get("login", "")).endswith("[bot]"):
            continue
        num = row["number"]
        if type(num) is not int or num < 1:
            raise ValueError("Invalid pull request number")
        title = " ".join(row["title"].split())
        title = re.sub(r"^(?:feat|fix|docs|perf|test|build|ci|chore|refactor|style|revert)(?:\([^)]*\))?!?:\s*", "", title, count=1, flags=re.I)
        events.append(Milestone(repo, title or f"合并 PR #{num}", f"{home}/pull/{num}", event_date(row["merged_at"])))
    for row in feeds["releases"]:
        if row.get("draft") or not row.get("published_at"):
            continue
        tag = row["tag_name"]
        if not isinstance(tag, str) or not tag or tag in {".", ".."}:
            raise ValueError("Invalid release tag")
        verb = "预发布" if row.get("prerelease") else "发布"
        events.append(Milestone(repo, f"{verb} {tag}", f"{home}/releases/tag/{quote(tag, safe='')}", event_date(row["published_at"])))
    return max(events, key=lambda e: (e.date, e.url), default=None)


LANGUAGES = {"flow-ledger": "JavaScript", "ok-pp": "Python", "WaterReminder": "Kotlin"}
CAPTIONS = {
    "flow-ledger": "Markdown 笔记与数字花园",
    "ok-pp": "星布谷地 Windows 自动化工具",
    "WaterReminder": "Android 喝水提醒",
}


def render(feeds: dict) -> tuple[str, str]:
    results = {name: latest(name, feeds[name]) for name in PROJECTS}
    items = sorted((event for event in results.values() if event), key=lambda e: (e.date, e.repo), reverse=True)
    order = [event.repo for event in items] + [name for name in PROJECTS if results[name] is None]
    links = []
    for repo in order:
        link = f'<img src="./assets/icons/{repo}.svg" width="18" alt="">&nbsp;'
        link += f'<strong><a href="https://github.com/os233/{repo}">{PROJECTS[repo]}</a></strong>'
        if results[repo]:
            link += f' <sub>{results[repo].date:%m/%d}</sub>'
        release = latest(repo, {"pulls": [], "releases": feeds[repo]["releases"]})
        if release:
            link += f' <sub><a href="{escape(release.url)}">{escape(release.title)}</a></sub>'
        links.append(f'{link}<br>\n  <sub>{LANGUAGES[repo]} · {CAPTIONS[repo]}</sub>')
    lines = []
    for event in items:
        title = event.title if len(event.title) <= 76 else event.title[:75] + "…"
        lines.append(
            f'  <li><strong>{PROJECTS[event.repo]}</strong> · <a href="{escape(event.url)}">'
            f'{escape(title)}</a> · <sub>{event.date:%Y-%m-%d}</sub></li>'
        )
    update = "<ul>\n" + "\n".join(lines) + "\n</ul>" if lines else "暂无已合并 PR 或已发布版本。"
    nav = '<p align="center">\n  ' + "</p>\n<p align=\"center\">\n  ".join(links) + "\n</p>"
    return nav, update


def replace_block(readme: str, key: str, body: str) -> str:
    left, right = f"<!-- projects:{key}:start -->", f"<!-- projects:{key}:end -->"
    if readme.count(left) != 1 or readme.count(right) != 1:
        raise ValueError(f"Cannot find unique block: {key}")
    head, middle = readme.split(left, 1)
    if right not in middle:
        raise ValueError(f"Markers out of order: {key}")
    _, tail = middle.split(right, 1)
    return f"{head}{left}\n{body}\n{right}{tail}"


def update(readme_path: Path, source=read_public) -> bool:
    # Wait for every source before changing either block, then replace as one file.
    nav, recent = render(source())
    current = readme_path.read_text(encoding="utf-8")
    edited = replace_block(replace_block(current, "nav", nav), "recent", recent)
    if edited == current:
        return False
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=readme_path.parent, delete=False) as draft:
        draft.write(edited)
        temp = Path(draft.name)
    try:
        temp.replace(readme_path)
    finally:
        temp.unlink(missing_ok=True)
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--source", type=Path, help="Use an offline API snapshot for local verification")
    modes.add_argument("--check-live", action="store_true", help="Check public APIs without writing README")
    args = parser.parse_args()
    source = read_public if args.source is None else lambda: json.loads(args.source.read_text(encoding="utf-8"))
    if args.check_live:
        feeds = read_public()
        render(feeds)
        print(f"Confirmed public milestones: {sum(latest(repo, feeds[repo]) is not None for repo in PROJECTS)} of {len(PROJECTS)} projects.")
        return
    try:
        print("Refreshed project links and activity." if update(ROOT / "README.md", source) else "Project activity unchanged.")
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        if args.source:
            raise
        print("::warning::Project data unavailable; preserving the last successful README snapshot.")


if __name__ == "__main__":
    main()
