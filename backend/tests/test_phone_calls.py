"""The Call button, from the dashboard's request to a simulated Exotel. Nobody is rung."""
import asyncio
import base64
import json
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from websockets.asyncio.client import connect

from backend import phone
from backend.exotel import Exotel, ExotelError
from backend.main import create_app
from backend.data import VISITS
from backend.phone_calls import OFFLINE, OLD_PROGRAM, STOPPED, phone_routes
from backend.voice import INSTALL
from backend.tests.test_phone import QUIET, TONE, Ears, Voice

SETTINGS = {"EXOTEL_API_KEY": "key-1", "EXOTEL_API_TOKEN": "token-1", "EXOTEL_SID": "acme1",
            "EXOTEL_NUMBER": "08000000009", "EXOTEL_FLOW_ID": "12345"}


def fake_exotel(status="in-progress", refuse=None):
    """An account in Singapore. Returns the connection and the calls it was asked to place."""
    placed = []

    def reply(request):
        if request.url.host == "api.in.exotel.com":
            return httpx.Response(401)
        if request.method == "POST":
            if refuse:
                return httpx.Response(refuse[0], json={"RestException": {"Message": refuse[1]}})
            placed.append({k: v[0] for k, v in parse_qs(request.content.decode()).items()})
            return httpx.Response(200, json={"Call": {"Sid": "CALL1"}})
        return httpx.Response(200, json={"Call": {"Status": status}} if "CALL1" in request.url.path else {"Calls": []})

    return Exotel(SETTINGS, "9800000001", httpx.MockTransport(reply)), placed


def press_call(exotel, start=None, words=(), visit="SR-1008", problem="", hindi=""):
    """Press Call, then answer as the customer when `start` is given. Returns the visit and the button's state."""
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app("memory")), base_url="http://app") as http:
            async def state():
                return (await http.get(f"/api/phone/{visit}")).json()

            async def wait_for(*statuses):
                while (now := await state())["status"] not in statuses:
                    await asyncio.sleep(0.02)
                return now

            voice, outgoing = Voice(), phone.Outgoing(http, exotel, problem, pause=0.05, hindi_problem=hindi)
            async with phone.phone_server("/secret", "9800000001", None, {"English": voice, "Hindi": voice}, Ears(*words), outgoing) as server:
                asking = asyncio.create_task(outgoing.run())
                while (await state())["reason"] == OFFLINE:
                    await asyncio.sleep(0.02)
                pressed = await http.post("/api/phone/call", json={"visit_id": visit})
                if start and pressed.status_code == 200:
                    await wait_for("ringing")
                    while not outgoing.sid:
                        await asyncio.sleep(0.02)
                    await talk(server.sockets[0].getsockname()[1], start)
                now = await wait_for("ended", "no_answer", "failed") if pressed.status_code == 200 else pressed.json()
                asking.cancel()
            return (await http.get(f"/api/calls/{visit}")).json(), now, voice.said

    return asyncio.run(asyncio.wait_for(run(), 20))


async def talk(port, start):
    """Choose English, press 3, say the three details, then accept the time with 1."""
    async with connect(f"ws://127.0.0.1:{port}/secret", proxy=None) as socket:
        async def send(event, **body):
            await socket.send(json.dumps({"event": event, "stream_sid": "S", **body}))

        await send("start", start={"stream_sid": "S", **start})
        replies = iter(["1", "3", "speak", "speak", "speak", "1", "1"])  # A key also ends the questions.
        async for raw in socket:
            message = json.loads(raw)
            if message["event"] != "mark":
                continue
            await send("mark", mark=message["mark"])
            await asyncio.sleep(0.02)
            reply = next(replies, None)
            if reply == "speak":
                for sound in [TONE] * 8 + [QUIET] * 17:
                    await send("media", media={"payload": base64.b64encode(sound).decode()})
            elif reply:
                await send("dtmf", dtmf={"digit": reply})


@pytest.mark.parametrize("start", [
    {"call_sid": "CALL1", "from": "08000000009", "to": "09800000001"},  # Exotel's number is the caller.
    {"call_sid": "CALL1", "from": "09800000001", "to": "08000000009"},  # The phone we rang is the caller.
    {"call_sid": "CALL1"},
    {"from": "08000000009", "to": "+919800000001"},
])
def test_answered_call_books_the_chosen_visit(start):
    exotel, placed = fake_exotel()
    call, now, said = press_call(exotel, start, ["Motor noise.", "Near Metro gate.", "4 PM to 6 PM"])
    assert call["visit_id"] == "SR-1008" and call["step"] == "done" and not call["handoff"]
    assert now["status"] == "ended" and "4 PM to 6 PM. Do you have any questions?" in said[-2]
    assert len(placed) == 1 and placed[0]["From"] == "09800000001" and placed[0]["CallerId"] == "08000000009"
    assert placed[0]["Url"].endswith("/acme1/exoml/start_voice/12345")


@pytest.mark.parametrize("status", ["busy", "no-answer"])
def test_unanswered_call_opens_a_follow_up(status):
    call, now, said = press_call(fake_exotel(status)[0])
    assert call["handoff"] == "No answer" and now["status"] == "no_answer" and not said
    assert now["reason"] == ""  # It can be tried again.


@pytest.mark.parametrize("exotel,words", [
    (fake_exotel(refuse=(403, "Call to 09800000001 from acme1 not permitted. KYC pending"))[0],
     "Exotel refused the call: Call to [number] from [hidden] not permitted. KYC pending"),
    (fake_exotel("failed")[0], "Exotel couldn't complete the call."),
    (fake_exotel("completed")[0], "Check the link in the Voicebot applet."),
])
def test_failed_call_leaves_the_visit_unchanged(exotel, words):
    call, now, _ = press_call(exotel)
    assert call["version"] == 0 and now["status"] == "failed" and words in now["message"]


def test_missing_settings_are_explained():
    exotel, problem = asyncio.run(phone.prepare_calls({**SETTINGS, "EXOTEL_SID": ""}, "9800000001"))
    assert exotel is None and "EXOTEL_SID" in problem and "EXOTEL_NUMBER" not in problem
    call, refused, _ = press_call(None, problem=problem)
    assert refused == {"detail": problem} and call["version"] == 0


def test_wrong_key_is_explained():
    exotel = Exotel(SETTINGS, "9800000001", httpx.MockTransport(lambda request: httpx.Response(401)))
    with pytest.raises(ExotelError, match="did not accept the API key"):
        asyncio.run(exotel.login())


def test_button_explains_why_it_is_disabled():
    with TestClient(create_app("memory")) as app:
        def reason(visit):
            return app.get(f"/api/phone/{visit}").json()["reason"]

        def text(visit, *replies):
            call = app.post("/api/calls/start", json={"visit_id": visit}).json()
            for reply in replies:
                call = app.post("/api/calls/respond", json={"visit_id": visit, "version": call["version"], "text": reply}).json()

        assert reason("SR-1008") == OFFLINE
        assert app.post("/api/phone/call", json={"visit_id": "SR-1008"}).status_code == 409
        app.post("/api/phone/next", json={})
        assert reason("SR-1008") == ""
        hindi = next(v.id for v in VISITS.values() if v.language == "Hindi")
        assert reason(hindi) == OLD_PROGRAM  # A program from before Hindi calls doesn't mention Hindi.
        app.post("/api/phone/next", json={"hindi_problem": INSTALL})
        assert reason(hindi) == INSTALL and reason("SR-1008") == ""
        app.post("/api/phone/next", json={"hindi_problem": ""})
        assert reason(hindi) == ""
        assert reason("SR-1001") == ""  # The call asks for a language, so none needs to be saved.
        text("SR-1008", "2")
        assert "finished" in reason("SR-1008")
        text("SR-1009", "Do not call me again")
        assert "asked not to be called" in reason("SR-1009")
        text("SR-1003", "human")
        assert "reviewing" in reason("SR-1003")
        assert app.get("/api/phone/SR-9999").status_code == 404


def test_one_call_at_a_time_and_a_stopped_program():
    now, app = [100.0], FastAPI()
    app.middleware("http")(demo)
    app.include_router(phone_routes(VISITS, {}, set(), clock=lambda: now[0]))
    with TestClient(app) as client:
        client.post("/api/phone/next", json={})
        assert client.post("/api/phone/call", json={"visit_id": "SR-1008"}).json()["status"] == "waiting"
        assert "on a call" in client.get("/api/phone/SR-1003").json()["reason"]
        assert client.post("/api/phone/next", json={}).json() == {"id": 1, "visit_id": "SR-1008"}
        assert client.post("/api/phone/next", json={}).json() == {"id": None}  # Never dialled twice.
        now[0] += 11
        assert client.get("/api/phone/SR-1008").json() == {"reason": OFFLINE, "status": "failed", "message": STOPPED}
        assert client.post("/api/phone/progress", json={"id": 1, "status": "answered"}).status_code == 409


async def demo(request, call_next):
    request.state.demo = True
    return await call_next(request)
