"""Questions during a phone call, and after the visit is booked. The booking never changes."""
import pytest
from fastapi.testclient import TestClient

from backend import phone
from backend.main import create_app
from backend.models import MOST_QUESTIONS
from backend.tests.test_phone import ring
from backend.tests.test_schedule import respond, slots

SAY = phone.WORDS["English"]
BOOK = ["1", "speak", "speak", "speak", "1"]
WORDS = ["Motor noise.", "Near Metro gate.", "9 a.m."]


@pytest.fixture
def client():
    with TestClient(create_app("memory")) as session:
        yield session


def booked(client):
    return respond(client, "SR-1003", "1", "Motor noise", "Metro gate", "9 AM")


def ask(client, call, text):
    return client.post("/api/calls/ask", json={"visit_id": call["visit_id"], "version": call["version"], "text": text})


def after(*words):
    """Book a visit by phone, then say these words."""
    return ring(BOOK + ["speak"] * len(words), WORDS + list(words))


def test_answer_after_booking():
    call, said, steps, reviews = after("How much is the inspection?", "No, thank you.")
    assert "Your visit is confirmed for 9 AM to 11 AM. Do you have any questions?" in " ".join(said)
    assert "The inspection fee is 199 rupees. It excludes parts and repairs. Anything else?" in said
    assert said[-1] == "Thank you. Goodbye." and steps[-2:] == ["question", "question"]
    assert call["faq_source"] == "inspection" and call["decision"] == "Confirmed original slot"
    assert call["turns"][-2]["text"] == "How much is the inspection?" and "₹199" in call["turns"][-1]["text"]
    assert not call["handoff"] and not reviews


def test_unknown_question_goes_to_a_person_and_the_booking_stays():
    call, said, _, reviews = after("Is the technician vaccinated?")
    assert said[-1].endswith("I've requested human review. Your booking stays confirmed. Goodbye.")
    assert call["decision"] == "Confirmed original slot" and call["step"] == "done"
    assert reviews == [{"visit_id": "SR-1003", "reason": "Unanswered question"}]


@pytest.mark.parametrize("ending", ["silence", "hang up", "1"])
def test_ending_without_a_question_needs_no_follow_up(monkeypatch, ending):
    monkeypatch.setattr(phone, "PATIENCE", 3)
    call, _, _, reviews = ring([*BOOK, ending], WORDS)
    assert call["decision"] and not call["handoff"] and call["questions"] == 0 and not reviews


@pytest.mark.parametrize("words", ["No", "No, that's all.", "Nothing. Thank you.", "Okay, bye!", "I'm good, thanks."])
def test_words_that_end_the_call(words):
    assert phone.THAT_IS_ALL.fullmatch(words) and phone.usable(words, "question", True)


@pytest.mark.parametrize("words", ["No, how much is it?", "Thank you for what?", "Yes", "Do you accept UPI?"])
def test_words_that_do_not_end_the_call(words):
    assert not phone.THAT_IS_ALL.fullmatch(words) and phone.usable(words, "question", True)


def test_yes_and_unclear_sounds_ask_for_the_question():
    call, said, _, _ = after("Yes, please.", ("um", False), "Can I pay by UPI?")
    assert SAY["ask"] in said and SAY["unheard"] + SAY["ask"] in said
    assert call["faq_source"] == "payment" and call["questions"] == 1


@pytest.mark.parametrize("words, reason", [
    ("There is a burning smell now", "Urgent appliance issue"), ("Do not call me again", "Opt-out"),
    ("I want to talk to a person", "Human requested"), ("Please reschedule", "Human requested"),
    ("How much will the repair cost?", "Unknown repair price")])
def test_safety_and_changes_go_to_a_person(client, words, reason):
    call, before = booked(client), slots(client)
    call = ask(client, call, words).json()
    assert call["handoff"] == reason and call["decision"] and slots(client) == before
    assert client.get("/api/escalations").json() == [{"visit_id": "SR-1003", "reason": reason}]
    restart = {"visit_id": "SR-1003", "restart_version": call["version"]}
    assert client.post("/api/calls/start", json=restart).status_code == (409 if reason == "Opt-out" else 200)


def test_questions_are_limited_and_need_a_booking(client):
    call = respond(client, "SR-1003", "1")
    assert ask(client, call, "What is the visit fee?").status_code == 409
    call = respond(client, "SR-1002", "2")  # Cancelled.
    assert ask(client, call, "What is the visit fee?").status_code == 409
    call = respond(client, "SR-1006", "1", "Motor noise", "Metro gate", "11 AM")
    before = slots(client)
    for _ in range(MOST_QUESTIONS):
        call = ask(client, call, "What is the visit fee?").json()
    assert ask(client, call, "What is the visit fee?").status_code == 409
    assert slots(client) == before and call["questions"] == MOST_QUESTIONS and not call["handoff"]


def test_visit_time_after_booking(client):
    call = ask(client, booked(client), "What time is my technician coming?").json()
    assert "scheduled for tomorrow, 09:00–11:00 IST" in call["turns"][-1]["text"] and not call["handoff"]


def test_the_phone_stops_after_the_last_question():
    call, said, _, _ = after(*["Can I pay by UPI?"] * MOST_QUESTIONS)
    assert said[-1] == "We accept UPI or cash after the visit. Goodbye." and call["questions"] == MOST_QUESTIONS


def test_question_during_the_call():
    """Asked instead of naming the problem. DoorStepAI answers, then repeats its own question."""
    call, said, steps, _ = ring(["1", "speak", "speak", "hang up"], ["How much is AC service?", "Motor noise."])
    assert ("A routine AC service is 599 rupees. It excludes gas refilling, parts and repairs. "
            "What's wrong with your appliance? Please answer after the beep.") in said
    assert steps == ["problem", "problem"] and call["details"] == {"problem": "Motor noise"}
