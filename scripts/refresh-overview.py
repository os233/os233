"""Render this profile's public repository overview. No dependencies."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, timedelta
from html import escape
import json
import os
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OWNER = "os233"
THEMES = {
    "light": ("#f6f8fa", "#d4dde5", "#24374b", "#435970", "#456c8c", "#e2eaf2"),
    "dark": ("#161e28", "#364657", "#e5edf5", "#adbed0", "#a1bfd5", "#28384b"),
}


def load_public_repos() -> list[dict]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "os233-profile-overview",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    repos: list[dict] = []
    page = 1
    while True:
        url = f"https://api.github.com/users/{quote(OWNER)}/repos?type=owner&per_page=100&page={page}"
        with urlopen(Request(url, headers=headers), timeout=15) as res:
            rows = json.load(res)
        if not isinstance(rows, list):
            raise ValueError("GitHub did not return a repository list")
        repos.extend(rows)
        if len(rows) < 100:
            return repos
        page += 1


def select(repos: list[dict]) -> list[dict]:
    return [
        r for r in repos
        if r["owner"]["login"].casefold() == OWNER
        and r["name"].casefold() != OWNER
        and not (r["private"] or r["fork"] or r["archived"])
    ]


def render(repos: list[dict], today: date, mode: str) -> str:
    bg, line, ink, sub, accent, track = THEMES[mode]
    languages = Counter(r["language"] for r in repos if r["language"])
    window_start = today - timedelta(days=29)
    pushed = sum(
        window_start <= date.fromisoformat(r["pushed_at"][:10]) <= today
        for r in repos if r.get("pushed_at")
    )
    boxes = [
        (len(repos), "公开自有仓库"),
        (pushed, "近 30 天有推送"),
        (len(languages), "主要语言种类"),
    ]
    distribution = sorted(languages.items(), key=lambda pair: (-pair[1], pair[0].casefold()))
    shown = distribution[:4]
    extra = sum(n for _, n in distribution[4:])
    unknown = len(repos) - sum(languages.values())
    if extra or unknown:
        shown = [*shown[:3], ("其他 / 未标注", extra + unknown + sum(n for _, n in shown[3:]))]
    legend = "   ·   ".join(f"{lang} {n}" for lang, n in shown) or "暂无数据"
    unit_colors = ("#7198b8", "#89aca9", "#959cb9", "#aab6c2")
    if mode == "dark":
        unit_colors = ("#82a9cb", "#91b9b1", "#a59fbe", "#6e8298")
    left = 32
    bars = []
    for (label, value), color in zip(shown, unit_colors):
        width = 656 * value / max(len(repos), 1)
        bars.append(f'<rect x="{left:.3f}" y="237" width="{width:.3f}" height="8" fill="{color}"/>')
        left += width

    desc = "；".join(f"{label}：{value}" for value, label in boxes)
    desc = escape(f"{today} UTC，{desc}。仓库主要语言：{legend}。")
    chunks = []
    for x, (value, label) in zip((32, 260, 488), boxes):
        chunks.append(f'<text x="{x}" y="135" font-size="50" font-weight="700" fill="{ink}">{value}</text>')
        chunks.append(f'<text x="{x}" y="169" font-size="23" font-weight="550" fill="{sub}">{label}</text>')
    divider = f'<path d="M244 86v83m228-83v83M32 192h656" fill="none" stroke="{line}" stroke-width="1"/>'
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="720" height="300" viewBox="0 0 720 300" role="img" aria-labelledby="title desc">
<title id="title">os233 开发概览</title><desc id="desc">{desc}</desc>
<defs><clipPath id="bar"><rect x="32" y="237" width="656" height="8" rx="4"/></clipPath></defs>
<rect x="1" y="1" width="718" height="298" rx="15" fill="{bg}" stroke="{line}"/>
<g font-family="system-ui, -apple-system, Segoe UI, Noto Sans CJK SC, sans-serif">
 <text x="32" y="49" font-size="19" font-weight="700" fill="{accent}" letter-spacing="2">REPOSITORY OVERVIEW</text>
 <text x="688" y="49" text-anchor="end" font-size="17" font-weight="550" fill="{sub}">{today} UTC</text>
 {divider}
 {''.join(chunks)}
 <text x="32" y="223" font-size="21" font-weight="650" fill="{sub}">仓库主要语言</text>
 <rect x="32" y="237" width="656" height="8" rx="4" fill="{track}"/>
 <g clip-path="url(#bar)">{''.join(bars)}</g>
 <text x="32" y="278" font-size="20" font-weight="550" fill="{sub}">{escape(legend)}</text>
</g>
</svg>
'''


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, help="Optional local JSON for an offline build")
    parser.add_argument("--as-of", type=date.fromisoformat, help="UTC date override (YYYY-MM-DD)")
    args = parser.parse_args()
    from datetime import datetime, timezone

    today = args.as_of or datetime.now(timezone.utc).date()
    repos = select(json.loads(args.data.read_text(encoding="utf-8")) if args.data else load_public_repos())
    for mode in THEMES:
        (ROOT / "assets" / f"overview-{mode}.svg").write_text(render(repos, today, mode), encoding="utf-8")


if __name__ == "__main__":
    main()
