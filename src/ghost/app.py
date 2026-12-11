"""The web app's backend (FastAPI): findings, live cells, the deck config and the Ghost Hunter agent.

The HTTP contract with the front end is fixed in the build plan's contract-6-7 (and mirrored in ARCHITECTURE.md).
Run locally: `uv run uvicorn ghost.app:app`. Serves the built front end from `app/web/dist` when it exists.
Errors reach the browser as short messages; logs carry exception classes only, never request bodies or tokens.
"""
import asyncio
import hmac
import json
import logging
import os
import threading
import time
from collections import deque
from datetime import datetime

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError, field_validator

from ghost.agent import run_agent
from ghost.config import CHICAGO, REPO_ROOT, env, load_env

log = logging.getLogger("ghost.app")

FINDINGS_PATH = REPO_ROOT / "app" / "findings.json"
WEB_DIST = REPO_ROOT / "app" / "web" / "dist"
LINE_ORDER = ["Red", "Blue", "Brn", "G", "Org", "P", "Pink", "Y"]
LIVE_CACHE_SECONDS = 30
MAX_CELLS = 12
DEFAULT_CAP_PER_HOUR = 30

# Fixed example questions, drawn from the findings and answerable from Atlas.
CARDS = [
    {"id": 1, "question": "Which line has the most ghost trains so far today?"},
    {"id": 2, "question": "On Sunday, December 6, how many Blue Line trips were scheduled, and how many never ran?"},
    {"id": 3, "question": "Over December 5 to 10, which line lost the largest share of its scheduled trips?"},
    {"id": 4, "question": "Is the CTA train feed healthy right now? How many trains are reporting?"},
]


class AskBody(BaseModel):
    question: str = Field(min_length=1, max_length=500)

    @field_validator("question")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("the question is blank")
        return v.strip()


def _err(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


def deck_origins() -> list[str]:
    return [o.strip() for o in os.environ.get("DECK_ORIGINS", "").split(",") if o.strip()]


def ask_cap() -> int:
    try:
        return max(0, int(os.environ.get("ASK_CAP_PER_HOUR", DEFAULT_CAP_PER_HOUR)))
    except ValueError:
        return DEFAULT_CAP_PER_HOUR


def token_ok(given: str | None) -> bool:
    expected = os.environ.get("ASK_TOKEN", "")
    return bool(expected) and bool(given) and hmac.compare_digest(given.encode(), expected.encode())


def build_live(service_date: str, now_ts: int, docs: list[dict], feed: dict | None) -> dict:
    """The /api/live body from today's live_ghosts documents and the latest feed_health document."""
    lines: dict[str, dict] = {}
    for d in docs:
        line = lines.setdefault(d["route_id"], {"route_id": d["route_id"], "scheduled": 0, "ran": 0, "ghosts": 0})
        for k in ("scheduled", "ran", "ghosts"):
            line[k] += d[k]
    rank = {r: i for i, r in enumerate(LINE_ORDER)}
    by_line = sorted(lines.values(), key=lambda x: rank.get(x["route_id"], len(rank)))
    cell_keys = ("route_id", "direction_id", "start_hour", "scheduled", "ran", "ghosts")
    cells = sorted((d for d in docs if d["ghosts"] > 0),
                   key=lambda d: (-d["start_hour"], rank.get(d["route_id"], len(rank)), d["direction_id"]))
    computed = [d["computed_at"] for d in docs if d.get("computed_at") is not None]
    return {
        "service_date": service_date,
        "now_ts": now_ts,
        "updated_ts": max(computed) if computed else None,
        "feed": {"ok": feed["ok"], "rail_vehicles": feed["rail_vehicles"], "fetch_ts": feed["fetch_ts"]}
        if feed else None,
        "by_line": by_line,
        "cells": [{k: d[k] for k in cell_keys} for d in cells[:MAX_CELLS]],
    }


_mongo = None
_mongo_lock = threading.Lock()


def _db():
    """The read-only Atlas database (MONGODB_URI_READONLY, MONGODB_DB), one client per process."""
    global _mongo
    from pymongo import MongoClient

    with _mongo_lock:
        if _mongo is None:
            load_env()
            _mongo = MongoClient(env("MONGODB_URI_READONLY"), serverSelectionTimeoutMS=5000, appname="ghost-app")
        return _mongo[env("MONGODB_DB")]


def read_live(service_date: str, now_ts: int) -> dict:
    db = _db()
    docs = list(db.live_ghosts.find({"service_date": service_date}, {"_id": 0}))
    feed = db.feed_health.find_one({}, {"_id": 0, "fetch_ts": 1, "ok": 1, "rail_vehicles": 1}, sort=[("fetch_ts", -1)])
    return build_live(service_date, now_ts, docs, feed)


def create_app() -> FastAPI:
    load_env()
    app = FastAPI(title="Ghost Train Hunter", docs_url=None, redoc_url=None, openapi_url=None)
    asks: deque[float] = deque()
    asks_lock = threading.Lock()
    live_cache: dict = {"at": 0.0, "body": None}

    @app.get("/api/findings")
    def findings():
        if not FINDINGS_PATH.exists():
            return _err(503, "findings unavailable")
        return FileResponse(FINDINGS_PATH, media_type="application/json")

    @app.get("/api/config")
    def config():
        return {"deck_origins": deck_origins(), "cards": CARDS}

    @app.get("/api/live")
    def live():
        now = time.time()
        if live_cache["body"] is not None and now - live_cache["at"] < LIVE_CACHE_SECONDS:
            return live_cache["body"]
        try:
            service_date = datetime.fromtimestamp(now, CHICAGO).strftime("%Y-%m-%d")
            body = read_live(service_date, int(now))
        except Exception as ex:  # class name only: pymongo messages can name the cluster's hosts
            log.warning("live failed: %s", type(ex).__name__)
            return _err(503, "live data unavailable")
        live_cache.update(at=now, body=body)
        return body

    @app.post("/api/ask")
    async def ask(request: Request):
        if not token_ok(request.headers.get("x-ask-token")):
            return _err(401, "a valid ask token is required")
        try:
            body = AskBody.model_validate(await request.json())
        except (ValidationError, ValueError):
            return _err(422, "the question must be 1 to 500 characters")
        now = time.time()
        with asks_lock:
            while asks and now - asks[0] >= 3600:
                asks.popleft()
            if len(asks) >= ask_cap():
                return _err(429, "the hourly question limit is reached; please try again later")
            asks.append(now)
        return StreamingResponse(_sse(body.question), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    if WEB_DIST.is_dir():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
    return app


async def _sse(question: str):
    """Run the agent in its own task (it owns the MCP server's task group) and relay its events as SSE lines."""
    queue: asyncio.Queue = asyncio.Queue()
    end = object()

    async def produce():
        try:
            async for event in run_agent(question):
                await queue.put(event)
        except Exception as ex:  # run_agent reports its own errors; this is a last guard
            log.warning("ask stream failed: %s", type(ex).__name__)
            await queue.put({"type": "error", "message": "Something went wrong while answering."})
        finally:
            await queue.put(end)

    task = asyncio.create_task(produce())
    try:
        while (event := await queue.get()) is not end:
            yield f"data: {json.dumps(event)}\n\n"
    finally:
        if not task.done():
            task.cancel()


app = create_app()
