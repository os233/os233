"""Render eight full weeks of the public GitHub contribution calendar."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from html import escape
from html.parser import HTMLParser
from pathlib import Path
import re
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


def render(weeks: list[tuple[date, int]], active: int, mode: str) -> str:
    bg, line, ink, secondary, regular, latest, rail = COLORS[mode]
    start, end = weeks[0][0], weeks[-1][0] + timedelta(days=6)
    total = sum(count for _, count in weeks)
    high = max(4, ((max(n for _, n in weeks) + 3) // 4) * 4)
    chunks = []
    for i in range(5):
        y = 248 - 30*i
        chunks.append(f'<path d="M53 {y}h637" stroke="{line}" stroke-opacity=".68"/>')
        chunks.append(f'<text x="44" y="{y+5}" text-anchor="end" font-size="14" fill="{secondary}">{high*i//4}</text>')
    for i, (week, num) in enumerate(weeks):
        x = 87 + 77*i
        h = 120*num/high
        fill = latest if i == 7 else regular
        if num:
            chunks.append(f'<rect x="{x-18}" y="{248-h:.2f}" width="36" height="{h:.2f}" rx="3" fill="{fill}"/>')
            chunks.append(f'<text x="{x}" y="{max(112,240-h):.2f}" text-anchor="middle" font-size="15" font-weight="650" fill="{ink}">{num}</text>')
        else:
            chunks.append(f'<path d="M{x-13} 246h26" stroke="{rail}" stroke-width="3" stroke-linecap="round"/>')
        chunks.append(f'<text x="{x}" y="277" text-anchor="middle" font-size="14" fill="{secondary}">{week:%m/%d}</text>')
    desc = escape(f"{start} 至 {end}，共 {total} 次 GitHub 主页可见贡献、{active} 天有记录。每周：{', '.join(str(n) for _, n in weeks)}。")
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="720" height="304" viewBox="0 0 720 304" role="img" aria-labelledby="t d">
<title id="t">近八周贡献趋势</title><desc id="d">{desc}</desc>
<rect x="1" y="1" width="718" height="302" rx="15" fill="{bg}" stroke="{line}"/>
<g font-family="system-ui, -apple-system, Segoe UI, Noto Sans CJK SC, sans-serif">
 <text x="30" y="42" fill="{ink}" font-size="25" font-weight="720">近八周贡献</text>
 <text x="30" y="74" fill="{secondary}" font-weight="500" font-size="18">{start:%Y.%m.%d} – {end:%m.%d} · 每周汇总</text>
 <text x="690" y="43" text-anchor="end" fill="{ink}" font-size="25" font-weight="720">{total} 次 · {active} 天</text>
 <text x="690" y="74" text-anchor="end" fill="{secondary}" font-size="18">主页可见贡献 / 活跃日</text>
 {''.join(chunks)}
</g>
</svg>
'''


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calendar", type=Path, help="Optional saved public calendar HTML for offline builds")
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
    weeks, active = summarize(doc.counts(), today)
    for mode in COLORS:
        (ROOT / "assets" / f"activity-{mode}.svg").write_text(render(weeks, active, mode), encoding="utf-8")


if __name__ == "__main__":
    main()
