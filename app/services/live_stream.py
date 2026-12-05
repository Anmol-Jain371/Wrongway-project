"""Lightweight in-process Server-Sent Events (SSE) broadcaster.

Lets multiple connected dashboards and history pages refresh immediately when
a citizen or edge sensor submits a report or witness vote, without polling every
second or adding Redis/broker dependencies.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import AsyncIterator

_LOOP: asyncio.AbstractEventLoop | None = None
_SUBSCRIBERS: set[asyncio.Queue[str]] = set()
MAX_QUEUE = 64


def bind_loop(loop: asyncio.AbstractEventLoop) -> None:
    global _LOOP
    _LOOP = loop


def _enqueue(payload_json: str) -> None:
    dead: list[asyncio.Queue[str]] = []
    for queue in list(_SUBSCRIBERS):
        try:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(payload_json)
        except Exception:
            dead.append(queue)
    for queue in dead:
        _SUBSCRIBERS.discard(queue)


def publish(event_type: str, **data) -> None:
    """Publish a JSON update to all live SSE listeners (thread-safe)."""
    if not _SUBSCRIBERS:
        return
    message = json.dumps({
        "type": event_type,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **data,
    })
    if _LOOP is not None and _LOOP.is_running():
        try:
            _LOOP.call_soon_threadsafe(_enqueue, message)
            return
        except RuntimeError:
            pass
    _enqueue(message)


async def subscribe(ping_seconds: float = 15.0) -> AsyncIterator[str]:
    """Yield SSE-formatted lines until the client disconnects."""
    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=MAX_QUEUE)
    _SUBSCRIBERS.add(queue)
    try:
        yield ": connected\n\n"
        while True:
            try:
                data = await asyncio.wait_for(queue.get(), timeout=ping_seconds)
                yield f"event: update\ndata: {data}\n\n"
            except asyncio.TimeoutError:
                yield ": ping\n\n"
    finally:
        _SUBSCRIBERS.discard(queue)


def subscriber_count() -> int:
    return len(_SUBSCRIBERS)


__all__ = ["bind_loop", "publish", "subscribe", "subscriber_count"]
