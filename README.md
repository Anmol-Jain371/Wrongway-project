# WRONGWAY

**See it. Say it. Make it count.**

WRONGWAY helps people report dangerous road incidents by voice, then shows where reports are
being made. Built for Indian roads.

![WRONGWAY overview](docs/img/overview.png)

## See it in action

| Voice report | Live road map |
|---|---|
| ![Report an incident](docs/img/report.png) | ![Traffic intelligence map](docs/img/dashboard.png) |

| Report history | Civic safety brief |
|---|---|
| ![Report history](docs/img/history.png) | ![Civic brief](docs/img/brief.png) |

## How it works

1. **Speak** — describe what happened in English, Kannada or Hindi.
2. **Review** — check the transcript, incident type and location.
3. **Confirm** — submit only when the details look right.
4. **See patterns** — reports appear on the map and can be confirmed by another witness.

Reports are citizen submissions, not official or independently verified incidents. The app reminds
people to report only after stopping safely, or to ask a passenger to report.

## Run locally

Requires Python 3.11 or newer.

```bash
pip install -r requirements.txt
python -m app.seed
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>. Sample reports are labelled in the interface. For Docker, run
`docker compose up --build` and open <http://localhost:8000>.

## Presentation

[Download the four-slide WRONGWAY deck](docs/WRONGWAY_Finale_4_Slides.pptx). Slide 1 includes the
10-second opening video; start the slide show and click the video to play it.

## Built with

FastAPI · Vanilla JavaScript · Leaflet · SQLite / Neon Postgres · Progressive Web App
