#!/usr/bin/env python3
"""
Goodbye, Eri Two-Page Manga Spread GitHub Profile Generator for @wax0629 (v7).

Edit `profile.json` and commit — GitHub Actions automatically re-renders all Light/Dark assets!
- Right-side 4 panels are pure vector SVG (zero external dependencies).
- Left-side 4-panel manga PNG is only re-rasterized when `left_bubbles` or `assets/raw/original-page.jpg`
  changes (tracked via `assets/.left-hash`), keeping right-only text edits super fast (~5s in CI).
"""

from __future__ import annotations

import argparse
import base64
import datetime
import hashlib
import html
import io
import json
import os
import re
import shutil
import subprocess
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "profile.json"
ASSETS_DIR = ROOT / "assets"
RAW_DIR = ASSETS_DIR / "raw"
STATS_CACHE = ASSETS_DIR / "stats-snapshot.json"
LEFT_HASH_PATH = ASSETS_DIR / ".left-hash"

THEMES = {
    "light": {
        "panel_bg": "#ffffff",
        "subtle_bg": "#f5f5f4",
        "ink": "#111111",
        "ink_soft": "#2c2c2e",
        "muted": "#666668",
        "rule": "#dcdcdc",
        "border": "#111111",
        "tag_bg": "#111111",
        "tag_fg": "#ffffff",
        "accent": "#d62828",
        "art_dim": "0.0",
        "frame_stroke": "none",
    },
    "dark": {
        "panel_bg": "#13171e",
        "subtle_bg": "#1a1f28",
        "ink": "#eceef2",
        "ink_soft": "#c4c9d2",
        "muted": "#8b949e",
        "rule": "#2b313d",
        "border": "#d8dde6",
        "tag_bg": "#eceef2",
        "tag_fg": "#13171e",
        "accent": "#e63946",
        "art_dim": "0.07",
        "frame_stroke": "#30363d",
    },
}

FONT_MONO = "'SF Mono', 'JetBrains Mono', ui-monospace, Menlo, Consolas, monospace"
FONT_MANGA = "'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', 'Noto Sans SC', 'Microsoft YaHei', sans-serif"
FONT_SANS = "-apple-system, BlinkMacSystemFont, 'PingFang SC', 'Hiragino Sans GB', 'Noto Sans CJK SC', 'Helvetica Neue', sans-serif"

CONTRIB_MANGA_STYLES = {
    "light": {
        "lv0": "#f5f5f3",
        "lv0_stroke": "#ddddda",
        "lv1_bg": "#d8d8d6",
        "lv1_ink": "#666668",
        "lv2_bg": "#a6a6a8",
        "lv2_ink": "#38383a",
        "lv3": "#4c4c4e",
        "lv4": "#111111",
        "cell_stroke": "rgba(17,17,17,0.16)",
    },
    "dark": {
        "lv0": "#181d26",
        "lv0_stroke": "#28303e",
        "lv1_bg": "#323d4f",
        "lv1_ink": "#7e8ea8",
        "lv2_bg": "#5d6c85",
        "lv2_ink": "#b8c5d9",
        "lv3": "#adb8c9",
        "lv4": "#eceef2",
        "cell_stroke": "rgba(236,238,242,0.14)",
    },
}
MONTH_ABBR = ["", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def esc(text: str) -> str:
    return html.escape(str(text), quote=True)


def load_config() -> dict[str, Any]:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def compute_left_hash(cfg: dict[str, Any], raw_page: Path) -> str:
    h = hashlib.sha256()
    h.update(json.dumps(cfg.get("left_bubbles", {}), ensure_ascii=False, sort_keys=True).encode("utf-8"))
    if raw_page.exists():
        h.update(raw_page.read_bytes())
    return h.hexdigest()[:16]


def tokenize_vertical_column(text: str) -> list[str]:
    """Split a vertical manga string into tokens, keeping short ASCII words ('Go', 'Agent', 'Star') together."""
    return re.findall(r"[A-Za-z0-9]+|.", text)


def fetch_github_stats(login: str) -> dict[str, Any]:
    """Fetch exact public-profile contribution graph & total directly from GitHub's contributions endpoint.

    This requires no PAT/OAuth token and matches the exact green contribution graph shown on the user's
    GitHub profile (including private/org contribution counts when enabled on the profile).
    """
    req = urllib.request.Request(
        f"https://github.com/users/{login}/contributions",
        headers={"User-Agent": "wax0629-profile-renderer"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        page = resp.read().decode("utf-8")

    total_m = re.search(r"([0-9,]+)\s+contributions?\s+in the last year", page)
    if not total_m:
        raise RuntimeError(f"Could not parse yearly contribution total for {login}")
    total_contributions = int(total_m.group(1).replace(",", ""))

    cells: list[tuple[str, int]] = []
    for m in re.finditer(r'<td\b[^>]*data-date="(\d{4}-\d{2}-\d{2})"[^>]*>', page):
        tag = m.group(0)
        lv_m = re.search(r'data-level="([0-4])"', tag)
        if lv_m:
            cells.append((m.group(1), int(lv_m.group(1))))
    if not cells:
        raise RuntimeError(f"Could not parse contribution calendar cells for {login}")

    cells.sort(key=lambda item: item[0])
    start_date = datetime.date.fromisoformat(cells[0][0])
    end_date = datetime.date.fromisoformat(cells[-1][0])
    day_map = {dt: lv for dt, lv in cells}
    total_days = (end_date - start_date).days + 1
    levels = "".join(
        str(day_map.get((start_date + datetime.timedelta(days=i)).isoformat(), 0))
        for i in range(total_days)
    )

    return {
        "login": login,
        "total_contributions": total_contributions,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat(),
        "levels": levels,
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
    raw_columns: list[str],
    center_x: float,
    center_y: float,
    font_size: float = 16.0,
    col_step: float = 24.0,
    row_step: float = 18.0,
    fill: str = "#111111",
) -> str:
    """Typeset top-aligned right-to-left vertical Chinese manga dialogue."""
    columns = [tokenize_vertical_column(c) for c in raw_columns]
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
                fs = font_size * (0.90 if len(token) <= 2 else (0.84 if len(token) <= 4 else 0.78))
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


def render_manga_4panel_svg(mode: str, cfg: dict[str, Any], img_uri: str, w: int, h: int) -> str:
    """Left page: original 4-panel manga page with custom vertical Chinese dialogue."""
    t = THEMES[mode]
    b = cfg["left_bubbles"]

    lobe1_text = vertical_manga_columns(
        b["panel1_top"], center_x=553, center_y=33, font_size=15.5, col_step=25.5, row_step=17.5
    )
    lobe2_text = vertical_manga_columns(
        b["panel1_mid"], center_x=544, center_y=117, font_size=15.5, col_step=26.5, row_step=17.8
    )
    lobe3_cols = b["panel1_bot"]
    lobe3_step = 33.0 if len(lobe3_cols) <= 2 else 24.5
    lobe3_text = vertical_manga_columns(
        lobe3_cols, center_x=548, center_y=203, font_size=15.0, col_step=lobe3_step, row_step=17.0
    )
    p2_cols = b["panel2"]
    p2_step = 36.0 if len(p2_cols) <= 2 else 27.0
    p2_text = vertical_manga_columns(
        p2_cols, center_x=414, center_y=387, font_size=19.0, col_step=p2_step, row_step=23.5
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

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(cfg['user'])} — 4-panel manga intro">
  <rect x="0" y="0" width="{w}" height="{h}" fill="#ffffff"/>
  <image href="{img_uri}" x="0" y="0" width="{w}" height="{h}" preserveAspectRatio="none"/>

  <g>
    {lobe1_text}
    {lobe2_text}
    {lobe3_text}
  </g>
  <g>
    {p2_text}
  </g>

  {dim_rect}
  {frame_rect}
</svg>
"""


def manga_tone_defs(t: dict[str, str], pfx: str) -> str:
    ink = t["ink"]
    return f"""
    <pattern id="{pfx}-dots" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <circle cx="2" cy="2" r="0.95" fill="{ink}" opacity="0.14"/>
    </pattern>
    <pattern id="{pfx}-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)">
      <line x1="0" y1="0" x2="0" y2="6" stroke="{ink}" stroke-width="0.9" opacity="0.13"/>
    </pattern>
    """


def render_right_01_profile_svg(mode: str, cfg: dict[str, Any]) -> str:
    """Right Panel 01: Compact 作者档案 (single-line personal intro)."""
    t = THEMES[mode]
    p = cfg["profile"]
    bio = p.get("bio") or (p.get("bio_lines") or [""])[0]
    W, H = 460, 148
    fy, fh = 18, 124
    pfx = f"r1-{mode}"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="{esc(p['handle'])} — Author Profile">
  <defs>{manga_tone_defs(t, pfx)}</defs>

  <rect x="2" y="{fy}" width="{W - 4}" height="{fh}" fill="{t['panel_bg']}"/>
  <rect x="{W - 14}" y="{fy}" width="12" height="{fh}" fill="url(#{pfx}-dots)"/>

  <rect x="2" y="{fy}" width="94" height="25" fill="{t['tag_bg']}"/>
  <text x="49" y="{fy + 16.5}" text-anchor="middle" font-family="{FONT_SANS}" font-size="11.5" font-weight="700" letter-spacing="1.2" fill="{t['tag_fg']}">{esc(p['badge'])}</text>
  <text x="108" y="{fy + 16.5}" font-family="{FONT_MONO}" font-size="9.5" letter-spacing="1.4" fill="{t['muted']}">{esc(p['meta'])}</text>

  <text x="20" y="{fy + 58}" font-family="{FONT_SANS}" font-size="25" font-weight="800" letter-spacing="0.4" fill="{t['ink']}">{esc(p['handle'])}</text>
  <text x="144" y="{fy + 57}" font-family="{FONT_MONO}" font-size="12.5" fill="{t['muted']}">{esc(p['alias'])}</text>
  <line x1="20" y1="{fy + 70}" x2="{W - 24}" y2="{fy + 70}" stroke="{t['ink']}" stroke-width="1.2"/>

  <text x="20" y="{fy + 98}" font-family="{FONT_SANS}" font-size="12.4" fill="{t['ink_soft']}">{esc(bio)}</text>

  <rect x="2" y="{fy}" width="{W - 4}" height="{fh}" fill="none" stroke="{t['border']}" stroke-width="2.2"/>
</svg>
"""


def _estimate_tag_width(label: str) -> float:
    w = 18.0
    for ch in label:
        w += 10.6 if ord(ch) > 127 else 6.2
    return w


def render_right_02_eri_svg(mode: str, cfg: dict[str, Any]) -> str:
    """Right Panel 02: Expanded clickable flagship panel spotlighting Eri."""
    t = THEMES[mode]
    m = cfg["mainline"]
    lines = (m.get("desc_lines") or []) + ["", ""]
    tags = m.get("tags") or []
    W, H = 460, 214
    fy, fh = 2, 206
    pfx = f"r2-{mode}"

    # Render crisp manga-outline tech tags row
    tag_nodes: list[str] = []
    tx = 20.0
    ty = fy + 123
    for tag in tags:
        tw = _estimate_tag_width(tag)
        if tx + tw > W - 20:
            break
        tag_nodes.append(
            f'  <rect x="{tx:.1f}" y="{ty}" width="{tw:.1f}" height="21" fill="{t["subtle_bg"]}" stroke="{t["rule"]}" stroke-width="1"/>'
        )
        tag_nodes.append(
            f'  <text x="{tx + tw / 2:.1f}" y="{ty + 14}" text-anchor="middle" font-family="{FONT_MONO}" font-size="9.6" fill="{t["ink_soft"]}">{esc(tag)}</text>'
        )
        tx += tw + 7.0

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="Current Mainline — {esc(m['project'])}">
  <defs>{manga_tone_defs(t, pfx)}</defs>

  <rect x="2" y="{fy}" width="{W - 4}" height="{fh}" fill="{t['panel_bg']}"/>
  <rect x="2" y="{fy + fh - 10}" width="{W - 4}" height="10" fill="url(#{pfx}-hatch)"/>

  <rect x="2" y="{fy}" width="122" height="26" fill="{t['subtle_bg']}" stroke="{t['border']}" stroke-width="1.5"/>
  <text x="15" y="{fy + 17}" font-family="{FONT_SANS}" font-size="11.5" font-weight="700" fill="{t['ink']}">{esc(m['badge'])}</text>
  <text x="84" y="{fy + 16.5}" font-family="{FONT_MONO}" font-size="9" letter-spacing="0.8" fill="{t['muted']}">{esc(m['badge_en'])}</text>

  <path d="M 244 {fy + 8} H 442 V {fy + 30} H 244 L 234 {fy + 19} Z" fill="{t['subtle_bg']}" stroke="{t['ink']}" stroke-width="1.2"/>
  <text x="344" y="{fy + 22.5}" text-anchor="middle" font-family="{FONT_SANS}" font-size="10.2" fill="{t['ink_soft']}">{esc(m['note'])}</text>

  <text x="20" y="{fy + 58}" font-family="{FONT_SANS}" font-size="22" font-weight="800" fill="{t['ink']}">{esc(m['project'])}</text>
  <text x="58" y="{fy + 56.5}" font-family="{FONT_MONO}" font-size="11" fill="{t['muted']}">{esc(m['tagline'])}</text>
  <text x="{W - 20}" y="{fy + 56.5}" text-anchor="end" font-family="{FONT_MONO}" font-size="10.2" font-weight="700" fill="{t['ink']}"><tspan fill="{t['accent']}">●</tspan> {esc(m['status'])}</text>

  <line x1="20" y1="{fy + 69}" x2="{W - 20}" y2="{fy + 69}" stroke="{t['rule']}" stroke-width="0.9"/>

  <text x="20" y="{fy + 92}" font-family="{FONT_SANS}" font-size="12.8" fill="{t['ink']}">{esc(lines[0])}</text>
  <text x="20" y="{fy + 112}" font-family="{FONT_SANS}" font-size="12.8" fill="{t['ink']}">{esc(lines[1])}</text>

{chr(10).join(tag_nodes)}

  <rect x="20" y="{fy + 157}" width="134" height="28" fill="{t['tag_bg']}"/>
  <text x="87" y="{fy + 175}" text-anchor="middle" font-family="{FONT_SANS}" font-size="11.5" font-weight="700" fill="{t['tag_fg']}">{esc(m['cta'])}</text>
  <text x="168" y="{fy + 175}" font-family="{FONT_SANS}" font-size="11.5" fill="{t['muted']}">{esc(m['cta_hint'])}</text>

  <rect x="2" y="{fy}" width="{W - 4}" height="{fh}" fill="none" stroke="{t['border']}" stroke-width="2.2"/>
</svg>
"""


def render_right_03_gear_svg(mode: str, cfg: dict[str, Any]) -> str:
    """Right Panel 03: 常用武器 & 找到我 (Stack + Contact)."""
    t = THEMES[mode]
    g = cfg["gear"]
    c = cfg["contact"]
    focus = (g.get("focus_lines") or []) + ["", "", ""]
    W, H = 460, 198
    fy, fh = 2, 190
    split_x = 224
    pfx = f"r3-{mode}"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="Stack and Contact">
  <defs>{manga_tone_defs(t, pfx)}</defs>

  <rect x="2" y="{fy}" width="{W - 4}" height="{fh}" fill="{t['panel_bg']}"/>

  <rect x="2" y="{fy}" width="110" height="25" fill="{t['subtle_bg']}" stroke="{t['border']}" stroke-width="1.5"/>
  <text x="15" y="{fy + 16.5}" font-family="{FONT_SANS}" font-size="11.2" font-weight="700" fill="{t['ink']}">{esc(g['badge'])}</text>
  <text x="72" y="{fy + 16}" font-family="{FONT_MONO}" font-size="8.8" fill="{t['muted']}">{esc(g['badge_en'])}</text>

  <rect x="18" y="{fy + 42}" width="60" height="28" fill="{t['tag_bg']}"/>
  <text x="48" y="{fy + 60.5}" text-anchor="middle" font-family="{FONT_MONO}" font-size="13.5" font-weight="700" fill="{t['tag_fg']}">{esc(g['primary_lang'])}</text>

  <rect x="88" y="{fy + 42}" width="82" height="28" fill="none" stroke="{t['ink']}" stroke-width="1.8"/>
  <text x="129" y="{fy + 60.5}" text-anchor="middle" font-family="{FONT_MONO}" font-size="13.5" font-weight="700" fill="{t['ink']}">{esc(g['secondary_lang'])}</text>

  <text x="18" y="{fy + 98}" font-family="{FONT_SANS}" font-size="11.2" font-weight="600" fill="{t['muted']}">{esc(g['focus_label'])}</text>
  <line x1="18" y1="{fy + 106}" x2="{split_x - 18}" y2="{fy + 106}" stroke="{t['rule']}" stroke-width="0.9"/>
  <text x="18" y="{fy + 127}" font-family="{FONT_SANS}" font-size="11.8" fill="{t['ink']}">{esc(focus[0])}</text>
  <text x="18" y="{fy + 149}" font-family="{FONT_SANS}" font-size="11.8" fill="{t['ink_soft']}">{esc(focus[1])}</text>
  <text x="18" y="{fy + 171}" font-family="{FONT_SANS}" font-size="11.8" fill="{t['ink_soft']}">{esc(focus[2])}</text>

  <line x1="{split_x}" y1="{fy}" x2="{split_x}" y2="{fy + fh}" stroke="{t['border']}" stroke-width="1.8"/>

  <rect x="{split_x}" y="{fy}" width="114" height="25" fill="{t['subtle_bg']}" stroke="{t['border']}" stroke-width="1.5"/>
  <text x="{split_x + 13}" y="{fy + 16.5}" font-family="{FONT_SANS}" font-size="11.2" font-weight="700" fill="{t['ink']}">{esc(c['badge'])}</text>
  <text x="{split_x + 56}" y="{fy + 16}" font-family="{FONT_MONO}" font-size="8.6" fill="{t['muted']}">{esc(c['badge_en'])}</text>

  <rect x="{W - 12}" y="{fy}" width="10" height="{fh}" fill="url(#{pfx}-dots)"/>

  <text x="{split_x + 18}" y="{fy + 49}" font-family="{FONT_MONO}" font-size="8.8" letter-spacing="0.8" fill="{t['muted']}">EMAIL</text>
  <text x="{split_x + 18}" y="{fy + 66}" font-family="{FONT_MONO}" font-size="11.6" font-weight="700" fill="{t['ink']}">{esc(c['email'])}</text>

  <line x1="{split_x + 18}" y1="{fy + 77}" x2="{W - 24}" y2="{fy + 77}" stroke="{t['rule']}" stroke-width="0.8"/>

  <text x="{split_x + 18}" y="{fy + 96}" font-family="{FONT_MONO}" font-size="8.8" letter-spacing="0.8" fill="{t['muted']}">GITHUB</text>
  <text x="{split_x + 18}" y="{fy + 112}" font-family="{FONT_MONO}" font-size="11.2" fill="{t['ink_soft']}">{esc(c['github'])}</text>

  <line x1="{split_x + 18}" y1="{fy + 123}" x2="{W - 24}" y2="{fy + 123}" stroke="{t['rule']}" stroke-width="0.8"/>

  <text x="{split_x + 18}" y="{fy + 141}" font-family="{FONT_MONO}" font-size="8.8" letter-spacing="0.8" fill="{t['muted']}">OPEN TO</text>
  <text x="{split_x + 18}" y="{fy + 158}" font-family="{FONT_SANS}" font-size="11.4" fill="{t['ink_soft']}">{esc(c['open_to'])}</text>

  <text x="{W - 22}" y="{fy + 178}" text-anchor="end" font-family="{FONT_SANS}" font-size="9.6" fill="{t['muted']}">{esc(c['cta_hint'])}</text>

  <rect x="2" y="{fy}" width="{W - 4}" height="{fh}" fill="none" stroke="{t['border']}" stroke-width="2.2"/>
</svg>
"""


def _build_contribution_weeks(stats: dict[str, Any]) -> list[list[tuple[datetime.date, int] | None]]:
    """Expand compact start_date + levels string into GitHub's Sunday-start week columns."""
    start_str = stats.get("start_date")
    levels = stats.get("levels", "")
    if not start_str or not levels:
        return []
    start_date = datetime.date.fromisoformat(start_str)
    weeks: list[list[tuple[datetime.date, int] | None]] = []
    cur_week: list[tuple[datetime.date, int] | None] = [None] * 7
    for idx, ch in enumerate(levels):
        day = start_date + datetime.timedelta(days=idx)
        row = (day.weekday() + 1) % 7  # Sunday = 0 .. Saturday = 6
        if idx > 0 and row == 0:
            weeks.append(cur_week)
            cur_week = [None] * 7
        cur_week[row] = (day, max(0, min(4, int(ch))))
    if any(cell is not None for cell in cur_week):
        weeks.append(cur_week)
    return weeks


def render_stats_strip_svg(mode: str, cfg: dict[str, Any], stats: dict[str, Any]) -> str:
    """Right Panel 04: Clickable manga-framed GitHub yearly contribution heatmap panel (screentone ink style)."""
    t = THEMES[mode]
    a = cfg["activity"]
    cs = CONTRIB_MANGA_STYLES[mode]
    W, H = 460, 122
    fy, fh = 2, 110
    pfx = f"st-{mode}"

    total_c = f"{int(stats.get('total_contributions', 0)):,}"
    total_label = a.get("total_label", "次贡献")
    sync_note = a.get("sync_note", "每 6 小时自动同步")

    # 5-level manga screentone & ink fills: paper -> halftone dots -> diagonal hatch -> charcoal -> solid ink
    level_fills = [
        cs["lv0"],
        f"url(#{pfx}-lv1)",
        f"url(#{pfx}-lv2)",
        cs["lv3"],
        cs["lv4"],
    ]
    screentone_defs = f"""
    <pattern id="{pfx}-lv1" width="3" height="3" patternUnits="userSpaceOnUse">
      <rect width="3" height="3" fill="{cs['lv1_bg']}"/>
      <circle cx="1.5" cy="1.5" r="0.72" fill="{cs['lv1_ink']}"/>
    </pattern>
    <pattern id="{pfx}-lv2" width="3.5" height="3.5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect width="3.5" height="3.5" fill="{cs['lv2_bg']}"/>
      <line x1="0" y1="0" x2="0" y2="3.5" stroke="{cs['lv2_ink']}" stroke-width="1.05"/>
    </pattern>"""

    weeks = _build_contribution_weeks(stats)
    num_weeks = max(len(weeks), 1)
    grid_x0 = 38.0
    grid_x1 = 444.0
    pitch_x = (grid_x1 - grid_x0) / num_weeks
    cell_gap = 1.65
    cell_size = min(6.0, pitch_x - cell_gap)
    pitch_y = 7.45
    grid_y0 = float(fy + 43)

    # Month labels aligned to the first week containing a new month (matching GitHub's header spacing)
    month_nodes: list[str] = []
    last_month = None
    last_label_col = -10
    for col, week in enumerate(weeks):
        first_day = next((item[0] for item in week if item is not None), None)
        if first_day is None:
            continue
        if first_day.month != last_month:
            if col - last_label_col >= 3 and col <= num_weeks - 2:
                mx = grid_x0 + col * pitch_x
                month_nodes.append(
                    f'  <text x="{mx:.1f}" y="{fy + 38.5:.1f}" font-family="{FONT_MONO}" '
                    f'font-size="7.8" fill="{t["muted"]}">{MONTH_ABBR[first_day.month]}</text>'
                )
                last_label_col = col
            last_month = first_day.month

    # Weekday labels (Mon / Wed / Fri)
    weekday_nodes = []
    for row_idx, label in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        wy = grid_y0 + row_idx * pitch_y + cell_size - 0.6
        weekday_nodes.append(
            f'  <text x="14" y="{wy:.1f}" font-family="{FONT_MONO}" font-size="7.4" fill="{t["muted"]}">{label}</text>'
        )

    # Heatmap cells (sharp manga-cut 0.5px corner radius)
    rect_nodes: list[str] = []
    for col, week in enumerate(weeks):
        cx = grid_x0 + col * pitch_x
        for row, item in enumerate(week):
            if item is None:
                continue
            _, lv = item
            cy = grid_y0 + row * pitch_y
            stroke = cs["lv0_stroke"] if lv == 0 else cs["cell_stroke"]
            rect_nodes.append(
                f'  <rect x="{cx:.1f}" y="{cy:.1f}" width="{cell_size:.1f}" height="{cell_size:.1f}" '
                f'rx="0.5" fill="{level_fills[lv]}" stroke="{stroke}" stroke-width="0.45"/>'
            )

    # Bottom Less [0..4] More legend
    legend_y = fy + 99.0
    legend_box = 5.6
    legend_step = 7.4
    legend_start_x = 381.0
    legend_rects = [
        f'  <rect x="{legend_start_x + i * legend_step:.1f}" y="{legend_y:.1f}" width="{legend_box:.1f}" '
        f'height="{legend_box:.1f}" rx="0.5" fill="{level_fills[i]}" stroke="{cs["lv0_stroke"] if i == 0 else cs["cell_stroke"]}" stroke-width="0.45"/>'
        for i in range(5)
    ]

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-label="GitHub Yearly Contributions: {total_c}">
  <defs>{manga_tone_defs(t, pfx)}{screentone_defs}</defs>

  <rect x="2" y="{fy}" width="{W - 4}" height="{fh}" fill="{t['panel_bg']}"/>

  <rect x="2" y="{fy}" width="122" height="25" fill="{t['subtle_bg']}" stroke="{t['border']}" stroke-width="1.5"/>
  <text x="15" y="{fy + 16.5}" font-family="{FONT_SANS}" font-size="11.2" font-weight="700" fill="{t['ink']}">{esc(a['badge'])}</text>
  <text x="84" y="{fy + 16}" font-family="{FONT_MONO}" font-size="8.8" fill="{t['muted']}">{esc(a['badge_en'])}</text>

  <text x="135" y="{fy + 17.5}" font-family="{FONT_SANS}" font-size="13.5" font-weight="800" fill="{t['ink']}">{total_c}<tspan font-size="10" font-weight="500" fill="{t['muted']}"> {esc(total_label)}</tspan></text>
  <text x="{W - 16}" y="{fy + 16.5}" text-anchor="end" font-family="{FONT_SANS}" font-size="10" fill="{t['muted']}">{esc(a['link_hint'])}</text>

{chr(10).join(month_nodes)}
{chr(10).join(weekday_nodes)}
{chr(10).join(rect_nodes)}

  <text x="{grid_x0:.0f}" y="{fy + 104.2:.1f}" font-family="{FONT_SANS}" font-size="7.8" fill="{t['muted']}">{esc(sync_note)}</text>
  <text x="{legend_start_x - 5:.1f}" y="{fy + 104.2:.1f}" text-anchor="end" font-family="{FONT_MONO}" font-size="7.2" fill="{t['muted']}">Less</text>
{chr(10).join(legend_rects)}
  <text x="{legend_start_x + 5 * legend_step + 2:.1f}" y="{fy + 104.2:.1f}" font-family="{FONT_MONO}" font-size="7.2" fill="{t['muted']}">More</text>

  <rect x="2" y="{fy}" width="{W - 4}" height="{fh}" fill="none" stroke="{t['border']}" stroke-width="2.2"/>
</svg>
"""


def find_chrome() -> str | None:
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        shutil.which("google-chrome"),
        shutil.which("google-chrome-stable"),
        shutil.which("chromium"),
        shutil.which("chromium-browser"),
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


def export_manga_png_from_svg(svg_path: Path, png_path: Path, w: int, h: int) -> None:
    """Rasterize SVG to crisp 2x Retina PNG across macOS and Ubuntu GitHub Actions."""
    chrome = find_chrome()
    if not chrome:
        raise RuntimeError("No Chrome/Chromium binary found to rasterize manga PNG.")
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
                "--no-sandbox",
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
        from PIL import Image

        img = Image.open(png_path).convert("L")
        img.save(png_path, format="PNG", optimize=True)
    finally:
        wrapper.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render Goodbye, Eri two-page manga GitHub profile (v7).")
    parser.add_argument("--live", action="store_true", help="Fetch live stats from GitHub GraphQL API.")
    parser.add_argument("--stats-only", action="store_true", help="Only re-render the dynamic stats strip SVG.")
    parser.add_argument("--check-left", action="store_true", help="Exit 0 if left manga needs rebuild, else 1.")
    parser.add_argument("--force-left", action="store_true", help="Force re-rendering left manga PNG/SVG.")
    parser.add_argument("--user", default=None, help="Override GitHub username.")
    args = parser.parse_args()

    cfg = load_config()
    login = args.user or os.environ.get("GITHUB_USER") or cfg["user"]
    raw_page = RAW_DIR / "original-page.jpg"

    current_left_hash = compute_left_hash(cfg, raw_page)
    prev_left_hash = LEFT_HASH_PATH.read_text(encoding="utf-8").strip() if LEFT_HASH_PATH.exists() else ""
    left_changed = args.force_left or (current_left_hash != prev_left_hash) or not (ASSETS_DIR / "manga-4panel-light.png").exists()

    if args.check_left:
        print("changed" if left_changed else "unchanged")
        return 0 if left_changed else 1

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    stats = load_stats(live=args.live, login=login)

    for mode in ("light", "dark"):
        (ASSETS_DIR / f"stats-strip-{mode}.svg").write_text(
            render_stats_strip_svg(mode, cfg, stats), encoding="utf-8"
        )

    if not args.stats_only:
        for mode in ("light", "dark"):
            (ASSETS_DIR / f"right-01-profile-{mode}.svg").write_text(
                render_right_01_profile_svg(mode, cfg), encoding="utf-8"
            )
            (ASSETS_DIR / f"right-02-eri-{mode}.svg").write_text(
                render_right_02_eri_svg(mode, cfg), encoding="utf-8"
            )
            (ASSETS_DIR / f"right-03-gear-{mode}.svg").write_text(
                render_right_03_gear_svg(mode, cfg), encoding="utf-8"
            )

        if left_changed and raw_page.exists():
            img_uri, w, h = prepare_cleaned_original_data_uri(raw_page)
            for mode in ("light", "dark"):
                svg_path = ASSETS_DIR / f"manga-4panel-{mode}.svg"
                svg_path.write_text(
                    render_manga_4panel_svg(mode, cfg, img_uri, w, h), encoding="utf-8"
                )
                export_manga_png_from_svg(svg_path, ASSETS_DIR / f"manga-4panel-{mode}.png", w, h)
            LEFT_HASH_PATH.write_text(current_left_hash + "\n", encoding="utf-8")

    print("Rendered v7 two-page manga profile assets successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
