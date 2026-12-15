"""Integration tests against a running API and PostgreSQL."""

import os
from concurrent.futures import ThreadPoolExecutor
from itertools import permutations
from uuid import uuid4

import httpx
import pytest


@pytest.fixture(scope="module")
def api():
    with httpx.Client(
        base_url=os.getenv("BASE_URL", "http://localhost:8000")
    ) as client:
        yield client


@pytest.fixture
def event():
    return {
        "event_id": f"evt_{uuid4().hex}",
        "call_id": f"call_{uuid4().hex}",
        "status": "completed",
        "timestamp": "2024-01-15T10:30:00Z",
        "metadata": {"duration": 42},
    }


def deliver(api, event):
    response = api.post("/webhooks/calls", json=event)
    assert response.status_code == 200, response.text
    return response.json()["duplicate"]


def test_concurrent_retries_insert_once(api, event):
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: deliver(api, event), range(8)))
    assert sorted(results) == [False] + [True] * 7
    assert api.get(f"/calls/{event['call_id']}").json() == event


def test_reused_id_cannot_overwrite_event(api, event):
    assert deliver(api, event) is False
    changed = {**event, "metadata": {"duration": 0}}
    assert api.post("/webhooks/calls", json=changed).status_code == 409
    assert api.get(f"/calls/{event['call_id']}").json() == event


@pytest.mark.parametrize("order", permutations(range(3)))
def test_delivery_order_never_changes_result(api, event, order):
    events = [
        event,
        dict(
            event,
            event_id=event["event_id"] + "_1",
            status="in-progress",
            timestamp="2024-01-15T10:29:00Z",
        ),
        # Even a provider clock running ahead cannot reopen a finished call.
        dict(
            event,
            event_id=event["event_id"] + "_2",
            status="ringing",
            timestamp="2024-01-15T10:31:00Z",
        ),
    ]
    for index in order:
        assert deliver(api, events[index]) is False
    assert api.get(f"/calls/{event['call_id']}").json() == event


@pytest.mark.parametrize("reverse", [False, True])
def test_terminal_ties_use_time_then_event_id(api, event, reverse):
    older = dict(
        event, event_id=event["event_id"] + "_z", timestamp="2024-01-15T10:29:00Z"
    )
    winner = dict(event, event_id=event["event_id"] + "_a", status="failed")
    events = [older, event, winner]
    for item in reversed(events) if reverse else events:
        assert deliver(api, item) is False
    assert api.get(f"/calls/{event['call_id']}").json() == winner


@pytest.mark.parametrize(
    "invalid", [{"timestamp": "2024-01-15T10:30:00"}, {"status": "unknown"}]
)
def test_invalid_event_creates_no_call(api, event, invalid):
    assert api.post("/webhooks/calls", json=event | invalid).status_code == 422
    assert api.get(f"/calls/{event['call_id']}").status_code == 404
