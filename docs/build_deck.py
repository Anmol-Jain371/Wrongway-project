"""Build the WRONGWAY pitch deck PDF.

    py docs/build_deck.py

Writes docs/wrongway-pitch-deck.pdf — 16:9, 1280x720 pt, drawn with the same
tokens as app/static/css/style.css so the deck and the product look like one thing.

Every figure quoted from outside the project is cited on the slide it sits on.
Nothing here projects traffic we have not measured.

Layout grid, in points from the bottom-left of a 1280x720 page:
    top rule      716      masthead 687    eyebrow 658
    title baseline 600     content starts 572
    footer rule     48     footer text 34
"""

from __future__ import annotations

import pathlib
import sys

from reportlab.lib.colors import HexColor
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

ROOT = pathlib.Path(__file__).resolve().parent.parent
IMG = ROOT / "docs" / "img"
OUT = ROOT / "docs" / "wrongway-pitch-deck.pdf"

W, H = 1280.0, 720.0
M = 74.0
RIGHT = W - M

INK = HexColor("#15181b")
INK2 = HexColor("#454c53")
INK3 = HexColor("#6d7378")
PAPER = HexColor("#f7f5f1")
SURFACE = HexColor("#ffffff")
SURFACE2 = HexColor("#f1eee8")
LINE = HexColor("#e3dfd6")
LINE2 = HexColor("#c8c3b7")
ACCENT = HexColor("#df5a1f")
ACCENT2 = HexColor("#b6450f")
ACCENT_WASH = HexColor("#fdf0e9")


# ---------------------------------------------------------------- fonts
def _register() -> tuple[str, str, str, str]:
    """Arial and Consolas where present; Vera is the fallback glyph set."""
    win = pathlib.Path("C:/Windows/Fonts")
    from reportlab import rl_config

    fdir = pathlib.Path(rl_config.TTFSearchPath[0]) if rl_config.TTFSearchPath else win
    dejavu = pathlib.Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    base = dejavu if dejavu.exists() else fdir / "Vera.ttf"

    def pick(cands, name, fallback):
        for cand in cands:
            if cand.exists():
                pdfmetrics.registerFont(TTFont(name, str(cand)))
                return name
        pdfmetrics.registerFont(TTFont(name, str(fallback)))
        return name

    return (
        pick([win / "arial.ttf", win / "segoeui.ttf"], "Sans", base),
        pick([win / "arialbd.ttf", win / "segoeuib.ttf"], "SansB", fdir / "VeraBd.ttf"),
        pick([win / "consola.ttf"], "Mono", fdir / "Vera.ttf"),
        pick([win / "consolab.ttf"], "MonoB", fdir / "VeraBd.ttf"),
    )


SANS, SANSB, MONO, MONOB = _register()


def _style(size, leading, font=None, color=INK, align=0):
    return ParagraphStyle(
        "s", fontName=font or SANS, fontSize=size, leading=leading,
        textColor=color, alignment=align, splitLongWords=1,
    )


BODY = _style(11.6, 17, color=INK2)
BODY_K = _style(11.6, 17, color=INK)
SMALL = _style(9.7, 13.4, color=INK2)
TINY_MONO = _style(8.2, 11.6, font=MONO, color=INK3)


def para(c, text, x, y, width, style) -> float:
    """Draw wrapped text with its top edge at y. Returns the height used."""
    p = Paragraph(text, style)
    _, h = p.wrap(width, H)
    p.drawOn(c, x, y - h)
    return h


def rule(c, x1, y, x2, color=LINE, width=0.5):
    c.setStrokeColor(color)
    c.setLineWidth(width)
    c.line(x1, y, x2, y)


# ---------------------------------------------------------------- chrome
class Deck:
    def __init__(self, path: pathlib.Path):
        self.c = canvas.Canvas(str(path), pagesize=(W, H))
        self.c.setTitle("WRONGWAY — pitch deck")
        self.c.setAuthor("Anmol Jain")
        self.c.setSubject("Voice-first civic reporting for wrong-way driving, India")
        self.n = 0

    def page(self, eyebrow: str, title: str | None = None) -> float:
        c = self.c
        self.n += 1
        c.setFillColor(PAPER)
        c.rect(0, 0, W, H, stroke=0, fill=1)
        c.setFillColor(ACCENT)
        c.rect(0, H - 4, W, 4, stroke=0, fill=1)

        c.setFont(MONO, 8.6)
        c.setFillColor(INK3)
        c.drawString(M, 687, "W R O N G W A Y")
        c.drawRightString(RIGHT, 687, f"{self.n:02d}")
        c.setFillColor(ACCENT2)
        c.drawString(M, 658, eyebrow.upper())

        rule(c, M, 48, RIGHT, LINE, 0.6)
        c.setFont(MONO, 7.8)
        c.setFillColor(INK3)
        c.drawString(M, 34, "India · public infrastructure and civic services")
        c.drawRightString(RIGHT, 34, "Correctness over appearance. Evidence over claims.")

        if title:
            c.setFont(SANSB, 31)
            c.setFillColor(INK)
            c.drawString(M, 600, title)
            c.setStrokeColor(LINE2)
            c.setLineWidth(0.9)
            c.line(M, 572, M + 92, 572)
        return 572.0

    def save(self):
        self.c.save()


def band(c, x, y_top, y_bottom, fill=SURFACE2, stroke=LINE):
    c.setFillColor(fill)
    c.setStrokeColor(stroke)
    c.setLineWidth(0.6)
    c.rect(x, y_bottom, W - 2 * M if x == M else 0, y_top - y_bottom, stroke=1, fill=1)


def kpi(c, x, y_top, w, value, label, note=None, h=138):
    c.setFillColor(SURFACE)
    c.setStrokeColor(LINE)
    c.setLineWidth(0.6)
    c.rect(x, y_top - h, w, h, stroke=1, fill=1)
    c.setFillColor(ACCENT)
    c.rect(x, y_top - 3, w, 3, stroke=0, fill=1)
    c.setFont(SANSB, 29)
    c.setFillColor(INK)
    c.drawString(x + 15, y_top - 48, value)
    para(c, label, x + 15, y_top - 58, w - 30, _style(9.2, 12.2, color=INK2))
    if note:
        c.setFont(MONO, 8.0)
        c.setFillColor(INK3)
        c.drawString(x + 15, y_top - h + 13, note)


def rows(c, x, y_top, widths, headers, data, pad=13, size=10.5, lead=14.2, align="top", floor=112.0):
    """Draw an editorial table. align='center' balances it against the footer."""
    built = []
    total = 0.0
    for row in data:
        cells = []
        tallest = 0.0
        for i, (cell, wd) in enumerate(zip(row, widths)):
            st = _style(size, lead, font=SANSB if i == 0 else SANS, color=INK if i == 0 else INK2)
            p = Paragraph(cell, st)
            _, hh = p.wrap(wd - pad, H)
            cells.append((p, hh))
            tallest = max(tallest, hh)
        built.append((cells, tallest))
        total += tallest + 16
    total += 25

    if align == "center":
        y_top -= max(0.0, (y_top - floor - total) / 2)

    c.setFont(MONO, 8.2)
    c.setFillColor(INK3)
    xx = x
    for head, wd in zip(headers, widths):
        c.drawString(xx, y_top, head.upper())
        xx += wd
    y = y_top - 9
    rule(c, x, y, x + sum(widths), LINE2, 0.8)
    y -= 16
    for cells, tallest in built:
        xx = x
        for (p, hh), wd in zip(cells, widths):
            p.drawOn(c, xx, y - hh)
            xx += wd
        y -= tallest + 14
        rule(c, x, y + 8, x + sum(widths), LINE, 0.5)
        y -= 2
    return y


def image(c, name, x, y_top, w):
    ir = ImageReader(str(IMG / name))
    iw, ih = ir.getSize()
    h = w * ih / iw
    c.setFillColor(SURFACE)
    c.setStrokeColor(LINE)
    c.setLineWidth(0.7)
    c.rect(x - 1, y_top - h - 1, w + 2, h + 2, stroke=1, fill=1)
    c.drawImage(ir, x, y_top - h, width=w, height=h, mask=None)
    return h


# ================================================================ slides
def s01(d: Deck):
    c = d.c
    d.page("India · 2026")
    c.setFont(SANSB, 62)
    c.setFillColor(INK)
    c.drawString(M, 476, "WRONGWAY")
    c.setStrokeColor(ACCENT)
    c.setLineWidth(3)
    c.line(M, 452, M + 118, 452)
    para(
        c,
        "Voice-first civic reporting for wrong-way driving across India.<br/>"
        "Speak it, confirm it, and see where the same stretch keeps repeating.",
        M, 424, 600, _style(18.5, 26, color=INK2),
    )

    ih = image(c, "overview.png", 786, 600, 420)
    c.setFont(MONO, 7.8)
    c.setFillColor(INK3)
    c.drawRightString(RIGHT, 600 - ih - 16, "Overview · live figures from stored rows")

    c.setFont(MONO, 9.2)
    c.setFillColor(INK3)
    c.drawString(M, 150, "HTML · CSS · VANILLA JS  /  FASTAPI  /  SQLITE OR POSTGRES  /  LEAFLET + OSM  /  VOICE + EDGE")
    c.drawString(M, 134, "NO ACCOUNT · NO APP INSTALL · NO API KEYS · NO PAID SERVICES")
    c.setFillColor(ACCENT2)
    c.drawString(M, 106, "github.com/Anmol-Jain371/Wrongway-project")


def s02(d: Deck):
    c = d.c
    y = d.page("01 · The problem", "The record starts at the crash.")
    para(
        c,
        "Published road-accident statistics count what happened after the ambulance left. What a rider "
        "actually sees — the car reversing up a one-way, the near miss that did not become a crash — is "
        "recorded nowhere by stretch, by hour, or by anyone who was there. We could not find a public "
        "dataset of citizen-observed wrong-way events for Bengaluru at street level. That gap is the brief.",
        M, y - 6, 780, _style(15, 22, color=INK2),
    )

    rule(c, M, 470, RIGHT, LINE2, 0.8)
    gap_cols = [
        ("WHAT IS COUNTED", "Crashes, after the fact, by police station."),
        ("WHAT IS PATROLLED", "Violations an officer is standing there to see."),
        ("WHAT IS LOST", "The near miss. Not a crash, not an offence charge, not a row anywhere."),
    ]
    for i, (head, body) in enumerate(gap_cols):
        x = M + i * 366
        c.setFont(MONO, 8.2)
        c.setFillColor(ACCENT2)
        c.drawString(x, 448, head)
        para(c, body, x, 438, 330, SMALL)

    cards = [
        ("4,784", "road accidents recorded in Bengaluru city in 2024", "BTP · 2024"),
        ("893", "people killed on Bengaluru roads that year", "BTP · 2024"),
        ("22,530", "accidents in India in 2024 attributed to wrong-side driving and lane indiscipline", "MoRTH · 2024"),
        ("4.6%", "share of all 4,87,707 recorded Indian road accidents, derived", "derived"),
    ]
    for i, (val, label, note) in enumerate(cards):
        kpi(c, M + i * 289, 340, 268, val, label, note, h=140)

    c.setFont(MONO, 8.2)
    c.setFillColor(INK3)
    c.drawString(M, 118, "SOURCES: BENGALURU TRAFFIC POLICE ANNUAL ACCIDENT STATEMENT 2024 (4,784 ACCIDENTS, 893 KILLED).")
    c.drawString(M, 102, "MORTH, ROAD ACCIDENTS IN INDIA 2024, ACCIDENTS BY TRAFFIC-RULE VIOLATION. 4.6% = 22,530 / 4,87,707.")


def s03(d: Deck):
    c = d.c
    y = d.page("02 · Why the obvious version does not work", "Three reasons a form fails here.")
    items = [
        (
            "01",
            "The moment of report is the worst possible moment to type.",
            "A rider is moving, in traffic, often at night. Any product that opens with a text field has "
            "already lost the report. Answer: one button opens the microphone; the transcript is a draft "
            "the user can fix with a thumb.",
        ),
        (
            "02",
            "Free text does not join up between strangers.",
            "\u201cnear Marathahalli Bridge!\u201d and \u201cmarathahalli bridge\u201d are one stretch. "
            "Left as typed, two people describing the same danger never reinforce each other. Answer: place "
            "names are normalised, ranked and scored before anything is aggregated.",
        ),
        (
            "03",
            "One unverified report is easy to dismiss, and should be.",
            "A single anonymous claim is not evidence, and pretending otherwise is how civic tools lose "
            "credibility with the office they are trying to help. Answer: independence is modelled — a "
            "corroborating report needs a different browser token and different wording.",
        ),
    ]
    for num, head, body, cy in zip([i[0] for i in items], [i[1] for i in items], [i[2] for i in items], [552, 380, 208]):
        c.setFont(MONOB, 12.5)
        c.setFillColor(ACCENT)
        c.drawString(M, cy - 2, num)
        c.setFont(SANSB, 15.5)
        c.setFillColor(INK)
        c.drawString(M + 46, cy - 2, head)
        para(c, body, M + 46, cy - 14, 1020, BODY)
        if num != "03":
            rule(c, M, cy - 86, RIGHT, LINE, 0.5)

    c.setFont(MONO, 8.2)
    c.setFillColor(INK3)
    c.drawString(M, 124, "THE PRODUCT IS THE THREE ANSWERS ABOVE AND NOTHING ELSE. EVERY OTHER SCREEN EXISTS TO SERVE ONE OF THEM.")


def s04(d: Deck):
    c = d.c
    y = d.page("03 · The product", "A report in forty seconds. A brief an office can file.")
    para(
        c,
        "Four screens, one path: report (§ 1), traffic intelligence (§ 2), history (§ 3) and the civic "
        "brief (§ 4) — one stretch printed as a document whose every number can be recomputed from the "
        "report IDs underneath it.",
        M, y - 6, 1020, BODY,
    )
    w = 344
    ih = image(c, "report.png", M, 500, w)
    image(c, "dashboard.png", M + 368, 500, w)
    image(c, "brief.png", M + 736, 500, w)

    labels = [
        ("Report", "Record, review, confirm, saved. The mic is tested before it is trusted; a blocked device is a named error in under a second."),
        ("Traffic intelligence", "Every marker is a stored row. Ranked hotspot panels, an hour lens, and an \u201cI saw this too\u201d button on each one."),
        ("Civic brief", "Score arithmetic, a table of report IDs with IST timestamps, one suggested next step. Prints to a clean PDF."),
    ]
    top = 500 - ih - 10
    for i, (head, body) in enumerate(labels):
        x = M + i * 368
        c.setFont(MONO, 8.2)
        c.setFillColor(ACCENT2)
        c.drawString(x, top, head.upper())
        para(c, body, x, top - 10, w - 8, _style(9.7, 13.4, color=INK2))
    c.setFont(MONO, 8.2)
    c.setFillColor(INK3)
    c.drawString(M, 118, "HISTORY (§ 3) INCLUDES LIVE HMAC PROOF AUDIT; EDGE SENSOR (/sensor) ADDS 4-GATE KINEMATIC DETECTION.")


def s05(d: Deck):
    c = d.c
    y = d.page("04 · The mechanism", "How one voice becomes a filing.")
    stages = [
        ("Speak", "Web Speech API opens the device. Typed input is a first-class path, not an apology."),
        ("Read", "Keyword extraction: category, vehicles, place phrase. Saved as \u201crule_based\u201d."),
        ("Confirm", "Every field editable. Nothing is saved until the reporter agrees with it."),
        ("Cluster", "DBSCAN over haversine, eps 150 m, min 2. Accuracy-aware duplicate matching."),
        ("Corroborate", "Independent report within 3 h, same category, new wording, new browser."),
        ("File", "Ranked corridor \u2192 civic brief \u2192 PDF, report IDs under every figure."),
    ]
    bw, gap = 176.0, 13.0
    x = M
    top = 548
    for i, (head, body) in enumerate(stages):
        c.setFillColor(SURFACE)
        c.setStrokeColor(LINE)
        c.setLineWidth(0.7)
        c.rect(x, top - 112, bw, 112, stroke=1, fill=1)
        c.setFont(MONOB, 8.2)
        c.setFillColor(ACCENT)
        c.drawString(x + 13, top - 21, f"0{i + 1}")
        c.setFont(SANSB, 13.2)
        c.setFillColor(INK)
        c.drawString(x + 13, top - 43, head)
        para(c, body, x + 13, top - 54, bw - 26, _style(9.5, 13.2, color=INK2))
        if i < len(stages) - 1:
            ax = x + bw
            c.setStrokeColor(LINE2)
            c.setLineWidth(0.8)
            c.line(ax + 3, top - 74, ax + gap - 3, top - 74)
            c.line(ax + gap - 8, top - 77, ax + gap - 3, top - 74)
            c.line(ax + gap - 8, top - 71, ax + gap - 3, top - 74)
        x += bw + gap

    c.setFillColor(SURFACE2)
    c.setStrokeColor(LINE)
    c.setLineWidth(0.6)
    c.rect(M, 200, W - 2 * M, 156, stroke=1, fill=1)
    c.setFont(MONO, 8.2)
    c.setFillColor(ACCENT2)
    c.drawString(M + 20, 326, "THE ARITHMETIC, AS SHIPPED")
    lines = [
        "corridor   =  reports×10  +  weighted witnesses×6  +  night share×8  +  recency",
        "duplicate  =  same category, ≤60 min, ≥50% text similar, inside 300 m + (r₁+r₂)/2",
        "cluster    =  DBSCAN, haversine, eps 150 m, min_samples 2",
        "forecast   =  time-of-day share × confidence(reports/(reports+5)) × peakedness",
    ]
    c.setFont(MONO, 10.2)
    c.setFillColor(INK)
    for i, line in enumerate(lines):
        c.drawString(M + 20, 302 - i * 22, line)
    c.setFont(MONO, 8.2)
    c.setFillColor(INK3)
    c.drawString(M + 20, 214, "EVERY TERM IS A FUNCTION UNDER app/services. NONE OF IT IS LEARNED, AND THE SCREENS PRINT THE PARAMETERS THEY USE.")


def s06(d: Deck):
    c = d.c
    y = d.page("05 · What is actually built", "Claims we can point at.")
    cards = [
        ("145", "tests, passing, no network and no browser", "pytest"),
        ("26+280", "pan-India curated corridors + OSM one-ways", "app/services"),
        ("6", "Indian languages supported end to end in API & UI", "en kn hi ta te mr"),
        ("20", "labelled sample reports, never shown unlabelled", "is_sample = 1"),
    ]
    for i, (val, label, note) in enumerate(cards):
        kpi(c, M + (i % 2) * 300, 552 - (i // 2) * 128, 276, val, label, note, h=116)

    rows(
        c, 660, 560, [148, 300, 92],
        ["Layer", "Decision", "Cost"],
        [
            ("Speech", "Browser Web Speech + optional in-memory Whisper ASR", "free/opt"),
            ("Structure", "Rule-based extraction, labelled as such in every row", "free"),
            ("Storage", "SQLite default or Postgres via DATABASE_URL", "free"),
            ("Maps", "Leaflet, Esri light basemap, 280 OSM one-ways", "free"),
            ("Identity", "Server-signed device token, 12 votes an hour", "free"),
            ("Ledger", "Keyed HMAC-SHA256 hash chain + live tamper test", "free"),
            ("Edge", "4-gate GPS/compass kinematic replay on /sensor", "free"),
            ("Stage", "Live Judge QR, Live Pulse feed & source filtering", "free"),
        ],
        pad=11,
    )
    rule(c, M, 292, RIGHT, LINE2, 0.8)
    para(
        c,
        "The tests cover the create/read round trip and ID format, validation, duplicate rules across "
        "distance, category, time, similarity and GPS accuracy, corroboration independence, one witness "
        "vote per device, haversine and DBSCAN sanity, corridor normalisation and ranking, forecast "
        "confidence, the brief quoting real report IDs, IST hour bands, and extraction in six languages.",
        M, 276, 1060, BODY,
    )
    c.setFont(MONO, 8.2)
    c.setFillColor(INK3)
    c.drawString(M, 118, "RUN: docker compose up --build   ·   OR   py -m uvicorn app.main:app --host 127.0.0.1 --port 8000")
    c.drawString(M, 102, "HONEST NOTE: THE DOCKER PATH IS COMMITTED AND REVIEWED BUT WAS NOT EXECUTED ON THE MACHINE THIS WAS BUILT ON.")


def s07(d: Deck):
    c = d.c
    y = d.page("06 · Users", "Three people, one report.")
    heads = [("WHO", M), ("WHAT THEY GET", 400), ("HOW MANY THERE COULD BE", 890)]
    for head, x in heads:
        c.setFont(MONO, 8.2)
        c.setFillColor(INK3)
        c.drawString(x, 548, head)
    rule(c, M, 538, RIGHT, LINE2, 0.8)

    users = [
        (
            "The rider",
            "Commutes Marathahalli \u2194 Whitefield twice a day. Sees the same wrong-way move most evenings.",
            "No account, no install. Speaks in six Indian languages, checks the draft, submits. The reporting cost is under a minute, one hand, after stopping.",
            "Daily commuters across Indian metros (Delhi, Mumbai, Bengaluru, Hyderabad, Chennai, Pune); starting with pilot corridors.",
        ),
        (
            "The ward engineer",
            "Sits with the traffic police or a ward office, owns a handful of corridors, and is asked \u201cwhere?\u201d",
            "A ranked list of stretches with counts, hours and a printable brief carrying report IDs. The cost of acting is reading one page instead of commissioning a survey.",
            "Bengaluru's municipal ward engineering offices & ~50 traffic-police station beats; replicable across every Tier-1 Indian city.",
        ),
        (
            "The researcher or reporter",
            "Needs a number they can defend on air or in a filing.",
            "The same brief, with the arithmetic and the source rows visible, recomputable by hand. The cost of trusting it is an afternoon of arithmetic, not faith in a dashboard.",
            "Hundreds of civic-tech groups, RWAs, road-safety NGOs, and mobility journalists needing auditable street-level data.",
        ),
    ]
    for i, (who, context, gets, scale) in enumerate(users):
        cy = [510, 380, 250][i]
        c.setFont(SANSB, 15)
        c.setFillColor(INK)
        c.drawString(M, cy, who)
        para(c, context, M, cy - 12, 296, SMALL)
        para(c, gets, 400, cy - 12, 452, _style(10.2, 14.4, color=INK2))
        para(c, scale, 890, cy - 12, 316, _style(9.8, 13.8, color=INK2))
        if i < 2:
            rule(c, M, cy - 66, RIGHT, LINE, 0.5)

    c.setFont(MONO, 8.2)
    c.setFillColor(INK3)
    c.drawString(M, 118, "SECONDARY USERS: RESIDENT WELFARE ASSOCIATIONS, ROAD-SAFETY NGOS, AND CIVIC-TECH VOLUNTEERS WHO ALREADY RUN WARD GROUPS.")


def s08(d: Deck):
    c = d.c
    y = d.page("07 · Dependencies", "Everything it stands on, and what happens if it goes away.")
    rows(
        c, M, 552, [172, 300, 372, 170],
        ["Dependency", "What we use", "Why this and not the alternative", "If it fails"],
        [
            ("Python + FastAPI", "3.11+, Pydantic, 20+ REST endpoints",
             "One process, validation at the boundary, interactive /docs for free", "Any ASGI host"),
            ("SQLite / Postgres", "SQLite file default; Postgres via DATABASE_URL",
             "Zero-key local disk file by default; set DATABASE_URL for Neon/Supabase cloud persistence", "Fallback to /tmp SQLite"),
            ("Leaflet + OSM", "Esri Gray Canvas, 26 pan-India + 280 OSM ways",
             "No key, no billing, 0.01-deg spatial grid snapping; paid map adds no value", "Tiles degrade, markers stay"),
            ("Web Speech + ASR", "Browser Web Speech + optional /api/transcribe",
             "Zero-key browser capture first; optional in-memory Whisper fallback for iOS/noisy rooms", "Typed & audio playback"),
            ("Device token", "Server-signed w1.<id>.<hmac>, 12/hr",
             "Stops refresh/incognito inflation; per-IP minting throttled", "Counts stay per device"),
            ("Docker", "One image, seed on boot",
             "A reviewer should not have to read a setup guide to see the product", "Documented local path"),
        ],
        pad=16, align="center", floor=250.0,
    )

    rule(c, M, 246, RIGHT, LINE2, 0.8)
    cols = [
        ("NO KEY TO LEAK", "Nothing in the repository or the browser holds a credential."),
        ("NO BILL TO EXPLAIN", "No metered service sits between a citizen and a report."),
        ("NO VENDOR TO WAIT FOR", "The map, the speech and the database are all replaceable in a day."),
    ]
    for i, (head, body) in enumerate(cols):
        x = M + i * 366
        c.setFont(MONO, 8.2)
        c.setFillColor(ACCENT2)
        c.drawString(x, 224, head)
        para(c, body, x, 214, 330, SMALL)

    c.setFont(MONO, 8.2)
    c.setFillColor(INK3)
    c.drawString(M, 118, "NOT DEPENDENT ON: A PAID API · AN LLM KEY · A CLOUD ACCOUNT · AN APP STORE · A TRAFFIC-AUTHORITY INTEGRATION")


def s09(d: Deck):
    c = d.c
    y = d.page("08 · Limits", "What we refuse to claim.")
    claims = [
        ("Not verified incidents.", "Statuses are unverified, corroborated or possible_duplicate. No traffic authority is integrated, and no page implies one is."),
        ("Not an observation system.", "Hotspots summarise where citizens reported. Nothing here sees a vehicle that nobody reported."),
        ("Not a prediction on a new road.", "Forecast confidence is gated by report count, so a first report cannot produce a confident number."),
        ("A device is not a person.", "A server-signed token and a twelve-an-hour limit make a refresh, incognito or cleared storage worth nothing. Two browsers are still two devices, and there is no phone or identity check."),
        ("Not a trained model.", "Extraction is keyword matching and says so. Unusual phrasing falls back to \u201cother\u201d rather than inventing certainty."),
        ("Not multi-tenant.", "One SQLite file suits a prototype and a ward\u2019s worth of reports. It is not a city-scale service and we do not say it is."),
    ]
    for i, (head, body) in enumerate(claims):
        x = M + (i % 2) * 546
        cy = [552, 436, 320][i // 2]
        c.setFont(SANSB, 12.6)
        c.setFillColor(INK)
        c.drawString(x, cy, head)
        para(c, body, x, cy - 12, 500, _style(10, 14, color=INK2))

    c.setFont(MONO, 8.2)
    c.setFillColor(INK3)
    c.drawString(M, 118, "WHY THIS SLIDE EXISTS: A CIVIC TOOL THAT OVERSTATES ITS EVIDENCE IS WORSE THAN NO TOOL.")
    c.drawString(M, 102, "JUDGES SHOULD BE ABLE TO CATCH US IN AN OVERCLAIM. THIS IS THE LIST WE WOULD CATCH OURSELVES ON.")


def s10(d: Deck):
    c = d.c
    y = d.page("09 · Launch plan", "Sixteen weeks, one corridor at a time.")
    phases = [
        ("W0–2", "Pilot one stretch", "Marathahalli\u2013ORR, 50 reports recruited by hand through two ward groups and one resident association.", "Gate: 15 distinct non-sample reports from 10+ devices."),
        ("W3–6", "Make abuse expensive", "Server-issued device tokens, a per-device rate limit, and a moderator flag on repeated same-token votes.", "Gate: a repeat-vote attempt is blocked and logged in a test."),
        ("W7–10", "Hand it to an office", "Brief exported in the format a ward engineer already files; one walkthrough session, in person.", "Gate: one brief acknowledged in writing by an engineer."),
        ("W11–16", "Second corridor, Kannada first", "Kannada-first copy and prompts; share of language measured, not assumed.", "Gate: Kannada reports are a real share, not a token few."),
    ]
    bw, gap = 262.0, 34.0
    x = M
    for i, (wk, head, body, gate) in enumerate(phases):
        c.setFont(MONOB, 10)
        c.setFillColor(ACCENT)
        c.drawString(x, 552, wk)
        c.setStrokeColor(ACCENT)
        c.setLineWidth(2)
        c.line(x, 540, x + 40, 540)
        c.setFont(SANSB, 13.2)
        c.setFillColor(INK)
        c.drawString(x, 512, head)
        h = para(c, body, x, 498, bw, _style(9.8, 13.8, color=INK2))
        c.setFillColor(SURFACE2)
        c.setStrokeColor(LINE)
        c.setLineWidth(0.6)
        c.rect(x, 392, bw, 56, stroke=1, fill=1)
        para(c, gate, x + 12, 432, bw - 24, _style(9.2, 12.8, font=MONO, color=INK2))
        x += bw + gap

    rule(c, M, 366, RIGHT, LINE2, 0.8)
    c.setFont(MONO, 8.2)
    c.setFillColor(ACCENT2)
    c.drawString(M, 344, "IF IT IS FAILING, WE WILL KNOW BY")
    fails = [
        "fewer than ten devices in four weeks",
        "an engineer asks for a spreadsheet instead of the brief",
        "corroboration never fires outside the pilot corridor",
    ]
    for i, text in enumerate(fails):
        c.setFont(MONO, 9)
        c.setFillColor(INK3)
        c.drawString(M + i * 366, 324, f"0{i + 1}")
        para(c, text, M + i * 366 + 22, 326, 320, _style(9.8, 13.6, font=MONO, color=INK2))

    para(
        c,
        "Success is not downloads. It is: a stranger reports the same stretch twice in a month, and an "
        "engineer opens the brief without being asked to.",
        M, 232, 1020, _style(12.4, 17.6, color=INK),
    )


def s11(d: Deck):
    c = d.c
    y = d.page("10 · Risks", "What could genuinely go wrong.")
    rows(
        c, M, 552, [214, 402, 404],
        ["Risk", "Why it is real", "Mitigation already in the design"],
        [
            ("Nobody reports", "Civic reporting dies of indifference far more often than of competition",
             "Recruit by hand in one corridor; show the person their own report on the map immediately"),
            ("Brigading a stretch", "A group can inflate a count to move a patrol route",
             "Independent-token requirement for corroboration; confidence printed beside every cluster"),
            ("Reporter privacy", "A location and a timestamp can identify a person",
             "Browser token only; no account, no name, no email, nothing to leak"),
            ("Read as official", "A citizen map can be mistaken for an authority\u2019s record",
             "Status on every row, sample data labelled, limits repeated on the pages themselves"),
            ("One disk, no backup", "SQLite on a single machine is a single point of loss",
             "One-file copies and a documented backup step; Postgres is a configuration change, not a rewrite"),
            ("Language quality", "Kannada and Hindi recognition depends on the browser\u2019s service",
             "Transcript is always an editable draft; the typed path is equal, not a fallback screen"),
        ],
        pad=18, align="center", floor=150.0,
    )
    c.setFont(MONO, 8.2)
    c.setFillColor(INK3)
    c.drawString(M, 118, "THE UNCOMFORTABLE ONE IS FIRST: ADOPTION, NOT ENGINEERING, IS THE BINDING CONSTRAINT ON A CIVIC TOOL.")


def s12(d: Deck):
    c = d.c
    d.page("11 · What we would do with support")
    c.setFont(SANSB, 38)
    c.setFillColor(INK)
    c.drawString(M, 486, "Make the evidence")
    c.drawString(M, 442, "harder to dismiss.")
    c.setStrokeColor(ACCENT)
    c.setLineWidth(3)
    c.line(M, 418, M + 118, 418)

    items = [
        ("A moderation queue for contested clusters", "so a ward can reject a stretch in one click, and the rejection is as visible as the report."),
        ("An exported evidence bundle", "chain head, report IDs and accuracy radii in one file a reviewer can recompute."),
        ("Pan-India OSM street density", "expand 0.01-deg OSM oneway=yes extracts beyond Bengaluru to all Tier-1 metros."),
        ("A written hand-off with one ward", "the only test of this product that actually matters."),
    ]
    cy = 376
    for head, body in items:
        c.setFont(SANSB, 12.2)
        c.setFillColor(INK)
        c.drawString(M, cy, head)
        para(c, body, M, cy - 10, 560, _style(10, 14, color=INK2))
        cy -= 62

    bx, bw = 700, 506
    c.setFillColor(SURFACE)
    c.setStrokeColor(LINE)
    c.setLineWidth(0.7)
    c.rect(bx, 196, bw, 250, stroke=1, fill=1)

    c.setFont(MONO, 8.2)
    c.setFillColor(ACCENT2)
    c.drawString(bx + 22, 418, "REPOSITORY")
    c.setFont(SANSB, 12.4)
    c.setFillColor(INK)
    c.drawString(bx + 22, 396, "github.com/Anmol-Jain371/Wrongway-project")
    rule(c, bx + 22, 382, bx + bw - 22, LINE, 0.6)

    c.setFont(MONO, 8.2)
    c.setFillColor(ACCENT2)
    c.drawString(bx + 22, 362, "RUN")
    c.setFont(MONO, 9.4)
    c.setFillColor(INK2)
    c.drawString(bx + 22, 344, "docker compose up --build")
    c.drawString(bx + 22, 328, "py -m pytest -q         # 145 tests")
    rule(c, bx + 22, 314, bx + bw - 22, LINE, 0.6)

    c.setFont(MONO, 8.2)
    c.setFillColor(ACCENT2)
    c.drawString(bx + 22, 294, "DEMO")
    c.setFont(MONO, 9.4)
    c.setFillColor(INK2)
    c.drawString(bx + 22, 276, "3 min, one take, no cuts in the report flow")
    c.setFont(MONO, 8.2)
    c.setFillColor(INK3)
    c.drawString(bx + 22, 236, "ALL FIGURES ON THE PROBLEM SLIDE ARE CITED ON THAT SLIDE.")

    c.setFont(MONO, 8.6)
    c.setFillColor(INK3)
    c.drawString(M, 132, "WRONGWAY · INDIA · PUBLIC INFRASTRUCTURE AND CIVIC SERVICES THEME")
    c.setFillColor(ACCENT2)
    c.drawString(M, 112, "Correctness over appearance. Evidence over claims.")


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    d = Deck(OUT)
    for fn in (s01, s02, s03, s04, s05, s06, s07, s08, s09, s10, s11, s12):
        fn(d)
        d.c.showPage()
    d.save()
    size = OUT.stat().st_size
    print(f"wrote {OUT.relative_to(ROOT)}  pages={d.n}  {size / 1024:.0f} KB")
    if size > 10 * 1024 * 1024:
        print("ERROR: over the 10 MB submission limit", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
