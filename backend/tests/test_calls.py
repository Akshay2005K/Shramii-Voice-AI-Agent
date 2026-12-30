import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.dialogue import detect_language, has_time
from backend.main import create_app


@pytest.fixture
def client():
    with TestClient(create_app("memory")) as session:
        yield session


def start(client, visit_id="SR-1001", **extra):
    response = client.post("/api/calls/start", json={"visit_id": visit_id, **extra})
    assert response.status_code == 200
    return response.json()


def respond(client, call, text, status=200):
    response = client.post("/api/calls/respond", json={
        "visit_id": call["visit_id"], "version": call["version"], "text": text,
    })
    assert response.status_code == status, response.text
    return response.json()


def test_preview_start_resume_and_restart(client):
    url = "/api/calls/SR-1001"
    preview = client.get(url).json()
    assert preview["version"] == 0
    assert "नमस्ते" in preview["turns"][0]["text"]
    assert "English" in preview["turns"][0]["text"]
    first = start(client)
    assert first["version"] == 1
    for text in ["1", "OK", "Hindi or English", "BTM Layout", "Not Hindi"]:
        first = respond(client, first, text)
        assert first["language"] is None and first["choice"] is None
    chosen = respond(client, first, "Hindi mein baat kijiye")
    assert chosen["language"] == "Hindi" and chosen["source"] == "Requested"
    assert client.get(url).json() == chosen == start(client)
    restart = start(client, restart_version=chosen["version"])
    assert restart["version"] == chosen["version"] + 1
    assert restart["language"] is None and len(restart["turns"]) == 1
    respond(client, chosen, "1", 409)


def test_address_interruption_and_bilingual_completion(client):
    call = start(client, "SR-1003")
    assert call["source"] == "Booking" and "Press 1" in call["turns"][0]["text"]
    call = respond(client, call, "1")
    call = respond(client, call, "My fridge is leaking")
    call = respond(client, call, "हिंदी में बात कीजिए")
    assert call["step"] == "landmark" and call["choice"] == "confirm"
    assert call["details"] == {"problem": "My fridge is leaking"}
    assert "घर" in call["turns"][-1]["text"]
    landmark = "kalikambha devi ke sannidhi hai"
    call = respond(client, call, landmark)
    call = respond(client, call, "mere address tumko patha hai kya?")
    answer = call["turns"][-1]["text"]
    assert "पूरा पता" in answer and landmark in answer and "Banashankari" in answer
    assert "किस समय" in answer and call["step"] == "time"
    for text in ["maybe after lunch", "ok", "Do you have a slot at 4 PM?", "25:90"]:
        call = respond(client, call, text)
        assert call["step"] == "time" and "time" not in call["details"]
    call = respond(client, call, "After 3 PM")
    assert call["language"] == "English" and call["step"] == "done"
    assert call["details"] == {"problem": "My fridge is leaking", "landmark": landmark, "time": "After 3 PM"}
    respond(client, call, "2", 409)


def test_reschedule_with_mixed_language_and_neutral_landmark(client):
    call = start(client, "SR-1002")
    assert "दबाएँ" in call["turns"][0]["text"]
    call = respond(client, call, "7")
    assert call["step"] == "menu" and call["choice"] is None
    call = respond(client, call, "३")
    call = respond(client, call, "Do you know my address")
    assert call["step"] == "problem" and "full address" in call["turns"][-1]["text"]
    call = respond(client, call, "Mera AC cooling nahi kar raha hai")
    assert call["source"] == "Detected" and call["choice"] == "reschedule"
    call = respond(client, call, "क्या आपको मेरा पता मालूम है")
    assert call["step"] == "landmark" and "मशहूर जगह" in call["turns"][-1]["text"]
    call = respond(client, call, "Jayanagar Metro")
    assert call["language"] == "Hindi"
    call = respond(client, call, "कल सुबह दस बजे")
    assert call["step"] == "time" and not call["handoff"]
    assert "स्लॉट" in call["turns"][-1]["text"]
    call = respond(client, call, "शाम चार बजे")
    assert call["step"] == "done"


def test_validation_and_conflicts(client):
    assert client.get("/api/calls/SR-9999").status_code == 404
    assert client.post("/api/calls/start", json={"visit_id": "SR-9999"}).status_code == 404
    assert client.post("/api/calls/start", json={"visit_id": "bad"}).status_code == 422
    respond(client, {"visit_id": "SR-1002", "version": 1}, "1", 409)
    call = start(client, "SR-1002")
    for invalid in ["  ", "x" * 501, None, 1]:
        respond(client, call, invalid, 422)
    assert client.post("/api/calls/respond", json={
        "visit_id": "SR-1002", "version": 1, "step": "done", "text": "1",
    }).status_code == 422
    cancelled = respond(client, call, "२")
    assert cancelled["step"] == "cancelled"
    respond(client, call, "1", 409)
    assert client.get("/api/calls/SR-1002").json() == cancelled


def test_socket_receives_snapshots_for_its_visit_only(client):
    with client.websocket_connect("/api/ws/calls/SR-1003", headers={"origin": "http://localhost:5173"}) as ws:
        assert ws.receive_json()["version"] == 0
        start(client, "SR-1002")
        first = start(client, "SR-1003")
        assert ws.receive_json() == first
        update = respond(client, first, "1")
        assert ws.receive_json() == update
    with client.websocket_connect("/api/ws/calls/SR-1003") as restored:
        assert restored.receive_json() == update
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/ws/calls/SR-1003", headers={"origin": "https://example.org"}):
            pytest.fail("Unexpected browser origin was accepted")


@pytest.mark.parametrize("text, expected", [
    ("English mein bolo", "English"), ("अंग्रेज़ी में बात कीजिए", "English"),
    ("Please speak Hindi", "Hindi"), ("Hindi mein baat kijiye", "Hindi"),
    ("नमस्ते", "Hindi"), ("Hello", "English"), ("Near the metro station", "English"),
    ("मेरा एसी काम नहीं कर रहा है", "Hindi"), ("10–12", None),
])
def test_detection(text, expected):
    assert detect_language(text)[0] == expected


def test_time_validation():
    for text in ["10–12", "10 AM to 12 PM", "3pm", "14:30", "shaam 4 baje", "११ बजे", "सुबह ९ से ११ बजे"]:
        assert has_time(text), text
    for text in ["tomorrow", "near gate 3", "99 PM", "सुबह", "nahi pata", "25:90"]:
        assert not has_time(text), text
