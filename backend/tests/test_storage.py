"""Only run on a fresh, disposable Compose project in CI."""
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.models import Call
from backend.scheduling import ScheduleChanged


@pytest.mark.skipif(os.getenv("SHRAMII_TEST_COMPOSE") != "1", reason="requires disposable Compose project")
def test_database_roundtrip(monkeypatch):
    from sqlalchemy import text
    from sqlalchemy.exc import IntegrityError
    from backend.storage import Storage

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("MONGODB_URI", raising=False)
    visit = {"visit_id": "SR-1001"}

    def reply(version, value):
        result = client.post("/api/calls/respond", json=dict(**visit, version=version, text=value))
        assert result.status_code == 200, result.text
        return result.json()

    with TestClient(create_app("database")) as client:
        assert len(client.get("/api/customers").json()) == 14
        assert len(client.get("/api/visits").json()) == 10
        assert len(client.get("/api/technicians").json()) == 3
        assert len(client.get("/api/waitlist").json()) == 4
        assert len(client.get("/api/schedule").json()) == 10
        assert client.post("/api/calls/start", json=visit).json()["version"] == 1
        reply(1, "Hindi mein baat kijiye")
        reply(2, "1")
        reply(3, "Motor noise")
        saved = reply(4, "human")
        assert saved["details"] == {"problem": "Motor noise"}

    with TestClient(create_app("database")) as client:
        assert client.get("/api/calls/SR-1001").json() == saved
        assert client.get("/api/visits").json()[0]["language"] == "Hindi"
        assert client.get("/api/escalations").json() == [dict(**visit, reason="Human requested")]
        review = client.get("/api/reviews").json()["reviews"][0]
        claim = dict(**visit, revision=review["revision"], action="claimed")
        client.post("/api/reviews", json=claim).raise_for_status()
        assert client.post("/api/reviews", json=claim).status_code == 409
        review = client.get("/api/reviews").json()["reviews"][0]
        assert review["owner_id"] == "demo-operator"
        client.post("/api/reviews", json=dict(**visit, revision=review["revision"], action="resolved",
                                             note="Customer question handled")).raise_for_status()
        assert not client.get("/api/escalations").json()
        assert client.get("/api/reviews/SR-1001").json()[0]["note"] == "Customer question handled"
        assert client.post("/api/calls/respond", json=dict(**visit, version=2, text="2")).status_code == 409
        db = Storage()
        try:
            doc = db.events.find_one({"visit_id": visit["visit_id"], "human_handoff": True})
            assert doc["turns"] == saved["turns"]
            assert doc["extracted"] == {"choice": "confirm", "problem": "Motor noise"}
            with db.engine.connect() as conn:
                query = Path(__file__).parents[1] / "queries" / "tomorrow.sql"
                assert len(conn.exec_driver_sql(query.read_text()).all()) == 10
                assert conn.scalar(text("SELECT count(*) FROM call_responses")) == 4
                assert conn.scalar(text("SELECT count(*) FROM mongo_outbox")) == 0
            with pytest.raises(IntegrityError) as error, db.engine.begin() as conn:
                conn.execute(text("UPDATE schedule SET technician_id='T-1' WHERE visit_id='SR-1002'"))
            assert error.value.orig.pgcode == "23505"
        finally:
            db.close()
        client.post("/api/calls/start", json=dict(**visit, restart_version=5))
        reply(6, "do not call me again")
        visit["visit_id"] = "SR-1002"
        client.post("/api/calls/start", json=visit)
        reply(1, "2")

    with TestClient(create_app("database")) as client:
        slots = client.get("/api/schedule").json()
        assert len(slots) == 10 and any(s["visit_id"] == "SR-2001" for s in slots)
        assert len(client.get("/api/waitlist").json()) == 3
        assert client.get("/api/customers").json()[0]["opted_out"]
        assert client.post("/api/calls/start", json={"visit_id": "SR-1001", "restart_version": 7}).status_code == 409
        visit["visit_id"] = "SR-1003"
        client.post("/api/calls/start", json=visit).raise_for_status()
        for version, value in enumerate(["3", "Noise", "Metro", "11 AM", "none of these", "none of these"], 1):
            call = reply(version, value)
        assert call["handoff"] == "No suitable slot"
        client.post("/api/calls/start", json=dict(**visit, restart_version=7)).raise_for_status()
        for version, value in enumerate(["1", "Noise", "Metro", "9 AM"], 8):
            call = reply(version, value)
        assert call["decision"] == "Confirmed original slot"
        assert all(r["visit_id"] != "SR-1003" for r in client.get("/api/escalations").json())
        # Questions after the booking are saved, and an unanswered one leaves the schedule alone.
        booked = client.get("/api/schedule").json()
        for question in ("What is the visit fee?", "Is the technician vaccinated?"):
            call = client.post("/api/calls/ask", json=dict(**visit, version=call["version"], text=question)).json()
        assert call["handoff"] == "Unanswered question" and call["decision"] == "Confirmed original slot"
        assert {"visit_id": "SR-1003", "reason": "Unanswered question"} in client.get("/api/escalations").json()
        assert client.get("/api/schedule").json() == booked

    db = Storage()
    try:
        # A plan made on an old board must roll back completely.
        plan = db.board().plan(Call(visit_id="SR-1006", language="English", source="Booking",
                                    step="cancelled", choice="cancel", turns=[]))
        with db.engine.begin() as conn:
            db.schedule(conn, plan)
        rows, waiting = db.rows("schedule"), db.rows("waitlist")
        with pytest.raises(ScheduleChanged), db.engine.begin() as conn:
            db.schedule(conn, plan)
        assert (rows, waiting) == (db.rows("schedule"), db.rows("waitlist")) and len(rows) == 10
        with db.engine.begin() as conn:
            conn.exec_driver_sql("UPDATE visits SET service_date = CURRENT_DATE - 2")
        monkeypatch.setenv("SHRAMII_ROLL_DEMO_DATE", "1")
        db.initialize()
        with db.engine.connect() as conn:
            assert len(conn.exec_driver_sql(query.read_text()).all()) == 10
            assert conn.scalar(text("SELECT count(*) FROM call_responses")) > 4
        assert db.snapshots()["SR-1003"].version == 14
        assert db.events.find_one({"_id": "SR-1003:5"})["decision"].startswith("Requested slot full. Offered ")
        assert db.events.find_one({"_id": "SR-1003:7"})["decision"] == "No suitable slot"
    finally:
        db.close()

    # Move three customers to one window on the next day. The fourth finds it full there.
    with TestClient(create_app("database")) as client:
        first = min(s["service_date"] for s in client.get("/api/schedule").json())
        ids = [s["visit_id"] for s in client.get("/api/schedule").json() if s["visit_id"] in {
            "SR-1004", "SR-1005", "SR-1007", "SR-1008"}]
        for visit["visit_id"] in ids:
            client.post("/api/calls/start", json=visit).raise_for_status()
            reply(1, "English")
            version = client.get(f"/api/calls/{visit['visit_id']}").json()["version"]
            for value in ["3", "Noise", "Metro", "day after tomorrow 9 AM"]:
                call = reply(version, value)
                version = call["version"]
        assert call["step"] == "time" and call["offer_hours"] == [11, 14, 16]
        moved = {s["visit_id"]: s for s in client.get("/api/schedule").json() if s["service_date"] != first}
        assert set(moved) == set(ids[:3]) and {s["hour"] for s in moved.values()} == {9}
        assert len({s["technician_id"] for s in moved.values()}) == 3

    db = Storage()
    try:
        before = {r["visit_id"]: r for r in db.rows("schedule")}
        # Keep the page's dates moving when the board holds both days.
        with db.engine.begin() as conn:
            conn.exec_driver_sql("UPDATE visits SET service_date = service_date - 7")
        db.initialize()
        assert {r["visit_id"]: r for r in db.rows("schedule")} == before
        with db.engine.begin() as conn:  # One day late: the days overlap while they move.
            for day in sorted({r["service_date"] for r in before.values()}):
                conn.execute(text("UPDATE visits SET service_date = service_date - 1 WHERE service_date = :day"), {"day": day})
        db.initialize()
        assert {r["visit_id"]: r for r in db.rows("schedule")} == before
    finally:
        db.close()
