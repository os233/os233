"""Render eight full weeks of the public GitHub contribution calendar."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from html import escape
from html.parser import HTMLParser
from pathlib import Path
import math
import xml.etree.ElementTree as ET
import re
import json
import runpy
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CALENDAR = "https://github.com/users/os233/contributions"
COLORS = {
    "light": ("#f6f8fa", "#d4dee8", "#25374a", "#465e74", "#80a2bf", "#416c92", "#e1e9f1"),
    "dark": ("#161e28", "#394a5c", "#e5eef6", "#a9bdd0", "#658ba8", "#aacbe4", "#283848"),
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
    # End on the most recent Saturday strictly before the UTC snapshot date.
    end = today - timedelta(days=(today.weekday() + 2) % 7 or 7)
    start = end - timedelta(days=55)
    included = [start + timedelta(days=i) for i in range(56)]
    missing = [d for d in included if d not in days]
    if missing:
        raise ValueError(f"Calendar is incomplete: {len(missing)} dates missing; refusing to write zeros.")
    weeks = [(included[i], sum(days[d] for d in included[i:i+7])) for i in range(0, 56, 7)]
    return weeks, sum(days[d] > 0 for d in included)


def svg(title: str, desc: str, body: str, height: int) -> str:
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="720" height="{height}" viewBox="0 0 720 {height}" role="img" aria-labelledby="t d">
<title id="t">{escape(title)}</title><desc id="d">{escape(desc)}</desc>
<g font-family="system-ui, -apple-system, Segoe UI, Noto Sans CJK SC, sans-serif">{body}</g>
</svg>
'''


RANK_SOURCE = "https://github-readme-stats.vercel.app/api?username=os233&show_icons=true&hide_title=true&theme=transparent"
RANK_FILE = ROOT / "assets" / "rank-snapshot.json"


def unpack_rank(path: Path, today: date) -> dict:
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


def rank_panel(stats: dict, mode: str) -> str:
    _, _, ink, secondary, _, latest, rail = COLORS[mode]
    metrics = [("获星", "stars"), ("近一年提交", "commits"), ("Pull Requests", "prs"),
               ("Issues", "issues"), ("近一年贡献仓库", "contribs")]
    rows = []
    for i, (label, key) in enumerate(metrics):
        y = 61 + 22*i
        rows.append(f'<text x="28" y="{y}" font-size="16" fill="{secondary}">{label}</text>'
                    f'<text x="216" y="{y}" text-anchor="end" font-size="16" font-weight="650" fill="{ink}">{int(stats[key])}</text>')
    rank = escape(stats["rank"])
    arc = float(stats["ring"]) * 2 * math.pi * 32
    return f"""
<text x="28" y="34" fill="{ink}" font-size="22" font-weight="720">GitHub 统计</text>
<text x="321" y="32" text-anchor="end" font-size="12" fill="{secondary}">{escape(stats["date"])}</text>
{''.join(rows)}
<circle cx="283" cy="91" r="32" fill="none" stroke="{rail}" stroke-width="6"/>
<circle cx="283" cy="91" r="32" fill="none" stroke="{latest}" stroke-width="6" stroke-linecap="round"
 stroke-dasharray="{arc:.2f} 202" transform="rotate(-90 283 91)"/>
<text x="283" y="100" text-anchor="middle" fill="{ink}" font-size="26" font-weight="760">{rank}</text>
<text x="283" y="145" text-anchor="middle" fill="{secondary}" font-size="12">README STATS</text>
"""


def metric_cards(weeks: list[tuple[date, int]], active: int, repos: list[dict], stats: dict | None, mode: str) -> str:
    from collections import Counter

    bg, line, ink, secondary, regular, latest, rail = COLORS[mode]
    total, top = sum(n for _, n in weeks), max(n for _, n in weeks)
    counts = Counter(r["language"] for r in repos if r["language"])
    shares = sorted(counts.items(), key=lambda p: (-p[1], p[0].casefold()))[:3]
    bars = []
    for i, (name, count) in enumerate(shares):
        y = 74 + i*33
        label = name if len(name) <= 18 else name[:17] + "…"
        bars.append(
            f'<text x="398" y="{y}" font-size="18" fill="{secondary}">{escape(label)}</text>'
            f'<rect x="533" y="{y-11}" width="129" height="7" rx="3.5" fill="{rail}"/>'
            f'<rect x="533" y="{y-11}" width="{129*count/max(counts.values()):.1f}" height="7" rx="3.5" fill="{regular}"/>'
            f'<text x="689" y="{y}" text-anchor="end" font-size="18" fill="{ink}">{count}</text>'
        )
    if not shares:
        bars.append(f'<text x="398" y="78" font-size="18" fill="{secondary}">暂无主要语言</text>')
    contributions = f"""<text x="28" y="38" fill="{ink}" font-size="23" font-weight="720">贡献统计</text>
<text x="28" y="90" fill="{ink}" font-size="39" font-weight="740">{total}</text>
<text x="202" y="90" fill="{ink}" font-size="39" font-weight="740">{active}</text>
<text x="28" y="117" fill="{secondary}" font-size="18">可见贡献</text>
<text x="202" y="117" fill="{secondary}" font-size="18">活跃日</text>
<text x="28" y="147" fill="{secondary}" font-size="15">近八个完整周 · 最高一周 {top} 次</text>
"""
    body = f"""
<rect x="1" y="1" width="349" height="171" rx="13" fill="{bg}" stroke="{line}"/>
<rect x="370" y="1" width="349" height="171" rx="13" fill="{bg}" stroke="{line}"/>
{rank_panel(stats, mode) if stats else contributions}
<text x="398" y="38" fill="{ink}" font-size="23" font-weight="720">主要语言</text>
<text x="689" y="38" text-anchor="end" fill="{secondary}" font-size="14">按仓库数</text>
{''.join(bars)}
"""
    desc = "，".join(f"{name} {n} 个" for name, n in shares)
    summary = f"README Stats 分档 {stats['rank']}，快照 {stats['date']}。" if stats else f"近八周可见贡献 {total} 次、{active} 个活跃日。"
    return svg("GitHub 统计与主要语言", f"{summary}主要语言按公开仓库计数：{desc}。", body, 173)


def activity_graph(days: dict[date, int], weeks: list[tuple[date, int]], mode: str) -> str:
    bg, line, ink, secondary, regular, latest, rail = COLORS[mode]
    start, end = weeks[0][0], weeks[-1][0] + timedelta(days=6)
    series = [days[start + timedelta(days=i)] for i in range(56)]
    peak = max(series)
    cap = max(4, ((peak + 3) // 4) * 4)
    coords = [(52 + 11.52*i, 188 - 107*n/cap) for i, n in enumerate(series)]
    path = " ".join(f"{x:.2f},{y:.2f}" for x, y in coords)
    area = f"52,188 {path} {coords[-1][0]:.2f},188"
    grids = []
    for i in range(5):
        y = 188 - 107*i/4
        grids.append(f'<path d="M52 {y}h634" stroke="{line}" stroke-opacity=".7"/>')
        grids.append(f'<text x="43" y="{y+5}" text-anchor="end" font-size="14" fill="{secondary}">{cap*i//4}</text>')
    labels = []
    for i in (0, 14, 28, 42, 55):
        x, _ = coords[i]
        date_label = (start + timedelta(days=i)).strftime("%m/%d")
        labels.append(f'<text x="{x:.2f}" y="220" text-anchor="middle" font-size="15" fill="{secondary}">{date_label}</text>')
    markers = []
    for i, ((x, y), num) in enumerate(zip(coords, series)):
        if num:
            date_label = (start + timedelta(days=i)).isoformat()
            markers.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="3.1" fill="{latest}"><title>{date_label}：{num} 次</title></circle>')
    body = f"""
<defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1">
<stop stop-color="{regular}" stop-opacity=".36"/><stop offset="1" stop-color="{regular}" stop-opacity=".03"/>
</linearGradient></defs>
<rect x="1" y="1" width="718" height="242" rx="13" fill="{bg}" stroke="{line}"/>
<text x="28" y="39" fill="{ink}" font-size="23" font-weight="720">每日贡献</text>
<text x="690" y="39" text-anchor="end" fill="{secondary}" font-size="17">{start:%Y.%m.%d} – {end:%m.%d}</text>
<text x="28" y="64" fill="{secondary}" font-size="16">八个完整周 · GitHub 主页可见</text>
{''.join(grids)}
<polygon points="{area}" fill="url(#area)"/>
<polyline points="{path}" fill="none" stroke="{latest}" stroke-width="2.6" stroke-linejoin="round"/>
{''.join(markers)}
{''.join(labels)}
"""
    return svg("每日贡献折线", f"{start} 至 {end} 的 GitHub 主页可见贡献，单日最高 {peak} 次。", body, 244)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calendar", type=Path, help="Optional saved public calendar HTML")
    parser.add_argument("--repositories", type=Path, help="Optional saved GitHub repository JSON")
    parser.add_argument("--rank-svg", type=Path, help="Optional official GitHub Readme Stats SVG to refresh the rank snapshot")
    parser.add_argument("--as-of", type=date.fromisoformat, help="Override UTC date for reproducibility")
    args = parser.parse_args()
    today = args.as_of or datetime.now(timezone.utc).date()
    if args.calendar:
        source = args.calendar.read_text(encoding="utf-8")
    else:
        request = Request(CALENDAR, headers={"User-Agent": "os233-profile-calendar/1.0", "Accept-Language": "en-US,en;q=0.9"})
        with urlopen(request, timeout=15) as response:
            source = response.read().decode("utf-8")
    doc = Calendar()
    doc.feed(source)
    days = doc.counts()
    weeks, active = summarize(days, today)
    overview = runpy.run_path(str(Path(__file__).with_name("refresh-overview.py")))
    raw = json.loads(args.repositories.read_text(encoding="utf-8")) if args.repositories else overview["load_public_repos"]()
    repos = overview["select"](raw)
    if args.rank_svg:
        snapshot = unpack_rank(args.rank_svg, today)
        RANK_FILE.write_text(json.dumps(snapshot, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    else:
        snapshot = json.loads(RANK_FILE.read_text(encoding="utf-8")) if RANK_FILE.exists() else None
    for mode in COLORS:
        (ROOT / "assets" / f"activity-{mode}.svg").write_text(activity_graph(days, weeks, mode), encoding="utf-8")
        (ROOT / "assets" / f"metrics-{mode}.svg").write_text(metric_cards(weeks, active, repos, snapshot, mode), encoding="utf-8")


if __name__ == "__main__":
    main()
