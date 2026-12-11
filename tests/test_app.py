"""The HTTP surface (contract-6-7.md): auth and cap on /api/ask, findings, config and the live shape."""
import json

import pytest
from fastapi.testclient import TestClient

import ghost.app as app_mod
from ghost.config import REPO_ROOT

TOKEN = "test-token-not-a-secret"


async def fake_agent(question, **_):
    yield {"type": "tool", "name": "count", "summary": "count on observed_trips"}
    yield {"type": "text", "delta": "Fine."}
    yield {"type": "done"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ASK_TOKEN", TOKEN)
    monkeypatch.setenv("DECK_ORIGINS", " https://deck.example.app , ,https://other.example.app ")
    monkeypatch.delenv("ASK_CAP_PER_HOUR", raising=False)
    monkeypatch.setattr(app_mod, "run_agent", fake_agent)
    return TestClient(app_mod.create_app())


def _ask(client, token=TOKEN, question="Which line has the most ghosts?"):
    headers = {"X-Ask-Token": token} if token is not None else {}
    return client.post("/api/ask", json={"question": question}, headers=headers)


def _events(resp):
    return [json.loads(line[len("data: "):]) for line in resp.text.split("\n\n") if line.startswith("data: ")]


def test_ask_requires_token(client, monkeypatch):
    assert _ask(client, token=None).status_code == 401
    assert _ask(client, token="wrong").status_code == 401
    ok = _ask(client)
    assert ok.status_code == 200
    assert ok.headers["content-type"].startswith("text/event-stream")
    assert [e["type"] for e in _events(ok)] == ["tool", "text", "done"]
    assert _ask(client, question="").status_code == 422
    assert _ask(client, question="x" * 501).status_code == 422
    assert _ask(client, question="   \n\t ").status_code == 422
    monkeypatch.delenv("ASK_TOKEN")
    assert _ask(client, token="").status_code == 401
    assert _ask(client).status_code == 401


def test_ask_rate_cap(client, monkeypatch):
    monkeypatch.setenv("ASK_CAP_PER_HOUR", "2")
    assert _ask(client).status_code == 200
    assert _ask(client).status_code == 200
    assert _ask(client, token="wrong").status_code == 401  # a refused token is not counted against the cap
    assert _ask(client).status_code == 429


def test_findings_served(client):
    resp = client.get("/api/findings")
    assert resp.status_code == 200
    assert resp.json() == json.loads((REPO_ROOT / "app" / "findings.json").read_text())


def test_config_lists_origins(client):
    body = client.get("/api/config").json()
    assert body["deck_origins"] == ["https://deck.example.app", "https://other.example.app"]
    cards = body["cards"]
    assert 3 <= len(cards) <= 4
    assert [c["id"] for c in cards] == list(range(1, len(cards) + 1))
    assert all(isinstance(c["question"], str) and 0 < len(c["question"]) <= 500 for c in cards)


def test_live_shape():
    docs = [
        {"route_id": "Blue", "direction_id": 0, "start_hour": 13, "scheduled": 6, "ran": 4, "ghosts": 2,
         "computed_at": 100},
        {"route_id": "Blue", "direction_id": 1, "start_hour": 14, "scheduled": 5, "ran": 5, "ghosts": 0,
         "computed_at": 120},
        {"route_id": "Red", "direction_id": 0, "start_hour": 12, "scheduled": 9, "ran": 8, "ghosts": 1,
         "computed_at": 90},
    ]
    feed = {"fetch_ts": 130, "ok": True, "rail_vehicles": 80, "by_route": {"Red": 20}}
    live = app_mod.build_live("2026-12-11", 140, docs, feed)
    assert live == {
        "service_date": "2026-12-11", "now_ts": 140, "updated_ts": 120,
        "feed": {"ok": True, "rail_vehicles": 80, "fetch_ts": 130},
        "by_line": [{"route_id": "Red", "scheduled": 9, "ran": 8, "ghosts": 1},
                    {"route_id": "Blue", "scheduled": 11, "ran": 9, "ghosts": 2}],
        "cells": [{"route_id": "Blue", "direction_id": 0, "start_hour": 13, "scheduled": 6, "ran": 4, "ghosts": 2},
                  {"route_id": "Red", "direction_id": 0, "start_hour": 12, "scheduled": 9, "ran": 8, "ghosts": 1}],
    }
    empty = app_mod.build_live("2026-12-11", 140, [], None)
    assert empty["by_line"] == [] and empty["cells"] == [] and empty["updated_ts"] is None and empty["feed"] is None


def test_live_atlas_down_is_503(client, monkeypatch):
    def boom(*_):
        raise RuntimeError("mongodb+srv://<user>:<password>@<cluster-host> unreachable")
    monkeypatch.setattr(app_mod, "read_live", boom)
    resp = client.get("/api/live")
    assert resp.status_code == 503
    assert resp.json() == {"error": "live data unavailable"}
