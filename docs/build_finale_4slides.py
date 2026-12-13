"""Build the 4-slide, 4-minute Finale pitch deck PDF.

    python docs/build_finale_4slides.py

Writes docs/wrongway-finale-4slides.pdf in the exact WRONGWAY design tokens.
"""

from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "docs"))

import build_deck as bd  # noqa: E402

OUT = ROOT / "docs" / "wrongway-finale-4slides.pdf"

HEAD = bd._style(14.5, 19, font=bd.SANSB, color=bd.INK)
CARD_BODY = bd._style(11.0, 15.8, color=bd.INK2)
STAT_BIG = bd._style(26, 30, font=bd.SANSB, color=bd.ACCENT)
TAG = bd._style(8.6, 12, font=bd.MONOB, color=bd.ACCENT2)


def card(c, x: float, top: float, w: float, h: float, fill=bd.SURFACE, accent_top: bool = False):
    c.setFillColor(fill)
    c.setStrokeColor(bd.LINE)
    c.setLineWidth(0.8)
    c.roundRect(x, top - h, w, h, 8, stroke=1, fill=1)
    if accent_top:
        c.setFillColor(bd.ACCENT)
        c.rect(x, top - 3.5, w, 3.5, stroke=0, fill=1)


def slide_1(deck: bd.Deck) -> None:
    y = deck.page("01 · Problem Statement", "Wrong-way driving kills — yet stays invisible")
    c = deck.c

    bd.para(
        c,
        "On Indian roads, wrong-way driving causes deadly head-on crashes and daily gridlock. "
        "Yet almost none of these incidents exist in any structured dataset because witnesses are "
        "<b>moving in traffic</b> — they cannot stop, unlock a phone, tap six dropdowns, and type a form.",
        bd.M,
        y - 16,
        bd.RIGHT - bd.M,
        bd.BODY_K,
    )

    col_w = (bd.RIGHT - bd.M - 32) / 3.0
    stats = [
        ("~5.5%", "Share of India road deaths", "MoRTH 2022-23: 9,094 & 9,432 deaths from wrong-side driving (#2 violation killer after overspeeding)."),
        ("23,795", "Crashes / 8,751 deaths (2025)", "High head-on fatality rate on flyover ramps, service lanes, and one-way highways."),
        ("0%", "Near-misses captured daily", "Witnesses feel helpless; vague social posts lack direction, timestamp, and independent proof."),
    ]
    top = 448.0
    for idx, (num, label, desc) in enumerate(stats):
        x = bd.M + idx * (col_w + 16)
        card(c, x, top, col_w, 178, fill=bd.SURFACE, accent_top=(idx == 0))
        bd.para(c, num, x + 18, top - 22, col_w - 36, STAT_BIG)
        bd.para(c, label, x + 18, top - 62, col_w - 36, HEAD)
        bd.para(c, desc, x + 18, top - 92, col_w - 36, CARD_BODY)

    card(c, bd.M, 236, bd.RIGHT - bd.M, 148, fill=bd.ACCENT_WASH)
    bd.para(c, "THE CORE GAP WE FIX", bd.M + 20, 218, 400, TAG)
    bd.para(
        c,
        "<b>Passengers, pedestrians, and stopped commuters</b> need a 5-second hands-free way to speak what "
        "they see — and turn that voice into corroborated, road-snapped evidence rather than lost noise.",
        bd.M + 20,
        192,
        bd.RIGHT - bd.M - 40,
        bd._style(13.2, 19.5, color=bd.INK),
    )


def slide_2(deck: bd.Deck) -> None:
    y = deck.page("02 · What I Built", "Voice-first PWA backed by real road math")
    c = deck.c

    bd.para(
        c,
        "WRONGWAY is not a speech-to-GPT wrapper. Voice is the capture layer — deterministic geometry, "
        "anti-spam rules, and cryptography run underneath.",
        bd.M,
        y - 16,
        bd.RIGHT - bd.M,
        bd.BODY_K,
    )

    items = [
        ("1 · VOICE CAPTURE (/report)", "Offline PWA + Copilot",
         "Installable PWA (root /sw.js, IndexedDB offline queue). 6 Indian languages + Hinglish, Groq Whisper fallback, "
         "TTS readback, 'submit'/'cancel' commands, and pan-India Nominatim geocoding."),
        ("2 · 2-PHONE TRUST (/history)", "Voice Corroboration",
         "New claims stay honestly 'unverified'. A second phone saying 'I saw this too' passes signed-device, "
         "150 m / 3 h, and distinct-wording checks to flip live to 'corroborated'."),
        ("3 · ROAD INTELLIGENCE (/dashboard)", "Ask Wrongway + Math",
         "Voice-queryable map with haversine DBSCAN (150 m, >= 2 reports), 26 pan-India corridors + 280 OSM "
         "oneway=yes ways, IST hour-lens, SSE updates, and printable Civic Briefs (/brief)."),
        ("4 · PREVENTION & INTEGRITY (/sensor)", "Rider Shield + HMAC",
         "Passive Rider Voice Shield speaks 500 m cautions (with labelled Simulation demo). 4-gate telemetry rejects "
         "+/-180 m GPS spikes. Out-of-DB HMAC-SHA256 ledger + 148 passing tests."),
    ]
    w = (bd.RIGHT - bd.M - 20) / 2.0
    h = 186.0
    for idx, (tag, title, body) in enumerate(items):
        row, col = divmod(idx, 2)
        x = bd.M + col * (w + 20)
        top = 486.0 - row * (h + 18)
        card(c, x, top, w, h, fill=bd.SURFACE, accent_top=(idx in (0, 3)))
        bd.para(c, tag, x + 18, top - 18, w - 36, TAG)
        bd.para(c, title, x + 18, top - 40, w - 36, HEAD)
        bd.para(c, body, x + 18, top - 70, w - 36, CARD_BODY)


def slide_3(deck: bd.Deck) -> None:
    y = deck.page("03 · What It Solves", "How WRONGWAY changes the user's experience")
    c = deck.c

    bd.para(
        c,
        "A civic safety product only survives if everyday commuters <b>feel an immediate difference</b> — "
        "from the moment they speak to the moment they ride back through that junction.",
        bd.M,
        y - 16,
        bd.RIGHT - bd.M,
        bd.BODY_K,
    )

    pillars = [
        ("FROM HELPLESSNESS", "5-Second Relief",
         "No typing, no 6-screen form, no plate-doxxing risk. A passenger, pedestrian, or stopped rider speaks "
         "naturally once, hears spoken confirmation, and moves on."),
        ("FROM BEING IGNORED", "Community Validation",
         "Witnesses see their report flip from 'unverified' to 'corroborated' when another rider confirms it, "
         "turning voice into a real red corridor and an authority Civic Brief."),
        ("FROM SURPRISE DANGER", "Protected Back on the Road",
         "Passive Rider Voice Shield turns the app into a fair trade: give 5 seconds of voice when you see danger, "
         "and hear calm spoken cautions before entering known wrong-way stretches."),
    ]
    col_w = (bd.RIGHT - bd.M - 32) / 3.0
    top = 472.0
    for idx, (tag, title, body) in enumerate(pillars):
        x = bd.M + idx * (col_w + 16)
        card(c, x, top, col_w, 252, fill=bd.SURFACE, accent_top=True)
        bd.para(c, tag, x + 18, top - 22, col_w - 36, TAG)
        bd.para(c, title, x + 18, top - 48, col_w - 36, HEAD)
        bd.para(c, body, x + 18, top - 82, col_w - 36, CARD_BODY)

    card(c, bd.M, 186, bd.RIGHT - bd.M, 100, fill=bd.SURFACE2)
    bd.para(c, "SAFETY BOUNDARY", bd.M + 20, 168, 300, TAG)
    bd.para(
        c,
        "Reporting is designed strictly for <b>passengers, pedestrians, and parked riders</b> — active two-wheeler "
        "riders only receive hands-free passive audio cautions.",
        bd.M + 20,
        142,
        bd.RIGHT - bd.M - 40,
        bd.BODY_K,
    )


def slide_4(deck: bd.Deck) -> None:
    y = deck.page("04 · Adoption & Limits", "Who uses it, who pays, and what we stay honest about")
    c = deck.c

    w = (bd.RIGHT - bd.M - 24) / 2.0
    top = 524.0
    h = 434.0

    # Left: Adoption & Market
    card(c, bd.M, top, w, h, fill=bd.SURFACE, accent_top=True)
    bd.para(c, "DISTRIBUTION & MARKET", bd.M + 20, top - 22, w - 40, TAG)
    bd.para(c, "How we reach real scale", bd.M + 20, top - 46, w - 40, HEAD)
    left_points = [
        "<b>1 · Daily Rider Seeding:</b> Start with concentrated Bengaluru delivery fleets and cab/auto drivers who cross the same high-risk corridors daily and benefit from Rider Shield warnings.",
        "<b>2 · Municipal Traffic Cells:</b> Export ranked corridors, IST peak windows, and printable Civic Briefs (/brief) so ward engineers place bollards and 6-9 PM patrols with evidence.",
        "<b>3 · Fleet, Dashcam & Map Layer:</b> License corroborated wrong-way & micro-hazard feeds to navigation apps, quick-commerce fleets, and connected dashcam platforms.",
    ]
    cy = top - 86
    for pt in left_points:
        used = bd.para(c, pt, bd.M + 20, cy, w - 40, CARD_BODY)
        cy -= used + 18

    # Right: Honest Engineering Limits
    rx = bd.M + w + 24
    card(c, rx, top, w, h, fill=bd.SURFACE2)
    bd.para(c, "RISKS & HONEST BOUNDARIES", rx + 20, top - 22, w - 40, TAG)
    bd.para(c, "Mitigated today vs. next pilot", rx + 20, top - 46, w - 40, HEAD)
    right_points = [
        "<b>Noisy halls / iOS Safari:</b> Automatic Groq Whisper fallback (/api/transcribe); offline reports queue in IndexedDB.",
        "<b>GPS drift & spam:</b> +/-180 m spikes suppressed on /sensor; independent device key + distinct wording required for corroboration.",
        "<b>Honest scope today:</b> 20 seeded sample rows, 280 OSM ways (topology proof, not all of India yet); HMAC detects DB edits, not witness truth; accident reduction needs a live city pilot.",
    ]
    cy = top - 86
    for pt in right_points:
        used = bd.para(c, pt, rx + 20, cy, w - 40, CARD_BODY)
        cy -= used + 18


def main() -> None:
    deck = bd.Deck(OUT)
    slide_1(deck)
    deck.c.showPage()
    slide_2(deck)
    deck.c.showPage()
    slide_3(deck)
    deck.c.showPage()
    slide_4(deck)
    deck.c.save()
    print(f"wrote {OUT} (4 slides)")


if __name__ == "__main__":
    main()
