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
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
OWNER = "os233"
# Optional display overrides, not an allowlist of repositories.
DISPLAY_NAMES = {"flow-ledger": "Flow Ledger"}
FEATURED_LIMIT = 6
RECENT_LIMIT = 8
# Bound cross-repository API usage; most candidates need one commit page.
CANDIDATE_LIMIT = 12
COMMIT_PAGE_SIZE = 100
MAX_COMMIT_PAGES = 5
REPO_NAME = re.compile(r"[A-Za-z0-9_.-]+")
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


def api(path: str):
    url = f"https://api.github.com/{path}"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "os233-profile-projects"}
    token = os.getenv("GITHUB_TOKEN")
    credentials = [token, None] if token else [None]
    for auth in credentials:
        try:
            req_headers = headers | ({"Authorization": f"Bearer {auth}"} if auth else {})
            for attempt in range(2):
                try:
                    with OPENER.open(Request(url, headers=req_headers), timeout=15) as response:
                        payload = response.read(2_000_001)
                    break
                except HTTPError as error:
                    if attempt or error.code not in {500, 502, 503, 504}:
                        raise
                except (URLError, TimeoutError):
                    if attempt:
                        raise
            break
        except HTTPError as error:
            if auth and error.code in {401, 403, 404, 429}:
                continue
            raise
    if len(payload) > 2_000_000:
        raise ValueError("GitHub response larger than expected")
    return json.loads(payload)


def public_candidates(rows: list[dict]) -> list[dict]:
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("GitHub did not return a repository list")
    selected = []
    for row in rows:
        name = row.get("name")
        if (not isinstance(name, str) or not REPO_NAME.fullmatch(name)
                or name in {".", ".."} or name.casefold() == OWNER.casefold()
                or row.get("private") is not False or row.get("fork") is not False
                or row.get("archived") is not False
                or str(row.get("full_name", "")).casefold() != f"{OWNER}/{name}".casefold()):
            continue
        selected.append(row)
    # Only use pushed_at to bound API work, never as a displayed milestone.
    return sorted(selected, key=lambda row: (
        max(row.get("pushed_at") or "", row.get("created_at") or ""),
        row["name"].casefold()), reverse=True)[:CANDIDATE_LIMIT]


def read_public() -> dict:
    rows = []
    page = 1
    while True:
        batch = api(f"users/{OWNER}/repos?type=owner&sort=pushed&direction=desc&per_page=100&page={page}")
        if not isinstance(batch, list) or any(not isinstance(row, dict) for row in batch):
            raise ValueError("GitHub did not return a repository list")
        rows.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    feeds = {}
    for metadata in public_candidates(rows):
        repo = metadata["name"]
        base = f"repos/{OWNER}/{repo}"
        feeds[repo] = {
            "metadata": metadata,
            "pulls": api(f"{base}/pulls?state=closed&sort=updated&direction=desc&per_page=40"),
            "releases": api(f"{base}/releases?per_page=20"),
        }
        feeds[repo]["commits"] = read_commits(base, metadata["default_branch"])
        if any(not isinstance(feeds[repo][key], list)
               or any(not isinstance(row, dict) for row in feeds[repo][key])
               for key in ("pulls", "releases", "commits")):
            raise ValueError("GitHub did not return a list of records")
    return feeds


def event_date(value: str) -> datetime:
    d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError("Missing timezone")
    return d.astimezone(TZ)


def bot(user: dict | None) -> bool:
    user = user or {}
    login = str(user.get("login", "")).casefold()
    name = str(user.get("name", "")).casefold()
    email = str(user.get("email", "")).casefold()
    return (user.get("type") == "Bot" or login.endswith("[bot]") or name.endswith("[bot]")
            or "[bot]@" in email or email == "actions@github.com")


def is_bot_commit(row: dict) -> bool:
    commit = row["commit"]
    return any(bot(user) for user in (
        row.get("author"), row.get("committer"),
        commit["author"], commit.get("committer"),
    ))


def read_commits(base: str, branch: str) -> list[dict]:
    """Find recent non-bot activity without treating a truncated history as empty."""
    history = []
    for page in range(1, MAX_COMMIT_PAGES + 1):
        try:
            batch = api(
                f"{base}/commits?sha={quote(branch, safe='')}"
                f"&per_page={COMMIT_PAGE_SIZE}&page={page}"
            )
        except HTTPError as error:
            # An empty repository has no first page; later conflicts are failures.
            if page == 1 and error.code == 409:
                return []
            raise
        if not isinstance(batch, list) or any(not isinstance(row, dict) for row in batch):
            raise ValueError("GitHub did not return a commit list")
        history.extend(batch)
        if len(batch) < COMMIT_PAGE_SIZE or any(not is_bot_commit(row) for row in batch):
            return history
    # A bot-only bounded prefix proves neither an empty repo nor no human activity.
    # Fail closed so update() cannot overwrite the last known-good README.
    raise ValueError(f"Commit history scan limit reached for {base}")


def latest(repo: str, feeds: dict) -> Milestone | None:
    events = []
    home = f"https://github.com/os233/{repo}"
    for row in feeds["pulls"]:
        if not row.get("merged_at"):
            continue
        user = row.get("user") or {}
        if bot(user):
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
    for row in feeds.get("commits", []):
        commit = row["commit"]
        if is_bot_commit(row):
            continue
        sha = row["sha"]
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha):
            raise ValueError("Invalid commit SHA")
        title = " ".join(commit["message"].splitlines()[0].split()) if commit["message"] else ""
        title = re.sub(r"^(?:feat|fix|docs|perf|test|build|ci|chore|refactor|style|revert)(?:\([^)]*\))?!?:\s*", "", title, count=1, flags=re.I)
        # Prefer a PR/release when the timestamps are equal.
        date = event_date(commit["committer"]["date"])
        events.append(Milestone(repo, title or "更新代码", f"{home}/commit/{sha}", date))
    if not events and not feeds.get("commits") and feeds.get("metadata", {}).get("created_at"):
        events.append(Milestone(repo, "创建仓库", home, event_date(feeds["metadata"]["created_at"])))
    return max(events, key=lambda e: (e.date, "/commit/" not in e.url, e.url), default=None)


CAPTIONS = {
    "flow-ledger": "Markdown 笔记与数字花园",
    "ok-pp": "星布谷地 Windows 自动化工具",
    "WaterReminder": "Android 喝水提醒",
}


def short_text(value: str, limit: int = 76) -> str:
    value = " ".join(value.split())
    return value if len(value) <= limit else value[:limit - 1] + "…"


def render(feeds: dict) -> tuple[str, str]:
    # Also enforce public ownership for offline snapshots used by --source.
    names = [row["name"] for row in public_candidates(
        [feed["metadata"] for feed in feeds.values()]
    )]
    results = {name: latest(name, feeds[name]) for name in names}
    items = sorted((event for event in results.values() if event), key=lambda e: (
        e.date, e.repo.casefold()), reverse=True)
    order = [event.repo for event in items] + [name for name in names if results[name] is None]
    links = []
    for repo in order[:FEATURED_LIMIT]:
        meta = feeds[repo]["metadata"]
        name = escape(DISPLAY_NAMES.get(repo, repo))
        link = ""
        if (ROOT / "assets" / "icons" / f"{repo}.svg").is_file():
            link = f'<img src="./assets/icons/{escape(repo)}.svg" width="18" alt="">&nbsp;'
        link += f'<strong><a href="https://github.com/{OWNER}/{escape(repo)}">{name}</a></strong>'
        if results[repo]:
            link += f' <sub>{results[repo].date:%m/%d}</sub>'
        release = latest(repo, {"pulls": [], "releases": feeds[repo]["releases"]})
        if release:
            link += f' <sub><a href="{escape(release.url)}">{escape(release.title)}</a></sub>'
        caption = CAPTIONS.get(repo) or meta.get("description") or ""
        subtitle = " · ".join(filter(None, (meta.get("language"), short_text(caption))))
        links.append(f'{link}<br>\n  <sub>{escape(subtitle or "公开项目")}</sub>')
    lines = []
    for event in items[:RECENT_LIMIT]:
        name = escape(DISPLAY_NAMES.get(event.repo, event.repo))
        lines.append(
            f'  <li><strong>{name}</strong> · <a href="{escape(event.url)}">'
            f'{escape(short_text(event.title))}</a> · <sub>{event.date:%Y-%m-%d}</sub></li>'
        )
    update = "<ul>\n" + "\n".join(lines) + "\n</ul>" if lines else "暂无公开项目动态。"
    nav = ('<p align="center">\n  ' + "</p>\n<p align=\"center\">\n  ".join(links) + "\n</p>"
           if links else '<p align="center">暂无公开自有项目。</p>')
    nav += f'\n<p align="center"><sub><a href="https://github.com/{OWNER}?tab=repositories">全部公开仓库 ↗</a></sub></p>'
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
        print(f"Confirmed public milestones: {sum(latest(repo, feeds[repo]) is not None for repo in feeds)} of {len(feeds)} projects.")
        return
    try:
        print("Refreshed project links and activity." if update(ROOT / "README.md", source) else "Project activity unchanged.")
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        if args.source:
            raise
        print("::warning::Project data unavailable; preserving the last successful README snapshot.")


if __name__ == "__main__":
    main()
