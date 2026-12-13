# WRONGWAY

**Voice-first civic reporting for wrong-way driving. Built for Bengaluru, designed for any Indian city.**

A rider sees a car coming the wrong way down a one-way stretch. They cannot type. They cannot
stop. Today that observation dies with them, and the road keeps its reputation for "accidents
happen here" instead of a record of where they actually happen.

WRONGWAY turns that moment into a report in about forty seconds: speak it in English, Kannada or
Hindi, check what the system understood, drop a pin, submit. Neighbouring reports at the same
stretch then become a hotspot that a ward engineer can act on, backed by report IDs rather than
a claim.

No account. No app install. No API keys. One command to run.

![Overview](docs/img/overview.png)

---

## What it does

- **Speech to structure.** A rule-based extractor reads the transcript for a category (wrong-way,
  wrong-side parking, signal violation, dangerous driving), vehicles and a place phrase. Every
  field stays editable, and the method is labelled `rule_based` in the saved row. It is not an LLM
  and the UI never pretends otherwise.
- **Places, not pins alone.** Free-text place names are normalised (`near Marathahalli Bridge!` and
  `marathahalli bridge` are one stretch), ranked and scored, so two strangers describing one road
  end up reinforcing each other.
- **Eyewitness corroboration instead of authority.** A report stops being a single unverified
  claim when an independent citizen confirms it: same category, different wording, different
  browser, within three hours and close enough to be the same stretch.
- **A filing, not a dashboard screenshot.** One corridor prints as a civic brief where every
  number can be recomputed from the report IDs printed underneath it.
- **A record that shows when it was altered.** Every saved report and witness confirmation is
  appended to a keyed hash chain, and `/api/evidence/chain` recomputes it. One edited description
  breaks the chain at that entry, and the brief prints the head it was built from.

---

## Run it

### Docker (one command)

```bash
docker compose up --build
```

Then open <http://localhost:8000>. On first boot the container seeds 20 clearly-labelled sample
reports so the dashboard is not an empty map, and stores the SQLite file in `./data` so reports
survive a restart.

> The Docker files are committed and reviewed but were **not executed on the machine this was built
> on** (Docker was not installed there). The local path below is the one that has been run
> end to end. If the container fails for you, that is the honest state of it, not a hidden step.

### Local

Requires Python 3.11+ (developed on 3.13).

```bash
pip install -r requirements.txt
python -m app.seed                        # optional: 20 labelled sample reports
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

On Windows the launcher is usually `py` instead of `python`. The database is created automatically
at `data/wrongway.db`; set `WRONGWAY_DB` to put it elsewhere. Interactive API docs:
<http://127.0.0.1:8000/docs>.

**Browser note.** Voice input needs Chrome or Edge (Web Speech API). Firefox and many mobile
browsers do not expose it; the app detects that and offers a typed report instead. Kannada and
Hindi recognition quality depends on the browser's speech service, which is exactly why the
transcript is always editable before anything is saved.

---

## The four screens

### 1. Report an incident — `/report`

![Report flow](docs/img/report.png)

Record, review, confirm, saved. The microphone opens the device itself (`getUserMedia` plus an
analyser node), so a blocked, busy or missing mic produces a named error in under a second instead
of a dead button. The transcript is a draft: the user edits it, corrects the category, and only
then submits. A typed report is a first-class path, not a fallback apology.

### 2. Traffic intelligence — `/dashboard`

![Dashboard](docs/img/dashboard.png)

Every marker is a stored row; nothing on this screen is simulated. The map is the workspace and
carries the console: light street basemap with an OSM failover, optional satellite, a hand-written
canvas risk bloom, an hour lens that dims reports outside a three-hour window, and the patrol stop
order drawn on the imagery. Hotspot panels are ranked, and each one carries an "I saw this too"
button.

### 3. History — `/history`

![Report history](docs/img/history.png)

Every submission keeps its public ID (`WW-YYMMDD-XXXX`), time in IST, coordinates, category,
verification status and witness count. Sample rows are labelled `SAMPLE` everywhere they appear.

### 4. Civic brief — `/brief?label=Marathahalli%20Bridge`

![Civic brief](docs/img/brief.png)

One stretch as a document: what citizens reported, the exact score arithmetic, a table of report
IDs with timestamps, and one suggested next step for a ward engineer. It prints to a clean PDF, so
the chain from a rider's voice to something a municipal office can file has no unverifiable step
in the middle.

---

## How the analysis works

Nothing here is a trained model. Each parameter is visible in code and, where it matters, printed
on the screen that uses it.

| Mechanism | Rule | Where |
|---|---|---|
| Category, vehicles, place | Keyword tables per language, first match wins, stored as `rule_based` | `app/services/extract.py` |
| Possible duplicate | Same category, within 60 min, descriptions ≥ 50% similar, inside `300 m + (r₁+r₂)/2` | `app/services/duplicate.py` |
| Accuracy-aware distance | Each reported GPS radius clamped to 15–200 m; unknown accuracy treated as ordinary urban GPS | `app/services/duplicate.py` |
| Corroboration | Independent report within 3 h, same category, < 80% text similarity, different browser token | `app/services/reports.py` |
| Hotspots | Pure-Python DBSCAN over haversine distance, `eps = 150 m`, `min_samples = 2` | `app/services/hotspot.py` |
| Corridor rank | `reports×10 + weighted witnesses×6 + night share×8 + recency` | `app/services/corridor.py` |
| Forecast | Smoothed time-of-day share scored forward, confidence `reports/(reports+5) × peakedness` | `app/services/forecast.py` |
| Time bands | Morning 06–10, afternoon 10–16, evening 16–20, night 20–06, analysed in IST | `app/services/timeutil.py` |
| Witness identity | Server-signed device token (`w1.<id>.<hmac>`), 12 confirmations per device per hour | `app/services/tokens.py` |
| Evidence ledger | `hₙ = HMAC-SHA256(key, kind \| ref \| hₙ₋₁ \| payload)`, key held beside the database | `app/services/evidence.py` |
| Cluster stability | Each hotspot re-clustered at 100/150/200 m × 2/3 reports; kept/6 printed on the row | `app/services/stability.py` |

Three decisions worth calling out:

**A wide tolerance must not look like certainty.** Duplicate and corroboration matches return
`distance_m`, `tolerance_m` and a `confidence` discounted by how imprecise the two fixes were. Two
±200 m fixes 390 m apart can match; two ±10 m fixes at the same distance cannot, because one is a
guess about a neighbourhood and the other is the same junction.

**Timestamps are stored in UTC and analysed in IST.** Hour bands, the risk clock, by-hour counts and
the map's `hour` field all use one configured reporting zone (`WRONGWAY_TZ_OFFSET_MINUTES`, default
330). Analysing in UTC filed a 21:00 Bengaluru report under the afternoon and put every label five
and a half hours out of step with the person reading it.

**A thin corridor is structurally unable to present itself as a prediction.** Forecast confidence
is gated by report count, so a first report on a new road cannot produce a confident number, no
matter how it scores.

**A cluster has to survive its own parameters.** `eps = 150 m` is a judgement call, so every hotspot
is re-clustered six times across 100/150/200 m and 2/3 reports and matched by member overlap. The
row prints `6/6 settings` when the same reports group at every setting and `1/6` when the cluster
only exists at one radius. A hotspot that disappears at 100 m is a threshold, not a road, and the
interface says so instead of hiding it behind a confident-looking circle.

---

## API

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | Liveness and version |
| `POST` | `/api/extract` | Preview the rule-based reading of a transcript |
| `POST` | `/api/reports` | Save a report, get its `public_id` and status |
| `GET` | `/api/reports?limit=&status=&category=` | List reports, newest first |
| `GET` | `/api/reports/{public_id}` | One report |
| `POST` | `/api/reports/{public_id}/witness` | Confirm a report you saw too (once per device identity) |
| `POST` | `/api/devices` | Mint a server-signed device token |
| `GET` | `/api/evidence/chain?limit=` | Recompute the whole ledger; reports the first broken entry |
| `GET` | `/api/evidence/report/{public_id}` | The chain entry for one report, plus its witness entries |
| `GET` | `/api/analytics/summary` | Counts by status, language and category |
| `GET` | `/api/analytics/map?status=&category=` | Report coordinates, hotspot clusters and bounds in one call |
| `GET` | `/api/analytics/hotspots?eps_m=&min_samples=` | Clusters with centroid, radius, count, peak band, parameter stability |
| `GET` | `/api/analytics/by-hour` | 24 buckets and named time bands |
| `GET` | `/api/analytics/clock` | 24-hour dial plus the busiest three-hour window |
| `GET` | `/api/analytics/corridors?limit=` | Ranked named stretches |
| `GET` | `/api/analytics/forecast?horizon=` | Per-corridor risk for the next hours, with confidence |
| `GET` | `/api/analytics/trends` | This week against last week, per corridor |
| `GET` | `/api/analytics/patrol-route?limit=` | Nearest-neighbour stop order over the worst corridors |
| `GET` | `/api/analytics/matrix` | Vehicle × category counts |
| `GET` | `/api/analytics/brief?label=` | The printable brief, with sourced report IDs |

```bash
curl -X POST http://127.0.0.1:8000/api/reports \
  -H "Content-Type: application/json" \
  -d '{"description":"Two bikes from the wrong side near the main junction","language":"en-IN","lat":12.9172,"lng":77.6229,"location_source":"gps"}'
```

The API accepts six languages (`en-IN`, `kn-IN`, `hi-IN`, `ta-IN`, `te-IN`, `mr-IN`); the interface
offers English, Kannada and Hindi, because those are the three the target corridors are reported
in and a longer menu in a moving vehicle is not a kindness.

---

## Tests

```bash
python -m pytest
```

145 tests, no network and no browser required. They cover the create/read round trip and ID format,
validation (blank text, bad coordinates, unknown language), duplicate rules across distance,
category, time, similarity and GPS accuracy, corroboration (same-category requirement,
text-independence, confidence ordering), witness voting including one vote per device, the device
token round trip and its forged-token 401, the twelve-an-hour device limit, the evidence chain
(verifies fresh, breaks on an edited description, breaks on a deleted report, backfills older rows),
the per-report proof endpoint, hotspot stability across the parameter grid, haversine and DBSCAN
sanity, corridor normalisation and ranking, trust-weighted witnesses, forecast confidence and rank
order, the civic brief quoting real report IDs, the IST reporting-zone hour bands, extraction of
category, vehicles and place phrases (including pan-India hub/landmark fallback) in all six
languages, pan-India arterials + 280 OpenStreetMap one-way polylines, Postgres `DATABASE_URL` SQL
compatibility, optional `/api/transcribe`, `/api/analytics/qr.svg`, `/api/reports/nearby`,
`input_channel` attribution, read-only `/api/evidence/tamper-check`, and `citizen`/`sample`
source filtering.

---

## Layout

```
app/
  main.py              FastAPI app, page routes, static mount
  database.py          SQLite schema and connection helpers
  models.py            Pydantic validation and allowed values
  seed.py              Loads the labelled sample reports
  routes/
    reports.py         Create, list, get, witness, extraction preview
    analytics.py       Summary, map, hotspots, corridors, clock, forecast, brief
    evidence.py        Device issuance, ledger verification, per-report proof
  services/
    tokens.py          Server-signed device identity and the hourly vote limit
    evidence.py        Keyed hash chain over reports and witness votes
    stability.py       Hotspot sensitivity across radius and seed settings
    extract.py         Keyword extraction in six languages
    duplicate.py       Duplicates and corroboration, accuracy-aware
    hotspot.py         Haversine, DBSCAN and cluster summaries
    corridor.py        Place normalisation and corridor scores
    forecast.py        Time-of-day risk surface and confidence
    timeutil.py        Timestamps, IST conversion and time bands
  static/
    *.html             Five pages, one design system
    css/style.css      Tokens, layout, print rules
    js/                common, voice, report, dashboard, history, brief, basemap
data/
  sample_reports.json  Labelled demo data, always shown as sample
docs/img/              Screenshots for this README
tests/
Dockerfile  docker-compose.yml  requirements.txt  .env.example
```

---

## Limits

- **Citizen reports are not verified incidents.** Statuses are `unverified`, `corroborated` or
  `possible_duplicate`. Nothing here is an official record and no traffic authority is integrated.
- **Voice depends on the browser.** Recognition availability and Kannada/Hindi accuracy vary by
  browser, OS and network. The transcript is a draft the user confirms.
- **Extraction is keyword-based.** Unusual phrasing falls back to `other` and `unknown` vehicles,
  and the UI says so rather than hiding it behind an "AI" badge.
- **Single-machine SQLite.** Correct for a prototype and for one ward's worth of reports, not a
  multi-tenant service.
- **Hotspots are descriptive.** They summarise where reports cluster; they do not observe traffic.
- **The forecast is a time-of-day baseline.** A new road, a diversion or a one-off event will not be
  anticipated.
- **Witness identity is a device, not a person.** A server-signed token and a twelve-an-hour
  device limit make a refresh, incognito or a cleared cache worth nothing, and they make every
  confirmation attributable. A determined person with two browsers still holds two devices; there
  is no phone number or Aadhaar check, and inventing one would be a privacy cost this does not need.
- **The ledger detects edits, it does not prevent them.** The chain is keyed with a file held beside
  the database, so an edit to the database alone is caught at the exact entry. Whoever owns the
  machine, the key and the code can rebuild the chain, and `/api/evidence/chain` reports what it
  verified rather than claiming a blockchain guarantee.
- **Stability is a check, not a proof.** Six settings is a small grid, and matching is by member
  overlap within 75 m, so a cluster can be "stable" and still be wrong about the road. It answers
  "is this your radius?" and nothing more.
- **Re-clustering is capped at 300 reports.** Above that the stability score is skipped rather than
  making every dashboard load slow, and the payload simply omits it.
- **Docker was not executed on the build machine.** See the note under Run it.

---

## Safety and sample data

Every page repeats the same warning: report only after stopping safely, or let a passenger report.
Nothing in the product asks anyone to touch a screen while driving.

`python -m app.seed` inserts 20 reports around Bengaluru with `is_sample = 1`. The interface labels
them **sample** wherever they appear, and the dashboard states how many of its rows are sample
against submitted. `python -m app.seed --reset` reloads them.

Built for the *Public infrastructure and civic services* theme. Bengaluru, Karnataka.

---

## Hackathon presentation

The four-slide finale deck introduces the road-safety problem, shows the voice-reporting workflow,
explains how reports become visible on the map, and closes with a live demo sequence. The opening
slide includes the supplied 10-second street video. In PowerPoint, start the slide show and click
the video on slide 1 to play it.

[Download the WRONGWAY finale presentation](docs/WRONGWAY_Finale_4_Slides.pptx)
