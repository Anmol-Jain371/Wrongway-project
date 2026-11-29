# WRONGWAY

**Speak. Report. Identify. Improve.**

A multilingual, voice-first civic reporting platform for wrong-way driving incidents in India.
Built for the *Public infrastructure and civic services* theme.

One complete journey: **speak an incident → review what the system understood → confirm →
save the report → watch it feed the hotspot dashboard.**

---

## What actually works

| Capability | Status |
|---|---|
| Voice capture with the browser Web Speech API (English `en-IN`, Kannada `kn-IN`, Hindi `hi-IN`) | Works in Chrome / Edge. Quality depends on the browser's speech service. |
| Fallback chain for location and voice failures (manual pin, typed report) | Works, including a 10-second geolocation watchdog |
| Editable transcript, typed report fallback, retry | Works |
| Rule-based detection of category, vehicles and a location phrase | Works — **not** an LLM, see [Honest limitations](#honest-limitations) |
| GPS capture with an 8-second timeout, draggable map pin fallback | Works |
| Report saved to SQLite with a public ID (`WW-YYMMDD-XXXX`) | Works |
| Possible-duplicate flagging (never blocks or deletes a report) | Works |
| Hotspot clustering with DBSCAN over haversine distance | Works |
| Dashboard reading only saved reports (map, hotspots, hourly chart, categories) | Works |
| Report history with ID, time, location and status | Works |
| Docker Compose launch | Files provided, **not verified on the development laptop** (Docker was unavailable — see below) |
| Public hosted deployment | Not included; the app runs locally |
| Automatic vehicle recognition from video, police integration, challans | Deliberately not built |

---

## Quick start (local)

Requires Python 3.11+ (developed on 3.13).

```bash
pip install -r requirements.txt
py -m app.seed            # optional: load labelled sample data
py -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>.

On Windows the launcher is usually `py`; elsewhere use `python`.

**No API keys, accounts or external services are required.** The database file is created
automatically at `data/wrongway.db` (override with `WRONGWAY_DB`).

### Browser requirements

- **Chrome or Edge** for voice input (Web Speech API). Firefox and many mobile browsers do not
  expose it; the app detects this and offers a typed report instead.
- The microphone prompt must be accepted. If it is denied, the page explains how to re-enable it
  and keeps the typed path available.
- Speech recognition is usually a network service provided by the browser. Kannada and Hindi
  quality varies, and mixed-language speech may be transcribed imperfectly — which is exactly why
  every transcript is editable before submission.
- Map tiles come from OpenStreetMap over the network; an offline machine shows an empty map but
  the pin coordinates still work.

### Docker (provided, unverified)

```bash
docker compose up --build
```

Then open <http://localhost:8000>. The SQLite file lives in `./data`, mounted into the container,
so reports survive restarts.

> **Honesty note:** Docker was not installed on the development machine, so these files were
> written but never executed. They are a convenience for reviewers, not a tested claim.

---

## Screens

1. `/` — home: language choice, microphone entry point, report count, hotspot preview.
2. `/report` — the wizard: record → review/edit → confirm → saved, with the report ID.
3. `/dashboard` — traffic intelligence: Leaflet map, hotspot circles, reports by hour, categories.
4. `/history` — every report with ID, time, location and verification status.

---

## How the "intelligence" works

Nothing here is a trained model. The parameters are visible in code and on the dashboard footer.

**Reading the text** (`app/services/extract.py`)
A keyword table per language maps a transcript to one of five categories, a vehicle list and a
short location phrase. First matching category wins. The result is shown as an editable
suggestion, and every report stores `method = "rule_based"`.

**Possible duplicates** (`app/services/duplicate.py`)
Flagged when a new report is **≤ 300 m** from an existing one, has the **same category**, is
**within 60 minutes**, and the descriptions are **≥ 50 % similar** (`difflib`). The new report is
still saved, marked `possible_duplicate`, and linked to the earlier ID. Nothing is discarded.

**Hotspots** (`app/services/hotspot.py`)
Pure-Python DBSCAN over haversine distance with `eps = 150 m`, `min_samples = 2`. A single report
can never become a hotspot. Output includes centroid, radius, report count, category mix, first and
last seen, and the peak time band.

**Corroboration**
An independent report within 150 m and 3 hours marks both as `corroborated`. Independent means
different text — an identical repeat is flagged as a duplicate instead, because it may be the same
person or a copy.

**Time bands**
Morning 06–10, afternoon 10–16, evening 16–20, night 20–06.

---

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | Liveness |
| `POST` | `/api/extract` | Rule-based preview of a transcript |
| `POST` | `/api/reports` | Save a report; returns `public_id` and status |
| `GET` | `/api/reports?limit=&status=&category=` | List reports, newest first |
| `GET` | `/api/reports/{public_id}` | One report |
| `GET` | `/api/analytics/summary` | Counts by status, language, category |
| `GET` | `/api/analytics/hotspots?eps_m=&min_samples=` | Clusters |
| `GET` | `/api/analytics/by-hour` | 24 buckets and named time bands |

Interactive docs: <http://127.0.0.1:8000/docs>

Example:

```bash
curl -X POST http://127.0.0.1:8000/api/reports \
  -H "Content-Type: application/json" \
  -d '{"description":"Two bikes from the wrong side near the main junction","language":"en-IN","lat":12.9172,"lng":77.6229,"location_source":"gps"}'
```

---

## Tests

```bash
py -m pytest
```

32 tests cover: create/read round trip, ID format and uniqueness, validation (blank text, bad
coordinates, unknown language), ordering, duplicate rules (distance, category, time, similarity),
corroboration, haversine sanity, DBSCAN clustering and hotspot summaries, and extraction of
category, vehicles and location phrases for English, Kannada and Hindi samples.

---

## Repository layout

```
app/
  main.py            FastAPI app, page routes, static mount
  database.py        SQLite schema and connection helpers
  models.py          Pydantic validation
  seed.py            Loads labelled sample reports
  routes/
    reports.py       Create/list/get + extraction preview
    analytics.py     Summary, hotspots, by-hour
  services/
    extract.py       Keyword extraction (en / kn / hi)
    duplicate.py     Duplicate and corroboration rules
    hotspot.py       Haversine + DBSCAN + cluster summaries
    timeutil.py      Timestamps and time bands
  static/
    index.html report.html dashboard.html history.html
    css/style.css
    js/ common.js voice.js report.js dashboard.js history.js
data/
  sample_reports.json  Labelled demo data (is_sample = 1)
tests/
Dockerfile  docker-compose.yml  requirements.txt  .env.example
```

---

## Safety

Every page carries the same warning: report only after stopping safely, or let a passenger report.
The app never prompts anyone to interact with it while driving.

## Honest limitations

- **Voice depends on the browser.** Recognition availability and Kannada/Hindi accuracy vary by
  browser, OS and network. The product treats the transcript as a draft the user must confirm.
- **Extraction is keyword-based**, so unusual phrasing falls back to `other` and `unknown` vehicles.
  This is visible in the UI rather than hidden behind an "AI" label.
- **Citizen reports are not verified incidents.** Statuses are `unverified`, `corroborated`
  (independent repeat nearby) or `possible_duplicate`. No traffic authority is integrated.
- **Single-machine SQLite.** Fine for a prototype; not a multi-user service.
- **Hotspots are descriptive**, not predictive. They summarise where reports cluster, nothing more.
- Docker files exist but were not executed here (Docker was not installed).

## Sample data

`py -m app.seed` inserts 20 reports around Bengaluru with `is_sample = 1`. The UI labels them
**sample**, and the dashboard states how many reports are sample versus submitted through the app.
Reset with `py -m app.seed --reset`.
