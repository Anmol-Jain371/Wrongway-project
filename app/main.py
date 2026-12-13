"""WRONGWAY API and static frontend.

Run locally with:
    py -m uvicorn app.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import asyncio
import os
import pathlib
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .database import db, init_db, is_postgres, storage_backend
from .routes import analytics, evidence, reports, telemetry
from .services import evidence as ledger
from .services import live_stream, road_topology, transcribe

STATIC_DIR = pathlib.Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    live_stream.bind_loop(asyncio.get_running_loop())
    init_db()
    if os.environ.get("VERCEL") or os.environ.get("WRONGWAY_AUTO_SEED") == "1":
        from .seed import seed
        seed(reset=False)
    # Reports saved before the evidence chain existed get their entries now, in
    # the order they were made, so the brief never shows a partial ledger.
    with db() as conn:
        ledger.ensure_chain(conn)
    yield


app = FastAPI(
    title="WRONGWAY",
    description="Voice-first civic reporting for wrong-way driving incidents.",
    version=__version__,
    lifespan=lifespan,
)

class LiveStaticFiles(StaticFiles):
    """Serve assets with revalidation so an edited file always shows up.

    Without this, a browser can keep an old report.js after the file changed,
    which looks exactly like a broken feature during a demo.
    """

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response


app.include_router(reports.router)
app.include_router(analytics.router)
app.include_router(evidence.router)
app.include_router(telemetry.router)
app.mount("/static", LiveStaticFiles(directory=STATIC_DIR), name="static")


@app.get("/api/health")
def health() -> dict:
    has_env_keys = bool(
        os.environ.get("WRONGWAY_EVIDENCE_KEY") and os.environ.get("WRONGWAY_DEVICE_KEY")
    )
    persistent_keys = has_env_keys or not (os.environ.get("VERCEL") or is_postgres())
    return {
        "status": "ok",
        "service": "wrongway",
        "version": __version__,
        "storage_backend": storage_backend(),
        "asr_configured": transcribe.asr_configured(),
        "persistent_signing_keys": persistent_keys,
        "osm_ways_loaded": road_topology.OSM_WAYS_COUNT,
        "vercel": bool(os.environ.get("VERCEL")),
    }


def _page(name: str) -> FileResponse:
    return FileResponse(
        STATIC_DIR / name,
        media_type="text/html",
        headers={"Cache-Control": "no-cache, must-revalidate"},
    )


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return _page("index.html")


@app.get("/report", include_in_schema=False)
def report_page() -> FileResponse:
    return _page("report.html")


@app.get("/dashboard", include_in_schema=False)
def dashboard_page() -> FileResponse:
    return _page("dashboard.html")


@app.get("/history", include_in_schema=False)
def history_page() -> FileResponse:
    return _page("history.html")


@app.get("/brief", include_in_schema=False)
def brief_page() -> FileResponse:
    """The civic brief as a printable document, not just clipboard text."""
    return _page("brief.html")


@app.get("/sensor", include_in_schema=False)
def sensor_page() -> FileResponse:
    """Hands-free edge sensor fusion and trajectory replay console."""
    return _page("sensor.html")


@app.get("/sw.js", include_in_schema=False)
def service_worker() -> FileResponse:
    """Serve the PWA service worker at root scope `/`."""
    return FileResponse(
        STATIC_DIR / "sw.js",
        media_type="application/javascript",
        headers={
            "Cache-Control": "no-cache, must-revalidate",
            "Service-Worker-Allowed": "/",
        },
    )
