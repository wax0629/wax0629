#!/usr/bin/env python3
"""
Goodbye, Eri 4-Panel Manga Spread GitHub Profile Generator for @wax0629 (v6).

Outputs:
- assets/manga-4panel-{light,dark}.svg : Original 4-panel manga page with surgically cleaned
                                         speech bubbles and top-aligned vertical Chinese copy.
- assets/stats-strip-{light,dark}.svg  : Compact monochrome yearly contributions card
                                         (auto-updated daily by GitHub Actions using stdlib only).
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import json
import os
import subprocess
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT / "assets"
RAW_DIR = ASSETS_DIR / "raw"
STATS_CACHE = ASSETS_DIR / "stats-snapshot.json"

DEFAULT_USER = "wax0629"

THEMES = {
    "light": {
        "panel_bg": "#ffffff",
        "ink": "#111111",
        "muted": "#666668",
        "rule": "#e2e2e2",
        "border": "#111111",
        "art_dim": "0.0",
        "frame_stroke": "none",
    },
    "dark": {
        "panel_bg": "#13171e",
        "ink": "#eceef2",
        "muted": "#8b949e",
        "rule": "#2a303c",
        "border": "#d8dde6",
        "art_dim": "0.07",
        "frame_stroke": "#30363d",
    },
}

FONT_MONO = "'SF Mono', 'JetBrains Mono', ui-monospace, Menlo, Consolas, monospace"
FONT_MANGA = "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', 'Microsoft YaHei', sans-serif"
FONT_SANS = "-apple-system, BlinkMacSystemFont, 'PingFang SC', 'Hiragino Sans GB', 'Helvetica Neue', sans-serif"

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    repositories(first: 30, privacy: PUBLIC, isFork: false) {
      totalCount
    }
    contributionsCollection {
      contributionCalendar {
        totalContributions
      }
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
    }
  }
}
"""


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def fetch_github_stats(login: str) -> dict[str, Any]:
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": login}}).encode("utf-8")
        req = urllib.request.Request(
            "https://api.github.com/graphql",
            data=payload,
            headers={
                "Authorization": f"bearer {token}",
                "Content-Type": "application/json",
                "User-Agent": "wax0629-profile-renderer",
            },
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    else:
        cmd = ["gh", "api", "graphql", "-f", f"query={GRAPHQL_QUERY}", "-f", f"login={login}"]
        out = subprocess.check_output(cmd, text=True)
        raw = json.loads(out)

    user = raw["data"]["user"]
    cc = user["contributionsCollection"]
    return {
        "login": user["login"],
        "public_repos": user["repositories"]["totalCount"],
        "total_contributions": cc["contributionCalendar"]["totalContributions"],
        "commits": cc["totalCommitContributions"],
        "prs": cc["totalPullRequestContributions"],
        "issues": cc["totalIssueContributions"],
    }


def load_stats(live: bool, login: str) -> dict[str, Any]:
    if live:
        stats = fetch_github_stats(login)
        STATS_CACHE.parent.mkdir(parents=True, exist_ok=True)
        STATS_CACHE.write_text(json.dumps(stats, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return stats
    if STATS_CACHE.exists():
        return json.loads(STATS_CACHE.read_text(encoding="utf-8"))
    return fetch_github_stats(login)


def _clean_bubble_region(
    img_l: Any,
    seed_hint: tuple[int, int],
    box: tuple[int, int, int, int],
    white_thresh: int = 180,
) -> None:
    """Flood-fill speech bubble white interior, fill enclosed text holes, erode 1px to keep outline crisp."""
    x0, y0, x1, y1 = box
    sx, sy = seed_hint
    if img_l.getpixel((sx, sy)) < 235:
        found = False
        for r in range(1, 40):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    nx, ny = sx + dx, sy + dy
                    if x0 <= nx < x1 and y0 <= ny < y1 and img_l.getpixel((nx, ny)) >= 240:
                        sx, sy = nx, ny
                        found = True
                        break
                if found:
                    break
            if found:
                break

    visited: set[tuple[int, int]] = {(sx, sy)}
    q = deque([(sx, sy)])
    while q:
        cx, cy = q.popleft()
        for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
            if x0 <= nx < x1 and y0 <= ny < y1 and (nx, ny) not in visited:
                if img_l.getpixel((nx, ny)) >= white_thresh:
                    visited.add((nx, ny))
                    q.append((nx, ny))

    outside: set[tuple[int, int]] = set()
    oq: deque[tuple[int, int]] = deque()
    for x in range(x0, x1):
        for y in (y0, y1 - 1):
            if (x, y) not in visited:
                outside.add((x, y))
                oq.append((x, y))
    for y in range(y0, y1):
        for x in (x0, x1 - 1):
            if (x, y) not in visited and (x, y) not in outside:
                outside.add((x, y))
                oq.append((x, y))

    while oq:
        cx, cy = oq.popleft()
        for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
            if x0 <= nx < x1 and y0 <= ny < y1 and (nx, ny) not in visited and (nx, ny) not in outside:
                outside.add((nx, ny))
                oq.append((nx, ny))

    interior = {(x, y) for y in range(y0, y1) for x in range(x0, x1) if (x, y) not in outside}
    for x, y in interior:
        if all(((x + dx, y + dy) not in outside) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))):
            img_l.putpixel((x, y), 255)


def prepare_cleaned_original_data_uri(src_path: Path) -> tuple[str, int, int]:
    """Load original manga page, erase ONLY original bubble text, return (data_uri, width, height)."""
    from PIL import Image

    img = Image.open(src_path).convert("L")
    w, h = img.size

    _clean_bubble_region(img, (566, 40), (455, 0, 645, 265), white_thresh=180)
    _clean_bubble_region(img, (410, 355), (300, 290, 520, 470), white_thresh=180)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92, optimize=True)
    uri = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    return uri, w, h


def vertical_manga_columns(
    columns: list[list[str]],
    center_x: float,
    center_y: float,
    font_size: float = 16.0,
    col_step: float = 24.0,
    row_step: float = 18.0,
    fill: str = "#111111",
) -> str:
    """
    Typeset authentic top-aligned Chinese vertical manga dialogue:
    - Columns ordered RIGHT-TO-LEFT (columns[0] is rightmost).
    - Tokens inside each column stacked TOP-TO-BOTTOM with shared top baseline.
    - Short ASCII words ('Go', 'Star', 'Agent') render upright in compact tate-chu-yoko.
    - '…' renders as centered crisp 3-dot vertical ellipsis.
    """
    n_cols = len(columns)
    max_rows = max((len(c) for c in columns), default=1)
    rightmost_x = center_x + (n_cols - 1) * col_step / 2.0
    block_top_y = center_y - (max_rows - 1) * row_step / 2.0
    parts: list[str] = []

    for c_idx, col in enumerate(columns):
        cx = rightmost_x - c_idx * col_step
        for r_idx, token in enumerate(col):
            cy = block_top_y + r_idx * row_step
            if token == "…":
                for dy in (-5.0, 0.0, 5.0):
                    parts.append(f'<circle cx="{cx:.1f}" cy="{cy + dy:.1f}" r="1.45" fill="{fill}"/>')
            elif token.isascii() and len(token) > 1:
                if len(token) <= 2:
                    fs = font_size * 0.90
                elif len(token) <= 4:
                    fs = font_size * 0.84
                else:
                    fs = font_size * 0.78
                parts.append(
                    f'<text x="{cx:.1f}" y="{cy + fs * 0.35:.1f}" text-anchor="middle" '
                    f'font-family="{FONT_MANGA}" font-size="{fs:.1f}" font-weight="700" '
                    f'letter-spacing="-0.3" fill="{fill}">{esc(token)}</text>'
                )
            else:
                parts.append(
                    f'<text x="{cx:.1f}" y="{cy + font_size * 0.36:.1f}" text-anchor="middle" '
                    f'font-family="{FONT_MANGA}" font-size="{font_size:.1f}" font-weight="500" '
                    f'fill="{fill}">{esc(token)}</text>'
                )

    return "\n    ".join(parts)


def render_manga_4panel_svg(mode: str, img_uri: str, w: int, h: int) -> str:
    """Render the original 4-panel page with vector vertical Chinese dialogue inside the original bubbles."""
    t = THEMES[mode]

    lobe1_text = vertical_manga_columns(
        [["谢", "谢", "你"], ["逛", "到"], ["我", "主", "页"]],
        center_x=553,
        center_y=33,
        font_size=15.5,
        col_step=25.5,
        row_step=17.5,
    )
    lobe2_text = vertical_manga_columns(
        [["最", "近", "一", "直"], ["在", "研", "究"], ["Go", "语", "言"]],
        center_x=544,
        center_y=117,
        font_size=15.5,
        col_step=26.5,
        row_step=17.8,
    )
    lobe3_text = vertical_manga_columns(
        [["还", "在", "手", "搓"], ["自", "己", "的", "Agent"]],
        center_x=548,
        center_y=203,
        font_size=15.0,
        col_step=33.0,
        row_step=17.0,
    )
    p2_text = vertical_manga_columns(
        [["…", "那", "顺", "手"], ["点", "个", "Star", "？"]],
        center_x=414,
        center_y=387,
        font_size=19.0,
        col_step=36.0,
        row_step=23.5,
    )

    dim_rect = (
        f'<rect x="0" y="0" width="{w}" height="{h}" fill="#0d1117" opacity="{t["art_dim"]}"/>'
        if mode == "dark"
        else ""
    )
    frame_rect = (
        f'<rect x="0.75" y="0.75" width="{w - 1.5}" height="{h - 1.5}" fill="none" stroke="{t["frame_stroke"]}" stroke-width="1.5"/>'
        if t["frame_stroke"] != "none"
        else ""
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="wax0629 — 4-panel manga intro">
  <rect x="0" y="0" width="{w}" height="{h}" fill="#ffffff"/>
  <image href="{img_uri}" x="0" y="0" width="{w}" height="{h}" preserveAspectRatio="none"/>

  <!-- Panel 1 original 3-lobe speech bubble dialogue -->
  <g>
    {lobe1_text}
    {lobe2_text}
    {lobe3_text}
  </g>

  <!-- Panel 2 original pointed speech bubble dialogue -->
  <g>
    {p2_text}
  </g>

  {dim_rect}
  {frame_rect}
</svg>
"""


def render_stats_strip_svg(mode: str, stats: dict[str, Any]) -> str:
    """Compact monochrome manga-framed GitHub yearly contributions card."""
    t = THEMES[mode]
    W, H = 460, 74
    rule = t["rule"]

    total_c = f"{int(stats.get('total_contributions', 0)):,}"
    commits = f"{int(stats.get('commits', 0)):,}"
    prs = f"{int(stats.get('prs', 0)):,}"
    issues = f"{int(stats.get('issues', 0)):,}"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="GitHub Yearly Contributions">
  <rect x="1" y="1" width="{W - 2}" height="{H - 2}" fill="{t['panel_bg']}" stroke="{t['border']}" stroke-width="1.8"/>

  <!-- Hero total -->
  <text x="18" y="42" font-family="{FONT_SANS}" font-size="25" font-weight="800" fill="{t['ink']}">{total_c}</text>
  <text x="18" y="59" font-family="{FONT_SANS}" font-size="10.2" fill="{t['muted']}">近一年贡献</text>

  <!-- Vertical divider -->
  <line x1="126" y1="14" x2="126" y2="60" stroke="{rule}" stroke-width="1"/>

  <!-- 3 clean tabular counters -->
  <text x="148" y="37" font-family="{FONT_SANS}" font-size="17" font-weight="700" fill="{t['ink']}">{commits}</text>
  <text x="148" y="55" font-family="{FONT_MONO}" font-size="9.5" fill="{t['muted']}">COMMITS</text>

  <line x1="242" y1="18" x2="242" y2="56" stroke="{rule}" stroke-width="0.8"/>
  <text x="262" y="37" font-family="{FONT_SANS}" font-size="17" font-weight="700" fill="{t['ink']}">{prs}</text>
  <text x="262" y="55" font-family="{FONT_MONO}" font-size="9.5" fill="{t['muted']}">PULL REQ</text>

  <line x1="354" y1="18" x2="354" y2="56" stroke="{rule}" stroke-width="0.8"/>
  <text x="374" y="37" font-family="{FONT_SANS}" font-size="17" font-weight="700" fill="{t['ink']}">{issues}</text>
  <text x="374" y="55" font-family="{FONT_MONO}" font-size="9.5" fill="{t['muted']}">ISSUES</text>
</svg>
"""


def export_manga_png_from_svg(svg_path: Path, png_path: Path, w: int, h: int) -> None:
    """Rasterize SVG to crisp 2x Retina PNG (locks in PingFang SC manga typography across all OSes)."""
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if not Path(chrome).exists():
        return
    wrapper = svg_path.with_suffix(".tmp.html")
    wrapper.write_text(
        f'<!doctype html><html><body style="margin:0;padding:0;overflow:hidden;background:transparent;">'
        f'<img src="{svg_path.name}" width="{w}" height="{h}" style="display:block;"/></body></html>',
        encoding="utf-8",
    )
    try:
        subprocess.run(
            [
                chrome,
                "--headless=new",
                "--disable-gpu",
                f"--window-size={w},{h}",
                "--force-device-scale-factor=2",
                f"--screenshot={png_path}",
                f"file://{wrapper}",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # Convert cleanly to optimized grayscale PNG (sharp lines, tiny footprint)
        from PIL import Image

        img = Image.open(png_path).convert("L")
        img.save(png_path, format="PNG", optimize=True)
    finally:
        wrapper.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render Goodbye, Eri manga spread GitHub profile.")
    parser.add_argument("--live", action="store_true", help="Fetch live stats from GitHub GraphQL API.")
    parser.add_argument("--stats-only", action="store_true", help="Only re-render the dynamic stats strip SVG.")
    parser.add_argument("--user", default=os.environ.get("GITHUB_USER", DEFAULT_USER), help="GitHub username.")
    args = parser.parse_args()

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    stats = load_stats(live=args.live, login=args.user)

    for mode in ("light", "dark"):
        (ASSETS_DIR / f"stats-strip-{mode}.svg").write_text(
            render_stats_strip_svg(mode, stats), encoding="utf-8"
        )

    if not args.stats_only:
        raw_page = RAW_DIR / "original-page.jpg"
        if raw_page.exists():
            img_uri, w, h = prepare_cleaned_original_data_uri(raw_page)
            for mode in ("light", "dark"):
                svg_path = ASSETS_DIR / f"manga-4panel-{mode}.svg"
                svg_path.write_text(
                    render_manga_4panel_svg(mode, img_uri, w, h), encoding="utf-8"
                )
                export_manga_png_from_svg(svg_path, ASSETS_DIR / f"manga-4panel-{mode}.png", w, h)

    print("Rendered v6 profile assets successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
