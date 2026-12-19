#!/usr/bin/env python3
"""Build the profile's images from donegeon's art, in donegeon's own box style (dark theme).

    python3 Reo/tools/build.py            # with GITHUB_TOKEN: fetch GitHub stats into data/stats.json, then draw
    python3 Reo/tools/build.py            # without: draw from data/stats.json
    python3 Reo/tools/build.py --sample   # draw the stats boxes from made-up numbers (layout preview only)

The header and the cork board are Reo's pixel art, read from art/*.png and drawn as rects (no animation).
Box geometry follows donegeon's index.css (.tile-frame, .tile-band, .tile-button, .tile-body) at --u = 2px.
Stdlib only.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import random
import re
import struct
import sys
import urllib.request
import zlib
from html import escape
from pathlib import Path

LOGIN = "SvarogBurn"
ROOT = Path(__file__).resolve().parent.parent
DG = ROOT / "assets" / "donegeon"
ART = ROOT / "assets" / "art"
PNG = ROOT / "art"
DATA = ROOT / "data" / "stats.json"
OUT = ROOT / "assets"

# ------------------------------------------------------------------------------------------- content ---

INTRO = ["IT student passionate about data", "science, ML and everything adjacent."]

# Band colours by kind of project. Blue is the frame art's own.
RESEARCH, MOVEUS, PASSION = "#5B6EE1", "#DF7126", "#C8423B"

PROJECTS = [
    # file, repo, title on the band, description, band colour, donegeon icon
    ("mineralogy", "mineralogy-knowledge-graph", "Mineralogy knowledge graph",
     "OWL ontology of minerals, queried with SPARQL.", RESEARCH, "notes.svg"),
    ("case-closed", "case-closed-custom-dataset-analysis", "Case Closed dataset",
     "237 Case Closed episodes as a dataset and a graph.", RESEARCH, "spyglass.svg"),
    ("fake-news", "tf-idf-fake-news-detection", "Fake news detection",
     "Fake news detection with TF-IDF.", RESEARCH, "newspaper.svg"),
    ("moveus-recommender", "MoveUs-Recommender-v1", "MoveUs recommender",
     "Sports activity recommender, trained on synthetic data.", MOVEUS, "stats.svg"),
    ("moveus-data", "MoveUs-database-infrastructure", "MoveUs data",
     "Backend and data for the MoveUs app.", MOVEUS, "folder.svg"),
    ("donegeon", "donegeon", "donegeon",
     "Todo app with points, streaks and a dragon.", PASSION, "logo.svg"),
]

CARD_COLOR = "#7E3434"  # the character box's band, a dark red as on Reo's donegeon character
RIBBON = CARD_COLOR  # the section ribbons, the same dark red
PX = 6  # the art is shown at 6x, as donegeon's character sheet shows its characters
STORY = "What Remains of Trevor"
LAST_STOP = ("The Last Stop", "Arthur is leaving his small town for good. At the bus stop on a snowy Sunday morning "
             "he runs into the one person he never wanted to see again, and the bus is late.")
HEADER_CROP = (13, 0, 150, 90)  # art/dragon_laying_v2.png without its empty left columns
BOARD_CUTS = (47, 99)  # art/board_v2.png is cut here, between the notes and at the photo's left edge, one link per part
DONE_COLOR = "#AD61CB"  # donegeon's Done box (record tone)

# Exp, as in donegeon (one task done = 1 exp): 1 per contribution, plus a bonus per own public repo.
EXP_PER_REPO = 10
LANG_EXP_PER_REPO = 5  # a language: 1 per commit to a repo written in it, plus this per such repo

# ----------------------------------------------------------------------------------- donegeon colours ---
STONE = {100: "#f5f5f4", 200: "#e7e5e4", 300: "#d6d3d1", 400: "#a8a29e", 500: "#78716c", 700: "#44403c",
         800: "#292524", 900: "#1c1917", 950: "#0c0a09"}
INK = "#222034"
BAR, BAR_EDGE = "#fbf236", "#df7126"
BAND_BRIGHT, BAND_DARK = "#5B6EE1", "#3E4987"


def channels(hex_: str):
    return [int(hex_[i:i + 2], 16) for i in (1, 3, 5)]


def to_hex(ch) -> str:
    return "#" + "".join(f"{round(max(0, min(255, c))):02x}" for c in ch)


def darker(hex_: str) -> str:  # frameTones.ts: the band's second colour, two thirds as light
    return to_hex([c * 2 / 3 for c in channels(hex_)])


def mix(a: str, b: str, pct: float) -> str:  # color-mix(in srgb, a pct%, b)
    return to_hex([x * pct / 100 + y * (100 - pct) / 100 for x, y in zip(channels(a), channels(b))])


# ------------------------------------------------------------------------------------------- levels ---
# A port of donegeon's shared/levels.ts: Lv 1 -> 2 takes 5 exp, each level after 40% more (rounded).


def span_of(level: int) -> int:
    return round(5 * 1.4 ** (max(1, level) - 1))


def level_of(exp: int) -> tuple[int, int, int]:
    into, level = max(0, int(exp)), 1
    while into >= span_of(level):
        into -= span_of(level)
        level += 1
    return level, into, span_of(level)


# --------------------------------------------------------------------------------------------- data ---


def gql(token: str, query: str, **variables) -> dict:
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={"Authorization": f"bearer {token}", "User-Agent": "profile-card-builder"},
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        body = json.load(r)
    if body.get("errors"):
        raise SystemExit(f"GitHub API error: {body['errors']}")
    return body["data"]


def fetch(token: str) -> dict:
    user = gql(token, """query($login: String!) { user(login: $login) { id
                 contributionsCollection { contributionYears } } }""", login=LOGIN)["user"]
    days: dict[str, int] = {}
    for year in user["contributionsCollection"]["contributionYears"]:
        cal = gql(token, """query($login: String!, $from: DateTime!, $to: DateTime!) { user(login: $login) {
                     contributionsCollection(from: $from, to: $to) { contributionCalendar {
                       weeks { contributionDays { date contributionCount } } } } } }""",
                  login=LOGIN, **{"from": f"{year}-01-01T00:00:00Z", "to": f"{year}-12-31T23:59:59Z"})
        for w in cal["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]:
            for d in w["contributionDays"]:
                days[d["date"]] = d["contributionCount"]
    repos = gql(token, """query($login: String!, $id: ID!) { user(login: $login) {
                 repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) { nodes {
                   name primaryLanguage { name color }
                   defaultBranchRef { target { ... on Commit { history(author: {id: $id}) { totalCount } } } } } } } }""",
                login=LOGIN, id=user["id"])["user"]["repositories"]["nodes"]
    return {
        "login": LOGIN,
        "fetched": dt.date.today().isoformat(),
        "days": dict(sorted(days.items())),
        "repos": [{
            "name": r["name"],
            "language": (r["primaryLanguage"] or {}).get("name"),
            "color": (r["primaryLanguage"] or {}).get("color"),
            "commits": ((r["defaultBranchRef"] or {}).get("target") or {}).get("history", {}).get("totalCount", 0),
        } for r in repos],
    }


def sample() -> dict:
    rng = random.Random(4)
    today = dt.date.today()
    days = {(today - dt.timedelta(days=i)).isoformat(): (rng.choice([0, 1, 2, 3, 5, 8]) if rng.random() < 0.5 else 0)
            for i in range(700)}
    data = json.loads(DATA.read_text())
    for r in data["repos"]:
        r["commits"] = rng.randint(3, 90)
    return {**data, "fetched": today.isoformat(), "days": dict(sorted(days.items()))}


# ---------------------------------------------------------------------------------------------- svg ---

FONTS = {
    "pixel": ("Press Start 2P", DG / "fonts" / "press-start-2p-latin-400-normal.woff2"),
    "fancy": ("Jacquard 24", DG / "fonts" / "jacquard-24-latin-400-normal.woff2"),
}


def load(path: Path, recolor: dict | None = None) -> tuple[str, int, int]:
    """An SVG's inner markup and its own width and height (donegeon's and Aseprite's exports have no viewBox)."""
    src = path.read_text()
    for a, b in (recolor or {}).items():
        src = src.replace(a, b)
    head = re.search(r"<svg[^>]*>", src).group(0)
    w = int(re.search(r'width="(\d+)"', head).group(1))
    h = int(re.search(r'height="(\d+)"', head).group(1))
    return src[src.index(head) + len(head): src.rindex("</svg>")].strip(), w, h


class Svg:
    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        self.defs: dict[str, str] = {}
        self.body: list[str] = []
        self.fonts: set[str] = set()
        self.style = ""

    def art(self, path: Path, x, y, w, h, box=None, recolor=None, attrs=""):
        """Place an SVG file's art at x,y sized w,h; box picks part of it (in its own units)."""
        ident = "a" + re.sub(r"\W", "", path.stem) + "".join(re.sub(r"\W", "", v) for v in (recolor or {}).values())
        inner, sw, sh = load(path, recolor)
        self.defs.setdefault(ident, f'<g id="{ident}">{inner}</g>')
        vb = " ".join(map(str, box or (0, 0, sw, sh)))
        self.body.append(f'<svg x="{x}" y="{y}" width="{w}" height="{h}" viewBox="{vb}" preserveAspectRatio="none"{attrs}>'
                         f'<use href="#{ident}"/></svg>')

    def rect(self, x, y, w, h, fill, extra=""):
        if w > 0 and h > 0:
            self.body.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fill}"{extra}/>')

    def text(self, s, x, y, size=12, fill=STONE[100], anchor="start", font="pixel"):
        self.fonts.add(font)
        self.body.append(f'<text x="{x}" y="{y}" font-family="\'{FONTS[font][0]}\'" font-size="{size}" fill="{fill}" '
                         f'text-anchor="{anchor}">{escape(s)}</text>')

    def raw(self, s):
        self.body.append(s)

    def pixels(self, path: Path, x, y, scale, crop=None):
        """A PNG's pixels as rects, each run of one colour in a row as one rect; crop is (x0, y0, x1, y1) in its pixels."""
        w, h, px = read_png(path)
        x0, y0, x1, y1 = crop or (0, 0, w, h)
        out = []
        for j in range(y0, y1):
            i = x0
            while i < x1:
                c = px[j][i]
                k = i + 1
                while k < x1 and px[j][k] == c:
                    k += 1
                if c[3]:
                    op = "" if c[3] == 255 else f' fill-opacity="{c[3] / 255:.3f}"'
                    out.append(f'<rect x="{x + (i - x0) * scale}" y="{y + (j - y0) * scale}" width="{(k - i) * scale}" '
                               f'height="{scale}" fill="{to_hex(c[:3])}"{op}/>')
                i = k
        self.body.append("\n".join(out))

    def render(self, title: str, view=None) -> str:
        """view (x, y, w, h) cuts out part of the drawing."""
        vx, vy, vw, vh = view or (0, 0, self.w, self.h)
        body, fonts = self.body, self.fonts
        if view:  # keep only the rects and the text in view, and only the fonts that text uses
            def inside(line):
                m = re.match(r'<(rect|text) x="([\d.-]+)" y="([\d.-]+)"(?: width="([\d.]+)" height="([\d.]+)")?', line)
                if not m:
                    return True
                x, y = float(m.group(2)), float(m.group(3))
                if m.group(1) == "rect":
                    return x < vx + vw and x + float(m.group(4)) > vx and y < vy + vh and y + float(m.group(5)) > vy
                return vx - 400 < x < vx + vw and vy < y < vy + vh + 16
            body = ["\n".join(l for l in part.split("\n") if inside(l)) for part in self.body]
            fonts = {f for f in self.fonts if any(f"'{FONTS[f][0]}'" in part for part in body)}
        faces = "".join(
            f"@font-face{{font-family:'{FONTS[f][0]}';src:url(data:font/woff2;base64,"
            f"{base64.b64encode(FONTS[f][1].read_bytes()).decode()}) format('woff2')}}" for f in sorted(fonts))
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{vw}" height="{vh}" '
                f'viewBox="{vx} {vy} {vw} {vh}" shape-rendering="crispEdges" role="img" aria-label="{escape(title)}">\n'
                f"<title>{escape(title)}</title>\n"
                f"<style>{faces}text{{font-synthesis:none}}{self.style}</style>\n"
                f"<defs>{''.join(self.defs.values())}</defs>\n" + "\n".join(body) + "\n</svg>\n")


def read_png(path: Path) -> tuple[int, int, list[list[tuple]]]:
    """An 8-bit RGB or RGBA, non-interlaced PNG (as Aseprite exports them): width, height and rows of RGBA pixels."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path} is not a PNG"
    pos, idat = 8, b""
    while pos < len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if kind == b"IHDR":
            w, h, depth, ctype, _, _, interlace = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat += body
        pos += 12 + n
    assert depth == 8 and ctype in (2, 6) and not interlace, f"{path}: save it as 8-bit RGBA, not interlaced"
    bpp = 4 if ctype == 6 else 3
    raw, stride = zlib.decompress(idat), w * bpp
    prev, rows = bytearray(stride), []
    for j in range(h):
        f, line = raw[j * (stride + 1)], bytearray(raw[j * (stride + 1) + 1:(j + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b, c = prev[i], prev[i - bpp] if i >= bpp else 0
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        rows.append([tuple(line[i:i + bpp]) + ((255,) if bpp == 3 else ()) for i in range(0, stride, bpp)])
        prev = line
    return w, h, rows


def art_px(path: Path) -> tuple[int, int]:
    """An SVG's size in art pixels: donegeon draws its icons at 20, 21 or 140 units per pixel."""
    from math import gcd
    src = path.read_text()
    unit = 0
    for n in re.findall(r'(?:x|y|width|height)="(\d+)"', src.split(">", 2)[2]):
        unit = gcd(unit, int(n))
    _, w, h = load(path)
    return w // max(unit, 1), h // max(unit, 1)


def mono_width(s: str, size: int) -> int:  # Press Start 2P: every glyph is 1em wide
    return len(s) * size


def wrap(s: str, size: int, width: int) -> list[str]:
    lines, cur = [], ""
    for word in s.split():
        trial = f"{cur} {word}".strip()
        if mono_width(trial, size) <= width:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    return lines + [cur] if cur else lines


# ------------------------------------------------------------------------------------- donegeon box ---
U = 2


def box(g: Svg, x, y, w, h, color: str, title: str, buttons=("min", "x")) -> tuple[int, int, int]:
    """A donegeon tile: the 140x140 frame as a nine-slice, its band recoloured, the dark theme's fill,
    the title on the band and its buttons at the right. Returns the body's content x, y and width."""
    bw = (18 * U, 4 * U, 5 * U, 5 * U)  # border-width: the padding box, where the fill goes
    g.rect(x + bw[3], y + bw[0], w - bw[1] - bw[3], h - bw[0] - bw[2], STONE[900])
    recolor = {BAND_BRIGHT: color.upper(), BAND_DARK: darker(color).upper()} if color.upper() != BAND_BRIGHT else None
    iw = (18 * U, 4 * U, 52 * U, 89 * U)  # border-image-width
    sl = (18, 4, 52, 89)  # border-image-slice, in art pixels (140 units each)
    sx = [0, sl[3] * 140, (140 - sl[1]) * 140, 140 * 140]
    sy = [0, sl[0] * 140, (140 - sl[2]) * 140, 140 * 140]
    dx = [x, x + iw[3], x + w - iw[1], x + w]
    dy = [y, y + iw[0], y + h - iw[2], y + h]
    for i in range(3):
        for j in range(3):
            if (i, j) != (1, 1):
                g.art(DG / "border.svg", dx[j], dy[i], dx[j + 1] - dx[j], dy[i + 1] - dy[i],
                      (sx[j], sy[i], sx[j + 1] - sx[j], sy[i + 1] - sy[i]), recolor)
    # .tile-band: top -15u, left -2u, right -1u from the padding box, 12u tall, 2u padding and gap
    band_y = y + bw[0] - 15 * U
    g.text(title, x + bw[3] - 2 * U + 2 * U + U, band_y + 6 * U + 5, 12, "#fff")
    bx = x + w - bw[1] + U - 2 * U  # right end of the buttons
    for name in reversed(buttons):
        bx -= 7 * U
        g.art(DG / f"7x7{'minimize' if name == 'min' else 'x'}_blue_v1.svg", bx, band_y + 2 * U, 7 * U, 7 * U)
        bx -= 2 * U
    # .tile-body padding 3u 4u
    return x + bw[3] + 4 * U, y + bw[0] + 3 * U, w - bw[1] - bw[3] - 8 * U


def exp_bar(g: Svg, x, y, w, frac: float, color=BAR, edge=BAR_EDGE):
    """donegeon's .exp-bar: 3u tall, 0.5u padding on a stone-700 track, a 0.5u #222034 ring; the fill's bottom edge darker."""
    g.rect(x - 1, y - 1, w + 2, 3 * U + 2, INK)
    g.rect(x, y, w, 3 * U, STONE[700])
    fw = round((w - 2) * max(0.0, min(1.0, frac)))
    g.rect(x + 1, y + 1, fw, 3 * U - 2, color)
    g.rect(x + 1, y + 3 * U - 2, fw, 1, edge)


# ------------------------------------------------------------------------------------------- images ---


HEADER_W = (HEADER_CROP[2] - HEADER_CROP[0]) * PX
NAME_BASELINE = 330  # "Reo" just under the dragon (its belly ends at art row 43 above the name)
HEADER_CUT = 348  # cut just under "Reo"; the roses at the right end above it, so the row below is free for the icons
ROW_W = 616  # width of the lower part (the intro); the README floats the icons to its right
NAME_X = 28 * PX  # "Reo" and the intro start here, right of the hanging tail and vine
NAME_RED = "#803535"  # the dragon's main red


def banner() -> list[tuple[str, str]]:
    """The header: the dragon lying on its roses (art/dragon_laying_v2.png at 6x, no box, no animation), the name
    and the intro right under it. Drawn once, cut in two under the name: the top is the dragon and the name, the
    lower part (the intro and the hanging vine) is narrower, so the README can put the icons on the intro's line."""
    x0, y0, x1, y1 = HEADER_CROP
    H, cut = (y1 - y0) * PX, HEADER_CUT
    g = Svg(HEADER_W, H)
    g.pixels(PNG / "dragon_laying_v2.png", 0, 0, PX, HEADER_CROP)
    g.text("Reo", NAME_X, NAME_BASELINE, 96, NAME_RED, font="fancy")
    for i, line in enumerate(INTRO):
        g.text(line, NAME_X + 4, cut + 20 + i * 22, 12, STONE[500])
    return [(g.render("Reo. A red pixel dragon lies on a vine of roses.", (0, 0, HEADER_W, cut)), "profile-top"),
            (g.render(" ".join(INTRO), (0, cut, ROW_W, H - cut)), "profile-about")]


def board() -> list[tuple[str, str]]:
    """The cork board (art/board_v2.png at 6x): The Last Stop on the big note at the left, the other story's title
    on the red note next to the photo. Cut in three at BOARD_CUTS, so the README can link each part on its own."""
    path = PNG / "board_v2.png"
    w, h, _ = read_png(path)
    g = Svg(w * PX, h * PX)
    g.pixels(path, 0, 0, PX)
    # the big cream note, 40x32 art pixels at (6, 25)
    lx, ly, lw = 6 * PX, 25 * PX, 40 * PX
    ink = "#3F3F74"
    title, summary = LAST_STOP
    g.text(title, lx + 12, ly + 40, 30, ink, font="fancy")
    for i, line in enumerate(wrap(summary, 8, lw - 24)):
        g.text(line, lx + 12, ly + 62 + i * 14, 8, ink)
    # the red note, 20x18 art pixels at (77, 27)
    nx, ny, paper = 77 * PX, 27 * PX, "#FBF0DC"
    for i, line in enumerate(["What", "Remains", "of Trevor"]):
        g.text(line, nx + 8, ny + 30 + i * 26, 26, paper, font="fancy")
    g.text("a story", nx + 8, ny + 96, 8, paper)
    cuts = [0, *BOARD_CUTS, w]
    names = [("board-last-stop", f"A cork board with the sign Hobbies. On the big note: {title}. {summary}"),
             ("board-trevor", f"On the red note: {STORY}, a short story."),
             ("board-painting", "A photo of Reo's painting.")]
    return [(g.render(alt, (a * PX, 0, (b - a) * PX, h * PX)), name)
            for (name, alt), a, b in zip(names, cuts, cuts[1:])]


def section(label: str) -> tuple[str, str]:
    """The section title ribbon from the first version: in the character card's dark red, the words in the pixel font."""
    W, H = 830, 52
    g = Svg(W, H)
    g.rect(2, 4, W - 4, H - 8, INK)
    g.rect(0, 6, W, H - 12, INK)
    g.rect(2, 6, W - 4, H - 12, RIBBON)
    g.rect(4, 6, W - 8, 2, mix(RIBBON, "#ffffff", 75))
    g.rect(4, H - 8, W - 8, 2, darker(RIBBON))
    g.text(label, 22, 36, 16, "#0e0d1a")
    g.text(label, 20, 34, 16, STONE[100])
    return g.render(label), f"h-{label.split()[0].lower()}"


def project_box(file, title, desc, color, icon) -> tuple[str, str]:
    W, H = 406, 140
    g = Svg(W, H)
    cx, cy, cw = box(g, 0, 0, W, H, color, title)
    iw, ih = art_px(DG / icon)
    s = max(1, 48 // max(iw, ih))  # whole pixels only
    aw, ah = iw * s, ih * s
    g.art(DG / icon, cx + (50 - aw) // 2, cy + 4 + (50 - ah) // 2, aw, ah)
    tx = cx + 62
    for i, line in enumerate(wrap(desc, 12, cw - 62)[:4]):
        g.text(line, tx, cy + 22 + i * 20, 12, STONE[100])
    return g.render(f"{title}: {desc}"), f"box-{file}"


def week_grid(days: dict[str, int], today: dt.date, weeks: int):
    """donegeon's calendarWeeks: Monday-first columns, the newest week at the right, days after today empty."""
    monday = today - dt.timedelta(days=today.weekday())
    first = monday - dt.timedelta(weeks=weeks - 1)
    return [[(d.isoformat(), None if d > today else days.get(d.isoformat(), 0))
             for d in (first + dt.timedelta(days=w * 7 + k) for k in range(7))] for w in range(weeks)]


def character(stats: dict) -> tuple[str, str]:
    today = dt.date.fromisoformat(stats["fetched"])
    days, repos = stats["days"], stats["repos"]
    all_time = sum(days.values())
    this_year = sum(c for d, c in days.items() if d.startswith(str(today.year)))
    level, into, span = level_of(all_time + EXP_PER_REPO * len(repos))
    langs: dict[str, dict] = {}
    for r in repos:
        if r["language"]:
            lang = langs.setdefault(r["language"], {"color": r["color"] or "#8b8b8b", "exp": 0})
            lang["exp"] += r["commits"] + LANG_EXP_PER_REPO
    skills = sorted(langs.items(), key=lambda kv: -kv[1]["exp"])[:3]

    W = 830
    right_h = 64 + 34 + len(skills) * 48
    left_h = 224 + 8 + 40
    H = 42 + max(right_h, left_h) + 6 + 10
    g = Svg(W, H)
    cx, cy, cw = box(g, 0, 0, W, H, CARD_COLOR, stats["login"])

    # left: the stage with the dragon (cut to the stage, as donegeon's cover), the level and its exp bar
    lw = 76 * U
    g.rect(cx, cy, lw, 224, STONE[800])
    g.raw(f'<clipPath id="stage"><rect x="{cx}" y="{cy}" width="{lw}" height="224"/></clipPath><g clip-path="url(#stage)">')
    g.art(DG / "dragon.svg", cx + (lw - 192) // 2, cy + 8, 192, 312)  # 32x52 at 6x, cut to the stage
    g.raw("</g>")
    ly = cy + 224 + 8
    g.text(f"Lv. {level}", cx + lw // 2, ly + 12, 12, STONE[100], "middle")
    exp_bar(g, cx, ly + 18, lw, into / span)
    g.text(f"{into} / {span} exp", cx + lw, ly + 40, 10, STONE[500], "end")

    # right: numbers, then the languages as skills
    rx = cx + lw + 16
    rw = cx + cw - rx
    figures = [(this_year, f"done in {today.year}"), (all_time, "done all time"),
               (len(repos), "public repos"), (len(langs), "languages")]
    for i, (n, label) in enumerate(figures):
        fx = rx + (i % 2) * (rw // 2 + 8)
        fy = cy + 22 + (i // 2) * 30
        g.text(str(n), fx, fy, 20, STONE[100])
        g.text(label, fx + mono_width(str(n), 20) + 12, fy, 12, STONE[500])
    sep = cy + 64
    g.rect(rx, sep, rw, 2, STONE[700])
    g.text("Skills", rx, sep + 22, 12, STONE[500])
    for i, (name, lang) in enumerate(skills):
        y = sep + 34 + i * 48
        lv, l_into, l_span = level_of(lang["exp"])
        g.text(name, rx, y + 12, 12, STONE[100])
        g.text(f"Lv. {lv}", rx + rw, y + 12, 10, STONE[100], "end")
        exp_bar(g, rx, y + 20, rw, l_into / l_span, lang["color"], mix(lang["color"], "#000000", 66))
        g.text(f"{l_into} / {l_span} exp", rx + rw, y + 42, 10, STONE[500], "end")

    title = (f"{stats['login']}: level {level} ({into}/{span} exp). {this_year} contributions in {today.year}, "
             f"{all_time} all time, {len(repos)} public repos. Languages: "
             + ", ".join(f"{n} level {level_of(lang['exp'])[0]}" for n, lang in skills) + ".")
    return g.render(title), "card"


def contributions(stats: dict) -> tuple[str, str]:
    today = dt.date.fromisoformat(stats["fetched"])
    days = stats["days"]
    W, H = 830, 42 + 26 + 32 + 7 * 14 + 8 + 12 + 40 + 6 + 10
    g = Svg(W, H)
    cx, cy, cw = box(g, 0, 0, W, H, DONE_COLOR, "Contributions")

    last30 = sum(days.get((today - dt.timedelta(days=i)).isoformat(), 0) for i in range(30))
    this_year = sum(c for d, c in days.items() if d.startswith(str(today.year)))
    x = cx
    for label, value in ((str(today.year), this_year), ("Last 30 days", last30), ("All time", sum(days.values()))):
        lw, vw = mono_width(label, 14) + 16, mono_width(str(value), 14) + 16
        g.rect(x, cy, lw + vw + 1, 26, STONE[700])
        g.rect(x + 1, cy + 1, lw - 1, 24, STONE[800])
        g.rect(x + lw + 1, cy + 1, vw - 1, 24, STONE[900])
        g.text(label, x + 8, cy + 20, 14, STONE[100])
        g.text(str(value), x + lw + 9, cy + 20, 14, STONE[100])
        x += lw + vw + 1 + 8

    # the heatmap, in the Done box's colours (index.css: [data-chart] on the dark theme)
    track = STONE[800]
    heat = [track, mix(DONE_COLOR, track, 30), mix(DONE_COLOR, track, 62), DONE_COLOR, mix(DONE_COLOR, "#ffffff", 58)]
    weeks = week_grid(days, today, 53)
    nz = sorted(c for wk in weeks for _, c in wk if c)
    cap = 0 if not nz else nz[len(nz) - 1 if len(nz) < 10 else int((len(nz) - 1) * 0.9)]

    def lvl(c):  # lib/stats.ts heatLevel
        return 0 if not c or cap <= 0 else min(4, max(1, -(-c * 4 // cap)))

    cell, gap = 12, 2
    gx = cx + cw - len(weeks) * (cell + gap) + gap
    gy = cy + 26 + 16 + 16
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    for w, wk in enumerate(weeks):
        if w and wk[0][0][5:7] != weeks[w - 1][0][0][5:7]:
            g.text(months[int(wk[0][0][5:7]) - 1], gx + w * (cell + gap), gy - 4, 10, STONE[500])
        for k, (_, c) in enumerate(wk):
            if c is not None:
                g.rect(gx + w * (cell + gap), gy + k * (cell + gap), cell, cell, heat[lvl(c)])
    for k, name in enumerate(["M", "", "W", "", "F", "", "S"]):
        if name:
            g.text(name, cx, gy + k * (cell + gap) + 11, 10, STONE[500])
    ly = gy + 7 * (cell + gap) + 8
    lx = cx + cw - 5 * (cell + gap) - mono_width("More", 12) - 6
    g.text("Less", lx - 8, ly + 11, 12, STONE[500], "end")
    for k in range(5):
        g.rect(lx + k * (cell + gap), ly, cell, cell, heat[k])
    g.text("More", cx + cw, ly + 11, 12, STONE[500], "end")
    g.text("A square a day: commits, pull requests, issues and reviews.", cx, ly + 40, 12, STONE[500])
    return g.render(f"{this_year} contributions in {today.year}, {last30} in the last 30 days, "
                    f"{sum(days.values())} all time."), "contributions"


def main():
    if "--sample" in sys.argv:
        stats = sample()
    else:
        token = os.environ.get("GITHUB_TOKEN")
        if token:
            stats = fetch(token)
            DATA.parent.mkdir(exist_ok=True)
            DATA.write_text(json.dumps(stats, indent=1) + "\n")
        else:
            stats = json.loads(DATA.read_text())
    card = character(stats)
    images = [*banner(), section("Projects"), card, contributions(stats), *board()]
    images += [project_box(f, t, d, c, i) for f, _, t, d, c, i in PROJECTS]
    for svg, name in images:
        (OUT / f"{name}.svg").write_text(svg)
    print(f"wrote {len(images)} images; card: {card[0].split('<title>')[1].split('</title>')[0]}")


if __name__ == "__main__":
    main()
