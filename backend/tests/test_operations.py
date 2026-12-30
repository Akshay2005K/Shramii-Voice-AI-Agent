import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.access import deployment
from backend.main import create_app
from backend.reviews import MemoryReviews, Change
from fastapi import HTTPException


def test_operator_workflow():
    with TestClient(create_app("memory")) as c:
        assert c.get("/api/ready").status_code == 200
        original = c.get("/api/schedule").json()
        visit = {"visit_id": "SR-1003"}
        c.post("/api/calls/start", json=visit).raise_for_status()
        c.post("/api/calls/respond", json=dict(**visit, version=1, text="Do not call me again")).raise_for_status()
        with c.websocket_connect("/api/ws/roster") as ws:
            ws.receive_json()
            row = c.get("/api/reviews").json()["reviews"][0]
            claim = dict(**visit, revision=row["revision"], action="claimed")
            c.post("/api/reviews", json=claim).raise_for_status()
            assert ws.receive_json()["type"] == "roster.refresh"
            assert c.post("/api/reviews", json=claim).status_code == 409
        row = c.get("/api/reviews").json()["reviews"][0]
        assert row["owner_id"] == "demo-operator"
        resolve = dict(**visit, revision=row["revision"], action="resolved")
        assert c.post("/api/reviews", json=resolve).status_code == 422
        c.post("/api/reviews", json=dict(**resolve, note="Suppression verified")).raise_for_status()
        assert not c.get("/api/escalations").json()
        assert c.get("/api/schedule").json() == original
        assert c.post("/api/calls/start", json=dict(**visit, restart_version=2)).status_code == 409
        history = c.get("/api/reviews/SR-1003").json()
        assert [e["action"] for e in history] == ["resolved", "claimed", "opened"]
        assert history[0]["note"] == "Suppression verified"


def test_only_owner_can_release_and_old_revision_cannot_claim_new_case():
    board = MemoryReviews()
    board.record("SR-1003", "Human requested", "opened")
    claim = Change(visit_id="SR-1003", revision=1, action="claimed")
    board.change(claim, "asha")
    release = Change(visit_id="SR-1003", revision=2, action="released")
    with pytest.raises(HTTPException) as err:
        board.change(release, "raj")
    assert err.value.status_code == 403
    board.change(release, "asha")
    board.record("SR-1003", "Urgent appliance issue", "opened")
    with pytest.raises(HTTPException) as err:
        board.change(claim, "raj")
    assert err.value.status_code == 409


def test_operator_boundary(monkeypatch):
    origin = "https://ops.example.test"
    monkeypatch.setenv("SHRAMII_ORIGINS", origin)
    monkeypatch.setattr("backend.main.deployment", lambda mode, origins: "x"*48)
    app = create_app("memory")
    auth = {"Authorization": "Bearer " + "x"*48, "X-Shramii-Operator": "asha"}
    with TestClient(app) as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/api/customers").status_code == 401
        assert c.get("/api/customers", headers=auth).headers["cache-control"] == "no-store"
        assert c.get("/api/reviews", headers=auth).json()["operator"] == "asha"
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/api/ws/roster"):
                pytest.fail("Anonymous socket accepted")
        assert c.post("/api/calls/start", headers=auth).status_code == 403
        auth["Origin"] = origin
        with c.websocket_connect("/api/ws/roster", headers=auth) as socket:
            assert socket.receive_json()["type"] == "roster.refresh"
        assert c.post("/api/calls/start", headers=auth, json={"visit_id": "SR-1003"}).status_code == 200
        for _ in range(10):
            assert c.post("/api/speech/transcribe", headers=auth).status_code != 429
        assert c.post("/api/speech/transcribe", headers=auth).status_code == 429


def test_production_fails_closed(monkeypatch):
    monkeypatch.setenv("SHRAMII_ENV", "production")
    with pytest.raises(RuntimeError):
        create_app("memory")
    monkeypatch.setenv("SHRAMII_ROLL_DEMO_DATE", "0")
    monkeypatch.setenv("MONGODB_URI", "mongodb://example.test/test")
    monkeypatch.setenv("DATABASE_URL", "postgresql://example.test/test")
    monkeypatch.delenv("SHRAMII_GATEWAY_TOKEN", raising=False)
    with pytest.raises(RuntimeError):
        deployment("database", ["https://ops.example.test"])
    monkeypatch.setenv("SHRAMII_GATEWAY_TOKEN", "a"*48)
    with pytest.raises(RuntimeError):
        deployment("database", ["*"])


def test_import_checks_dispatch_inputs():
    from datetime import datetime, timedelta
    from backend.import_roster import Roster
    from backend.scheduling import IST
    from pydantic import ValidationError

    booking = dict(id="C1", name="Test", area="East", appliance="Pump",
                   visit_id="SR-1001", technician_id="T1", hour=9)
    data = dict(service_date=datetime.now(IST).date() + timedelta(days=1),
                technicians=[dict(id="T1", name="Tech")], bookings=[booking])
    assert Roster.model_validate(data).bookings[0].hour == 9
    with pytest.raises(ValidationError, match="overlapping"):
        Roster.model_validate({**data, "bookings": [booking, {**booking, "id": "C2", "visit_id": "SR-1002"}]})
    with pytest.raises(ValidationError, match="opted-out"):
        Roster.model_validate({**data, "waiting": [dict(id="C2", name="Test", area="West",
                                                        appliance="AC", opted_out=True)]})
    with pytest.raises(ValidationError, match="tomorrow"):
        Roster.model_validate({**data, "service_date": datetime.now(IST).date()})
