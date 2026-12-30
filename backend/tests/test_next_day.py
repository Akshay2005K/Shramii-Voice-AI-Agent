"""Free slots are offered in the call: tomorrow's first, then the day after, then a human."""
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from backend.dialogue import day_name, opening, refuses
from backend.main import create_app
from backend.scheduling import Board, ScheduleChanged
from backend.tests.test_schedule import decide, respond, slots

ASK = ("3", "Motor noise", "Metro gate")


@pytest.fixture
def client():
    with TestClient(create_app("memory")) as session:
        yield session


def more(client, visit_id, *answers):
    for answer in answers:
        call = client.get(f"/api/calls/{visit_id}").json()
        response = client.post("/api/calls/respond", json={
            "visit_id": visit_id, "version": call["version"], "text": answer})
        assert response.status_code == 200, response.text
    return response.json()


def next_day(client):
    first = min(slot["service_date"] for slot in slots(client).values())
    return (date.fromisoformat(first) + timedelta(days=1)).isoformat()


@pytest.mark.parametrize("choice, hour", [("1", 14), ("2", 16), ("2 PM", 14), ("16:00", 16), ("tomorrow 4 PM", 16)])
def test_choose_from_tomorrow(client, choice, hour):
    day = slots(client)["SR-1003"]["service_date"]
    call = respond(client, "SR-1003", *ASK, "11 AM", choice)
    slot = slots(client)["SR-1003"]
    assert (slot["hour"], slot["service_date"], call["step"]) == (hour, day, "done")
    assert call["offer_hours"] == [] and "SR-2001" in slots(client)


@pytest.mark.parametrize("refusal", ["3", "None of these", "No", "that doesn't suit me", "the next day", "another day please",
                                     "day after tomorrow", "I won't be home tomorrow", "नहीं", "कोई नहीं"])
def test_move_to_the_next_day(client, refusal):
    day = next_day(client)
    call = respond(client, "SR-1003", *ASK, "11 AM", refusal)
    assert (call["offer_date"], call["offer_hours"], call["step"]) == (day, [9, 11, 14, 16], "time")
    call = more(client, "SR-1003", "2")
    after = slots(client)
    assert (after["SR-1003"]["hour"], after["SR-1003"]["service_date"]) == (11, day)
    assert day_name(date.fromisoformat(day), call["language"]) in call["turns"][-1]["text"]
    assert after["SR-2001"]["hour"] == 9 and after["SR-2001"]["service_date"] < day  # Tomorrow's slot is reused.
    visit = next(v for v in client.get("/api/visits").json() if v["id"] == "SR-1003")
    assert (visit["hour"], visit["service_date"]) == (11, day)
    assert not client.get("/api/escalations").json()


def test_nothing_suits(client):
    before = slots(client)
    call = respond(client, "SR-1003", *ASK, "11 AM", "none of these", "5")
    assert call["handoff"] == "No suitable slot" and call["step"] == "done"
    assert "tomorrow 09:00–11:00 IST, stays as it is" in call["turns"][-1]["text"]
    assert slots(client) == before
    assert client.get("/api/escalations").json() == [{"visit_id": "SR-1003", "reason": "No suitable slot"}]


def test_hindi(client):
    call = respond(client, "SR-1003", "Hindi", "3", "मोटर से आवाज़ आ रही है", "मेट्रो गेट के पास", "11 बजे")
    assert "2 PM" not in call["turns"][-1]["text"] and "14:00–16:00 के लिए 1" in call["turns"][-1]["text"]
    call = more(client, "SR-1003", "इनमें से कोई नहीं")
    assert call["offer_date"] == next_day(client) and "दबाएँ" in call["turns"][-1]["text"]
    call = more(client, "SR-1003", "4 बजे")
    assert slots(client)["SR-1003"]["hour"] == 16 and call["step"] == "done"


def test_live_updates_carry_the_offered_day(client):
    """The page's live channels must stay open while a date is on offer and after it is booked."""
    day = next_day(client)
    respond(client, "SR-1003", *ASK)
    with client.websocket_connect("/api/ws/calls/SR-1003") as page, client.websocket_connect("/api/ws/roster") as board:
        assert page.receive_json()["step"] == "time" and board.receive_json()["type"] == "roster.refresh"
        for answer in ("11 AM", "next day", "2"):
            saved = more(client, "SR-1003", answer)
            assert page.receive_json() == saved == client.get("/api/calls/SR-1003").json()
        assert saved["step"] == "done" and saved["offer_date"] == day
        assert board.receive_json()["type"] == "roster.refresh"
    with client.websocket_connect("/api/ws/calls/SR-1003") as page:  # A page opened later.
        assert page.receive_json() == saved


@pytest.mark.parametrize("words", ["day after tomorrow 9 AM", "9 AM the next day", "9 AM on the day after tomorrow"])
def test_ask_for_the_next_day_directly(client, words):
    day = next_day(client)
    respond(client, "SR-1003", *ASK, words)
    slot = slots(client)["SR-1003"]
    assert (slot["hour"], slot["service_date"]) == (9, day)


def test_a_moved_visit_can_come_back(client):
    day = next_day(client)
    respond(client, "SR-1003", *ASK, "day after tomorrow 4 PM")
    version = client.get("/api/calls/SR-1003").json()["version"]
    call = client.post("/api/calls/start", json={"visit_id": "SR-1003", "restart_version": version}).json()
    assert "your visit on " + day_name(date.fromisoformat(day), "English") in call["turns"][0]["text"] or not call["language"]
    waiting = client.get("/api/waitlist").json()
    more(client, "SR-1003", *ASK, "tomorrow 2 PM")
    slot = slots(client)["SR-1003"]
    assert slot["hour"] == 14 and slot["service_date"] < day
    assert client.get("/api/waitlist").json() == waiting  # They wait for tomorrow, not the day after.


def test_unclear_replies_repeat_the_list(client):
    respond(client, "SR-1003", *ASK, "11 AM")
    for words in ("7", "Yes", "maybe 4 PM", "9 AM or 4 PM", "How can I pay?"):
        call = more(client, "SR-1003", words)
        assert call["offer_hours"] == [14, 16] and "press 1 for 14:00–16:00" in call["turns"][-1]["text"], words
    assert slots(client)["SR-1003"]["hour"] == 9


def test_keys_never_cancel_while_slots_are_offered(client):
    respond(client, "SR-1003", *ASK, "11 AM", "between 9 AM and 10 AM", "2")
    assert slots(client)["SR-1003"]["hour"] == 16


def test_keep_the_original_after_all(client):
    call = respond(client, "SR-1003", *ASK, "11 AM", "9 AM")
    assert call["decision"] == "Confirmed original slot" and slots(client)["SR-1003"]["finalized"]


def test_safety_comes_before_the_offer(client):
    call = respond(client, "SR-1003", *ASK, "11 AM", "there is smoke")
    assert call["handoff"] == "Urgent appliance issue"


def test_two_customers_cannot_take_one_slot(client):
    for visit in ("SR-1003", "SR-1006"):
        respond(client, visit, *ASK, "11 AM" if visit == "SR-1003" else "9 AM")
    more(client, "SR-1003", "2 PM")
    late = more(client, "SR-1006", "2 PM")
    assert late["step"] == "time" and 14 not in late["offer_hours"]
    slots(client)  # Checks that no technician has two visits at once.


def test_stale_offer_cannot_commit():
    board = Board.demo()
    plans = [decide(board, visit, *ASK, "day after tomorrow 9 AM") for visit in ("SR-1003", "SR-1006")]
    board.commit(plans[0])
    with pytest.raises(ScheduleChanged):
        board.commit(plans[1])


def test_a_full_day_goes_straight_to_the_next():
    board = Board.demo()
    day = board.days[0]
    taken = {(s.hour, s.technician_id) for s in board.slots.values()}
    row = next(iter(board.slots.values()))
    for hour in (9, 11, 14, 16):
        for tech in board.technicians:
            if (hour, tech) not in taken:
                board.slots[f"X-{hour}{tech}"] = row.model_copy(update=dict(visit_id=f"X-{hour}{tech}", hour=hour, technician_id=tech))
    plan = decide(board, "SR-1003", *ASK, "11 AM")
    assert plan.offer_date == day + timedelta(days=1) and "Nothing else is free tomorrow" in plan.reply


def test_repeated_requests_end_with_a_human(client):
    call = respond(client, "SR-1003", *ASK, *["11 AM"] * 5)
    assert call["handoff"] == "No suitable slot"


@pytest.mark.parametrize("text, expected", [
    ("no", True), ("No, thanks.", True), ("none of these", True), ("neither works", True), ("koi nahi", True),
    ("no 4 PM", False), ("not 2, 4 PM", False), ("noon", False), ("yes", False), ("4 PM", False)])
def test_refusal_words(text, expected):
    assert refuses(text) is expected
