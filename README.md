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
| Voice capture with the browser Web Speech API — English `en-IN`, Kannada `kn-IN`, Hindi `hi-IN`, Tamil `ta-IN`, Telugu `te-IN`, Marathi `mr-IN` | Works in Chrome / Edge. Quality depends on the browser's speech service. |
| Real microphone meter (getUserMedia + AnalyserNode) that moves with your voice | Works; proves the mic is live even when transcription fails |
| Fallback chain for location and voice failures (manual pin, typed report) | Works, including a 10-second geolocation watchdog and named microphone errors |
| "I saw this too" witness confirmation, one vote per browser | Works — a confirmed report stops being a single unverified claim |
| Danger corridors: ranked, named stretches ("Marathahalli Bridge", "Hebbal Flyover") | Works, transparent score printed in the UI |
| Risk clock: 24-hour incident dial with the busiest three-hour window | Works |
| Next-3-hours forecast per corridor, with a printed confidence number | Works — smoothed time-of-day baseline, **not** a trained model |
| Civic brief: a printable, sourced document for one corridor | Works — every count traceable to report IDs, with print/PDF styles |
| Trust-weighted witnesses (a repeat verifier counts for more) | Works — 1st confirmation 0.5, 3rd or later 1.0 |
| One-tap WhatsApp-ready alert text for a corridor | Works (clipboard) |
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
- The microphone prompt must be accepted. The page opens the microphone itself before asking for
  transcription, so a blocked or missing device produces a named message (denied, busy, no device)
  in under a second instead of a silent button. A live level meter shows whether audio is arriving,
  and "Type instead" is always on screen.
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
3. `/dashboard` — traffic intelligence: the map workspace first, then totals and a "right now" line, hotspot circles, **danger
   corridors**, **next-3-hours forecast**, **risk clock**, reports by hour, categories, and a witness
   button on every hotspot.
4. `/history` — every report with ID, time, location, verification status and witness count.
5. `/brief?label=…` — the printable civic brief for one corridor.

---

## How the "intelligence" works

Nothing here is a trained model. The parameters are visible in code and on the dashboard footer.

**Reading the text** (`app/services/extract.py`)
A keyword table per language maps a transcript to one of five categories, a vehicle list and a
short location phrase. First matching category wins. The result is shown as an editable
suggestion, and every report stores `method = "rule_based"`.

**Possible duplicates** (`app/services/duplicate.py`)
Flagged when a new report is close to an existing one, has the **same category**, is **within 60
minutes**, and the descriptions are **≥ 50 % similar** (`difflib`). The new report is still saved,
marked `possible_duplicate`, and linked to the earlier ID. Nothing is discarded.

"Close" is not a fixed number, because GPS accuracy is part of the measurement. The tolerance is
`300 m + (radius_a + radius_b) / 2`, where each radius is the reported accuracy clamped to 15–200 m
(unknown accuracy is treated as ordinary urban GPS). Two ±200 m fixes 390 m apart can be flagged;
two ±10 m fixes at the same distance cannot. Every match returns `tolerance_m` and a `confidence`
between 0 and 1, discounted by how imprecise the fixes were — a wide tolerance must not make a
sloppy pair look certain.

**Hotspots** (`app/services/hotspot.py`)
Pure-Python DBSCAN over haversine distance with `eps = 150 m`, `min_samples = 2`. A single report
can never become a hotspot. Output includes centroid, radius, report count, category mix, first and
last seen, and the peak time band.

**Corroboration**
An independent report nearby (150 m base tolerance, widened by the reported accuracy) and within 3
hours marks both as `corroborated`. Independent means three things, all enforced in code:
**same incident category** (a parking report cannot confirm a wrong-way report), **different
wording** (≥ 80 % text similarity is one voice, not two witnesses), and **a separate browser
token**. Each corroboration carries its `distance_m`, `tolerance_m` and `confidence`.

**Timezone**
Timestamps are stored in UTC and analysed in one configured reporting zone — IST by default
(`WRONGWAY_TZ_OFFSET_MINUTES=330`). Hour bands, the risk clock, by-hour counts and the `hour`
field of every report in `/api/analytics/map` all use that zone, so a 21:00 Bengaluru report is
"evening/night" for the server and at 21:00 for the dashboard. Analysing in UTC filed it under the
afternoon and put the browser 5h30m out of step.

**Witness confirmation** (`POST /api/reports/{id}/witness`)
A second citizen presses "I saw this too". Each browser carries a random token, stored in
`witness_votes` with a primary key on `(report, voter)`, so refreshing cannot inflate the count.
One witness moves a report from `unverified` to `corroborated` and adds to its corridor score.
This is the verification layer — no AI, no authority required, just neighbours agreeing.

**Danger corridors** (`app/services/corridor.py`)
Reports are grouped by their free-text place name after normalisation (`near Marathahalli Bridge!`
and `marathahalli bridge` are one road). The ranking formula is printed on the dashboard:
`score = reports×10 + witnesses×6 + night share×8 + recency`. Unlabelled reports are never ranked.

**Risk clock** (`GET /api/analytics/clock`)
24 hourly buckets from stored timestamps, plus the busiest three consecutive hours, wrapping past
midnight, and the night share (20:00–06:00).

**Forecast** (`app/services/forecast.py`)
A circularly smoothed share of past reports per hour of the day, scored forward over the next 1–6
hours. Confidence = `reports/(reports+5) × peakedness`, so one report can never present itself as
a prediction (its confidence stays under 0.2). Scores are normalised to a 0–100 index for display,
with raw values kept in the payload. The method string is returned with the data.

**Civic brief** (`GET /api/analytics/brief?label=…`)
One corridor as a document: the facts, the exact score arithmetic, a table of report IDs with
timestamps, and one suggested next step for a ward engineer. The page prints to a clean PDF. It is
the chain from a citizen's voice to something a municipal office can file.

**The map** (`GET /api/analytics/map`)
One call for the whole map view. It returns `reports` (id, lat, lng, category, status, description,
timestamp, vehicles), `hotspots` (the same clusters as `/hotspots`) and `bounds`, so a client can
place markers and fit the view without a second request. `status` and `category` narrow it.

```json
{
  "count": 22,
  "reports": [{"public_id": "WW-261127-FE0A", "lat": 13.0289, "lng": 77.5546,
               "category": "wrong_side_parking", "status": "corroborated", "created_at": "…"}],
  "hotspots": [{"lat": 12.917, "lng": 77.622, "count": 3, "radius_m": 96, "peak_band": "night"}],
  "bounds": {"min_lat": 12.86, "max_lat": 13.06, "min_lng": 77.44, "max_lng": 77.70}
}
```

### The map

The dashboard and the report screen open on a light street map, because the product is read as a
map of roads: road geometry and place names lead, and the map is a working instrument rather than
a decorated background. Satellite imagery is one switch away in the map console.

| Element | What it does |
|---|---|
| **Basemap** | OpenStreetMap, drawn with a light, low-saturation grade (`saturate(.42) contrast(.94) brightness(1.06)`) so markers and hotspot circles stay the strongest thing on screen. |
| **Satellite** | Optional, via the console switch: Esri World Imagery (Maxar/GeoEye/Earthstar) first, an Esri Clarity mirror second, the ESA **Copernicus Sentinel-2** cloudless 10 m mosaic third. Place names come from Esri's reference layer. |
| **Failover** | If an orbital provider returns no tiles (blocked network, outage), the client rotates to the next source and says so in the HUD. If every orbital source fails it falls back to the street map with the reason printed. |
| **Night grade** | A cold, pulled-down colour grade for satellite imagery only. On the street map the control is disabled rather than pretending to do something. |
| **Instrument HUD** | Which basemap and sensor is on screen, the **eye altitude** implied by the current zoom (`ground resolution × viewport height` through a 50° field of view), and the coordinate under the cursor. |
| **Risk bloom** | A hand-written canvas density layer (no heatmap plugin) that splats each report as a radial gradient above the imagery and under the markers. Redrawn on every view change. |
| **Hour lens** | A three-hour window slider. It dims every report outside the window, prints how many remain, and narrows the bloom to that window — the risk clock applied to geography. |
| **Patrol route** | The nearest-neighbour stop order drawn on the imagery as a dashed line with numbered stops, so the ranked list in the panel can be seen on the ground. |
| **Corridor focus** | Each ranked corridor has a **Map** button that flies to its centroid. |

Imagery is fetched straight from the tile services over HTTPS; no key, account or proxy is involved.
All providers publish their own attribution, which Leaflet renders on the map.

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
| `POST` | `/api/reports/{public_id}/witness` | Confirm a report you saw too (one per browser) |
| `GET` | `/api/analytics/corridors?limit=` | Ranked named stretches (trust-weighted) |
| `GET` | `/api/analytics/clock` | 24-hour dial plus busiest window |
| `GET` | `/api/analytics/forecast?horizon=` | Per-corridor risk over the next hours, with confidence |
| `GET` | `/api/analytics/brief?label=` | Printable civic brief with sourced report IDs |
| `GET` | `/api/analytics/map?status=&category=` | The map view: report coordinates, hotspot clusters and bounds in one call |
| `GET` | `/api/analytics/trends` | Per-corridor counts this week versus last week |
| `GET` | `/api/analytics/patrol-route?limit=` | Nearest-neighbour stop order over the worst corridors |
| `GET` | `/api/analytics/matrix` | Vehicle × category counts |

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

89 tests cover: create/read round trip, ID format and uniqueness, validation (blank text, bad
coordinates, unknown language), ordering, duplicate rules (distance, category, time, similarity,
accuracy tolerance), corroboration (same-category requirement, text-independence, confidence
ordering), witness confirmation (including the same device counting once), haversine sanity,
DBSCAN clustering and hotspot summaries, corridor normalisation and ranking, trust-weighted
witnesses, the forecast (full-day surface, low confidence on one report, ranks, shares), the civic
brief (real IDs quoted, 404 for unknown places), the risk clock peak window, reporting-zone hour
bands against UTC, landmark noise ("bus stop" is not a bus), and extraction of category, vehicles
and location phrases across English, Kannada, Hindi, Tamil, Telugu and Marathi.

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
    extract.py       Keyword extraction (en / kn / hi / ta / te / mr)
    duplicate.py     Duplicate and corroboration rules
    hotspot.py       Haversine + DBSCAN + cluster summaries
    corridor.py      Named-place grouping and corridor risk scores
    forecast.py      Time-of-day risk surface and confidence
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

## The four mechanisms that are ours

Written down here because they are the parts worth protecting and pitching.

1. **Corridor normalisation→ranking.** Free-text place names in six scripts are normalised to one
   comparable key, so two strangers describing one road become one ranked stretch. The score
   (`reports×10 + weighted witnesses×6 + night share×8 + recency`) is printed, not hidden.
2. **Trust-weighted corroboration.** Each browser carries one voting token; a token that has
   confirmed several different reports counts for more (0.5 → 0.75 → 1.0). One drive-by tap
   cannot carry the same weight as a repeat verifier, and a single report never becomes confirmed.
3. **Confidence-gated forecasting.** A circularly smoothed time-of-day share, scored forward, with
   `reports/(reports+5) × peakedness` as confidence. The gate is the point: thin evidence is
   structurally unable to present itself as a prediction.
4. **Provenance brief.** A one-corridor document whose every number can be recomputed from the
   report IDs printed in it, styled to print as a civic filing. Voice → triage → ranked road →
   filed document, with no unverifiable step in between.

> None of these is a trained model, and the README says so wherever they appear. If you file for
> a patent or a design registration, get a professional to check novelty and prior art — this list
> is an engineering record, not legal advice.

## Honest limitations

- **Voice depends on the browser.** Recognition availability and Kannada/Hindi accuracy vary by
  browser, OS and network. The product treats the transcript as a draft the user must confirm.
- **Extraction is keyword-based**, so unusual phrasing falls back to `other` and `unknown` vehicles.
  This is visible in the UI rather than hidden behind an "AI" label.
- **Citizen reports are not verified incidents.** Statuses are `unverified`, `corroborated`
  (independent repeat nearby) or `possible_duplicate`. No traffic authority is integrated.
- **Single-machine SQLite.** Fine for a prototype; not a multi-user service.
- **Hotspots are descriptive**, not predictive. They summarise where reports cluster.
- **The forecast is a time-of-day baseline**, not a traffic model. It learns only "this stretch had
  reports at these hours before". A new road, a diversion or a one-off event will not be anticipated,
  and confidence is deliberately low while a corridor has few reports.
- Docker files exist but were not executed here (Docker was not installed).

## Sample data

`py -m app.seed` inserts 20 reports around Bengaluru with `is_sample = 1`. The UI labels them
**sample**, and the dashboard states how many reports are sample versus submitted through the app.
Reset with `py -m app.seed --reset`.
