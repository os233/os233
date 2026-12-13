"""Render the 56 most recent finished days of the public GitHub calendar."""
from __future__ import annotations

import argparse
from collections import Counter
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from html import escape
from html.parser import HTMLParser
from pathlib import Path
import math
import xml.etree.ElementTree as ET
import re
import json
from io import BytesIO
import runpy
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CALENDAR = "https://github.com/users/os233/contributions"
# Chart tokens mirror Flow Ledger; surrounding chrome is GitHub’s.
COLORS = {
    "light": ("#f7f8fa", "#dfe3eb", "#171a21", "#485267", "#7297ef", "#2456c6", "#e8eefc"),
    "dark": ("#181c24", "#3b4557", "#f1f3f8", "#c0c8d8", "#92b2ff", "#92b2ff", "#243150"),
}


class Calendar(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.keys: dict[str, date] = {}
        self.labels: dict[str, list[str]] = defaultdict(list)
        self.target: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        key, day = a.get("id"), a.get("data-date")
        if tag == "td" and key and day:
            self.keys[key] = date.fromisoformat(day)
        if tag == "tool-tip":
            self.target = a.get("for")

    def handle_endtag(self, tag: str) -> None:
        if tag == "tool-tip":
            self.target = None

    def handle_data(self, data: str) -> None:
        if self.target:
            self.labels[self.target].append(data)

    def counts(self) -> dict[date, int]:
        days = {}
        for key, day in self.keys.items():
            label = " ".join(self.labels.get(key, []))
            match = re.search(r"\b(No|[\d,]+)\s+contributions?\b", label, re.IGNORECASE)
            if match:
                n = match.group(1)
                days[day] = 0 if n.lower() == "no" else int(n.replace(",", ""))
        return days


def summarize(days: dict[date, int], today: date) -> tuple[list[tuple[date, int]], int]:
    # Leave today out while its contribution count may still be changing.
    end = today - timedelta(days=1)
    start = end - timedelta(days=55)
    included = [start + timedelta(days=i) for i in range(56)]
    missing = [d for d in included if d not in days]
    if missing:
        raise ValueError(f"Calendar is incomplete: {len(missing)} dates missing; refusing to write zeros.")
    weeks = [(included[i], sum(days[d] for d in included[i:i+7])) for i in range(0, 56, 7)]
    return weeks, sum(days[d] > 0 for d in included)


def svg(title: str, desc: str, body: str, height: int, width: int = 720) -> str:
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="t d">
<title id="t">{escape(title)}</title><desc id="d">{escape(desc)}</desc>
<g font-family="system-ui, -apple-system, Segoe UI, Noto Sans CJK SC, sans-serif">{body}</g>
</svg>
'''


RANK_SOURCE = "https://github-readme-stats.vercel.app/api?username=os233&show_icons=true&hide_title=true&theme=transparent"
RANK_FILE = ROOT / "assets" / "rank-snapshot.json"


def unpack_rank(path: Path | BytesIO, today: date) -> dict:
    # An error SVG or a card for another account must not overwrite the snapshot.
    root = ET.parse(path).getroot()
    title = root.find("{*}title")
    match = re.fullmatch(r"os233's GitHub Stats, Rank: (S|A\+?|A-|B\+?|B-|C\+?)", title.text if title is not None and title.text else "")
    if not match:
        raise ValueError("This is not a valid GitHub Readme Stats card for os233")
    by_id = {e.get("data-testid"): e for e in root.iter() if e.get("data-testid")}
    values = {key: int("".join(by_id[key].itertext()).strip().replace(",", "")) for key in (
        "stars", "commits", "prs", "issues", "contribs",
    )}
    css = "\n".join(e.text or "" for e in root.findall(".//{*}style"))
    dash = re.findall(r"stroke-dashoffset:\s*([0-9.]+)", css)
    if len(dash) != 2 or not 0 <= float(dash[1]) <= float(dash[0]) or float(dash[0]) == 0:
        raise ValueError("Missing or invalid ring geometry in the original SVG")
    ratio = round(1 - float(dash[1]) / float(dash[0]), 5)
    return dict(source=RANK_SOURCE, date=today.isoformat(), rank=match.group(1), ring=ratio, **values)


def download_rank() -> BytesIO:
    request = Request(RANK_SOURCE, headers={"User-Agent": "os233-profile-dashboard/1.0", "Accept": "image/svg+xml"})
    limit = 128 * 1024
    with urlopen(request, timeout=15) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Rank response is unexpectedly large")
    return BytesIO(data)


def refresh_rank(snapshot: dict | None, today: date) -> dict | None:
    if snapshot is not None and today - date.fromisoformat(snapshot["date"]) < timedelta(days=7):
        return snapshot
    try:
        return unpack_rank(download_rank(), today)
    except (OSError, ET.ParseError, KeyError, ValueError):
        print("Rank source unavailable or invalid; keeping the last good snapshot.")
        return snapshot


def metric_cards(repos: list[dict], stats: dict | None, mode: str, compact: bool = False) -> str:
    _, line, ink, secondary, _, accent, rail = COLORS[mode]
    shares = Counter(r["language"] for r in repos if r["language"])
    top = sorted(shares.items(), key=lambda p: (-p[1], p[0].casefold()))[:3]
    width = 386 if compact else 720
    summary = "   ·   ".join(f"{name[:15]} {n}" for name, n in top) or "暂无主要语言"
    rank_summary = "暂无排名快照"
    panel = f'<text x="22" y="65" font-size="16" fill="{secondary}">{rank_summary}</text>'
    if stats:
        rank = escape(stats["rank"])
        rank_summary = f"GitHub Readme Stats：{stats['rank']}，快照 {stats['date']}。"
        arc = float(stats["ring"]) * 2 * math.pi * 26
        labels = [("获星", "stars"), ("近一年提交", "commits"), ("Pull requests", "prs"),
                  ("Issues", "issues"), ("近一年贡献仓库", "contribs")]
        rows = []
        for i, (label, key) in enumerate(labels):
            y = 51 + i*24
            rows.append(f'<text x="149" y="{y}" font-size="16" fill="{secondary}">{label}</text>'
                        f'<text x="364" y="{y}" font-size="17" font-weight="680" text-anchor="end" fill="{ink}">{int(stats[key])}</text>')
        panel = f"""
<circle cx="62" cy="86" r="26" fill="none" stroke="{rail}" stroke-width="5"/>
<path d="M62 60a26 26 0 1 1 0 52a26 26 0 1 1 0 -52" fill="none" stroke="{accent}" stroke-width="5"
 stroke-linecap="round" stroke-dasharray="{arc:.2f} 164"/>
<text x="62" y="94" text-anchor="middle" fill="{ink}" font-size="23" font-weight="740">{rank}</text>
<path d="M117 36v118" stroke="{line}"/>
{''.join(rows)}
"""
    language_rows = "".join(
        f'<text x="449" y="{51+24*i}" fill="{secondary}" font-size="16">{escape(name[:18])}</text>'
        f'<text x="698" y="{51+24*i}" text-anchor="end" fill="{ink}" font-size="17" font-weight="680">{count}</text>'
        for i, (name, count) in enumerate(top)
    )
    language = f"""<path d="M22 168h342" stroke="{line}"/>
<text x="22" y="195" fill="{secondary}" font-size="14">主要语言</text>
<text x="104" y="195" fill="{ink}" font-size="14">{escape(summary)}</text>""" if compact else f"""
<path d="M416 11v143" stroke="{line}"/>
<text x="449" y="18" fill="{secondary}" font-size="12" letter-spacing="1.2">主要语言</text>
{language_rows}
<text x="449" y="{51+24*len(top)}" fill="{secondary}" font-size="12">{'按自有公开仓库计数' if top else '暂无主要语言'}</text>"""
    body = f"""
<text x="22" y="18" fill="{secondary}" font-size="12" letter-spacing="1.5">README STATS</text>
<text x="364" y="18" text-anchor="end" fill="{secondary}" font-size="12">{escape(stats['date']) if stats else ''}</text>
{panel}
{language}
"""
    return svg("GitHub 统计与主要语言", f"{rank_summary}主要语言按公开仓库计数：{summary}。",
               f'<g transform="translate(0 6)">{body}</g>', 213 if compact else 172, width)


def activity_graph(days: dict[date, int], weeks: list[tuple[date, int]], mode: str, compact: bool = False) -> str:
    _, line, ink, secondary, regular, accent, _ = COLORS[mode]
    grid_opacity = ".52" if mode == "dark" else ".80"
    width, height = (386, 246) if compact else (720, 270)
    start, end = weeks[0][0], weeks[-1][0] + timedelta(days=6)
    series = [days[start + timedelta(days=i)] for i in range(56)]
    total, active, peak = sum(series), sum(n > 0 for n in series), max(series)
    cap = max(4, ((peak + 3) // 4) * 4)
    left, right, top, bottom = 46, width - 30, 107 if compact else 96, height - 43
    xs = [left + (right-left)*i/55 for i in range(56)]
    y_at = lambda n: bottom - (bottom-top)*n/cap
    defs = f"""<defs><linearGradient id="area" x2="0" y2="1">
<stop stop-color="{regular}" stop-opacity=".16"/><stop offset="1" stop-color="{regular}" stop-opacity=".015"/>
</linearGradient></defs>"""
    grid = []
    for i in range(5):
        n = cap*i//4
        y = y_at(n)
        grid.append(f'<path d="M{left} {y:g}H{right}" stroke="{line}" stroke-opacity="{grid_opacity}"/>')
        grid.append(f'<text x="{left-9}" y="{y+4:g}" text-anchor="end" fill="{secondary}" font-size="12">{n}</text>')
    labels = []
    for i in ([0, 28, 55] if compact else [0, 14, 28, 42, 55]):
        label = (start + timedelta(days=i)).strftime("%m/%d")
        labels.append(f'<text x="{xs[i]:.2f}" y="{height-18}" text-anchor="middle" fill="{secondary}" font-size="13">{label}</text>')
    path = " ".join(f"{x:.2f},{y_at(n):.2f}" for x, n in zip(xs, series))
    points = "".join(f'<circle cx="{x:.2f}" cy="{y_at(n):.2f}" r="{2.3 if compact else 3}" fill="{accent}"><title>{start+timedelta(days=i)}：{n} 次</title></circle>'
                     for i, (x, n) in enumerate(zip(xs, series)) if n)
    body = f"""
{defs}
<text x="22" y="29" fill="{secondary}" font-size="12" letter-spacing="1.35">DAILY ACTIVITY</text>
<text x="{width-22}" y="29" text-anchor="end" fill="{secondary}" font-size="12">{start:%m/%d} – {end:%m/%d}</text>
<text x="22" y="68" fill="{ink}" font-size="31" font-weight="745">{total}</text>
<text x="{32+19*len(str(total))}" y="66" fill="{secondary}" font-size="15">次可见贡献</text>
<text x="{width-22}" y="66" text-anchor="end" fill="{secondary}" font-size="14">{active} 个活跃日</text>
{''.join(grid)}
<polygon points="{left},{bottom} {path} {right},{bottom}" fill="url(#area)"/>
<polyline points="{path}" fill="none" stroke="{accent}" stroke-width="2.3" stroke-linejoin="round"/>
{points}
{''.join(labels)}
"""
    return svg("每日贡献走势", f"{start} 至 {end} 的最近 56 天：{total} 次 GitHub 主页可见贡献、{active} 个活跃日、单日最高 {peak} 次。", body, height, width)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calendar", type=Path, help="Optional saved public calendar HTML")
    parser.add_argument("--repositories", type=Path, help="Optional saved GitHub repository JSON")
    rank = parser.add_mutually_exclusive_group()
    rank.add_argument("--rank-svg", type=Path, help="Validate and use a saved GitHub Readme Stats SVG")
    rank.add_argument("--refresh-rank", action="store_true", help="Fetch the external rank only when the cached snapshot is at least seven days old")
    parser.add_argument("--as-of", type=date.fromisoformat, help="Override the UTC+8 date for reproducibility")
    args = parser.parse_args()
    today = args.as_of or datetime.now(timezone(timedelta(hours=8))).date()
    if args.calendar:
        source = args.calendar.read_text(encoding="utf-8")
    else:
        request = Request(CALENDAR, headers={"User-Agent": "os233-profile-calendar/1.0", "Accept-Language": "en-US,en;q=0.9"})
        with urlopen(request, timeout=15) as response:
            source = response.read().decode("utf-8")
    doc = Calendar()
    doc.feed(source)
    days = doc.counts()
    weeks, _ = summarize(days, today)
    overview = runpy.run_path(str(Path(__file__).with_name("refresh-overview.py")))
    raw = json.loads(args.repositories.read_text(encoding="utf-8")) if args.repositories else overview["load_public_repos"]()
    repos = overview["select"](raw)
    previous = json.loads(RANK_FILE.read_text(encoding="utf-8")) if RANK_FILE.exists() else None
    if args.rank_svg:
        snapshot = unpack_rank(args.rank_svg, today)
    elif args.refresh_rank:
        snapshot = refresh_rank(previous, today)
    else:
        snapshot = previous

    outputs = {}
    for mode in COLORS:
        for compact in (False, True):
            suffix = f"compact-{mode}" if compact else mode
            outputs[ROOT / "assets" / f"activity-{suffix}.svg"] = activity_graph(days, weeks, mode, compact)
            outputs[ROOT / "assets" / f"metrics-{suffix}.svg"] = metric_cards(repos, snapshot, mode, compact)
    if snapshot is not None and snapshot != previous:
        outputs[RANK_FILE] = json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n"
    for path, output in outputs.items():
        path.write_text(output, encoding="utf-8")


if __name__ == "__main__":
    main()
