"""WRONGWAY API and static frontend.

Run locally with:
    py -m uvicorn app.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import pathlib
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .database import init_db
from .routes import analytics, reports

STATIC_DIR = pathlib.Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="WRONGWAY",
    description="Voice-first civic reporting for wrong-way driving incidents.",
    version=__version__,
    lifespan=lifespan,
)

app.include_router(reports.router)
app.include_router(analytics.router)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "service": "wrongway", "version": __version__}


def _page(name: str) -> FileResponse:
    return FileResponse(STATIC_DIR / name, media_type="text/html")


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
