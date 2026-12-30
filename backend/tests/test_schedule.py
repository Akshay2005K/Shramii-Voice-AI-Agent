import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.scheduling import preferred_windows


@pytest.fixture
def client():
    with TestClient(create_app("memory")) as session:
        yield session


def respond(client, visit_id, *answers):
    call = client.post("/api/calls/start", json={"visit_id": visit_id}).json()
    for answer in answers:
        response = client.post("/api/calls/respond", json={
            "visit_id": visit_id, "version": call["version"], "text": answer})
        assert response.status_code == 200
        call = response.json()
    return call


def slots(client):
    rows = client.get("/api/schedule").json()
    assert len({(r["hour"], r["technician_id"]) for r in rows}) == len(rows)
    return {r["visit_id"]: r for r in rows}


def test_move_and_fill(client):
    before = slots(client)
    call = respond(client, "SR-1003", "3", "Noise", "Metro", "After 3 PM")
    after = slots(client)
    assert after["SR-1003"]["finalized"] and after["SR-1003"]["hour"] == 16
    assert after["SR-2001"]["technician_id"] == before["SR-1003"]["technician_id"]
    assert not after["SR-2001"]["finalized"] and after["SR-2001"]["hour"] == 9
    assert "SR-2001" in call["decision"]
    assert len(client.get("/api/waitlist").json()) == 3
    assert client.post("/api/calls/respond", json={
        "visit_id": "SR-1003", "version": 4, "text": "4 PM"}).status_code == 409
    assert slots(client) == after


def test_full_slot_and_confirmation(client):
    original = slots(client)
    call = respond(client, "SR-1003", "3", "Noise", "Metro", "11 AM")
    assert call["handoff"] == "Requested slot full" and slots(client) == original
    assert client.get("/api/escalations").json()[0]["reason"] == call["handoff"]
    respond(client, "SR-1002", "1", "Noise", "Metro", "9 AM")
    assert slots(client)["SR-1002"]["finalized"]


def test_priority_and_exhaustion(client):
    for number in range(1002, 1007):
        respond(client, f"SR-{number}", "2")
    assert not client.get("/api/waitlist").json()
    assert len(slots(client)) == 9
    assert client.get("/api/calls/SR-2001").status_code == 200


def test_resolved_booking_clears_only_stale_review(client):
    respond(client, "SR-1002", "There is a burning smell")
    failed = respond(client, "SR-1003", "3", "Noise", "Metro", "11 AM")
    client.post("/api/calls/start", json={"visit_id": "SR-1003", "restart_version": failed["version"]})
    assert len(client.get("/api/escalations").json()) == 2
    respond(client, "SR-1003", "1", "Noise", "Metro", "9 AM")
    assert client.get("/api/escalations").json() == [
        {"visit_id": "SR-1002", "reason": "Urgent appliance issue"}]


@pytest.mark.parametrize("text,expected", [
    ("After 3 PM", [16]), ("9 AM to 11 AM", [9]), ("14:00", [14]),
    ("maybe after lunch", []), ("before 1 PM", [9, 11]), ("4 बजे", [16]),
    ("10:30", []), ("11-13", [11]), ("9 AM or 11 AM", []),
])
def test_hours(text, expected):
    assert preferred_windows(text) == expected


def test_faq_grounding(monkeypatch):
    from backend import calls
    from backend.understanding import Provider, FAQAnswer
    from langchain_core.runnables import RunnableLambda

    seen = []
    def generate(payload):
        seen.append(payload)
        return FAQAnswer(answer=payload["policy"] if len(seen) == 1 else "Free repair")

    chain = RunnableLambda(generate)
    monkeypatch.setattr(calls, "build_provider", lambda: Provider("Groq", chain, chain, 7))
    with TestClient(create_app("memory")) as client:
        first = respond(client, "SR-1003", "1", "What is the visit fee?")
        assert first["provider"] == "Groq" and first["faq_source"] == "inspection"
        second = respond(client, "SR-1003", "What is the visit fee?")
        assert second["understanding"] == "fallback" and "₹199" in second["turns"][-1]["text"]
        assert "Free repair" not in second["turns"][-1]["text"]
        assert len(seen) == 2 and second["step"] == "problem"
