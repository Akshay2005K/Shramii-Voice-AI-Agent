"""Everyday wordings of the test cases, and prices. Groq is off, so these use the local rules."""
import pytest

from backend.faq import retrieve
from backend.agent import slot_request
from backend.prices import APPLIANCES, PROBLEMS
from backend.tests.test_agent import client, conversation  # noqa: F401

DETAILS = ["3", "Motor noise", "Metro gate"]


@pytest.mark.parametrize("words", ["Can I get the 11 AM slot?", "Is 11 AM available?", "Can you come at 11 AM?",
                                   "What about 11 AM?", "11 AM?", "क्या 11 बजे आ सकते हैं?", "kya 11 baje aa sakte hain?"])
def test_full_slot_asked_as_a_question(client, words):  # noqa: F811
    call = conversation(client, *DETAILS, words)
    assert call["offer_hours"] == [14, 16] and not call["handoff"]
    assert call["reason"].startswith("Requested slot full")


def test_free_slot_asked_as_a_question(client):  # noqa: F811
    call = conversation(client, *DETAILS, "Can you come at 4 PM?")
    assert call["decision"].startswith("Moved to preferred time") and call["step"] == "done"


def test_time_question_before_the_menu_is_answered(client):  # noqa: F811
    call = conversation(client, "Can you come at 4 PM instead?")
    assert call["choice"] == "reschedule" and call["step"] == "problem" and "4 PM" in call["details"]["time"]


@pytest.mark.parametrize("words", ["Why did nobody come at 11 AM?", "It started at 11 AM", "Did the technician visit at 9 AM?",
                                   "What does the 11 AM slot cost?"])
def test_not_a_time_request(words):
    assert not slot_request(words)


@pytest.mark.parametrize("before", [[], ["1"], ["1", "Motor noise"]])
@pytest.mark.parametrize("words, reply", [("Come sometime after lunch, maybe", "exact two-hour slot"),
                                          ("शायद दोपहर के बाद", "दो घंटे का सही स्लॉट")])
def test_vague_time_said_early(client, before, words, reply):  # noqa: F811
    call = conversation(client, *before, words)
    assert reply in call["turns"][-1]["text"] and not call["handoff"]
    assert "time" not in call["details"] and call["reason"].startswith("No exact time given")


def test_burning_smell_gets_safety_advice(client):  # noqa: F811
    assert "switch it off" in conversation(client, "There is a burning smell from the appliance")["turns"][-1]["text"]


@pytest.mark.parametrize("replies, reason", [
    (["7"], "Wrong key 7. Menu repeated"),
    (["1", "Actually, I will not be home"], "Customer won't be home, so switched to rescheduling. Asked for the problem"),
    (DETAILS, "Noted the landmark. Asked for a time slot"),
    ([*DETAILS, "Come sometime after lunch, maybe"], "No exact time given. Asked for a two-hour slot"),
    (["How much will the repair cost?"], "Unknown repair price")])
def test_every_reply_has_a_reason(client, replies, reason):  # noqa: F811
    assert conversation(client, *replies)["reason"] == reason


@pytest.mark.parametrize("words", ["How much does it cost?", "How much does it costs ?", "What will it cost?", "How much?",
                                   "कितना पैसा लगेगा?", "कितना खर्च आएगा?", "kitna paisa lagega?"])
def test_general_price(client, words):  # noqa: F811
    call = conversation(client, words)
    assert call["faq_source"] == "general price" and "₹199" in call["turns"][-1]["text"] and not call["handoff"]


@pytest.mark.parametrize("words", ["How much will the repair cost?", "What is the repair cost?", "मरम्मत में कितने पैसे लगेंगे",
                                   "मरम्मत का कितना खर्च आएगा?", "How much to replace the compressor, it's not cooling?",
                                   "How much to fix the broken door?", "How much to fix a leaking geyser?"])
@pytest.mark.parametrize("before", [[], ["1", "The fridge is not cooling"]])
def test_unknown_price_goes_to_a_human(client, before, words):  # noqa: F811
    call = conversation(client, *before, words)
    assert call["handoff"] in {"Unknown repair price", "Unanswered question"} and "₹" not in call["turns"][-1]["text"]


@pytest.mark.parametrize("appliance", APPLIANCES)
def test_listed_prices(appliance):
    item = APPLIANCES[appliance]
    for problem, price in item["prices"].items():
        english = f"How much to fix {item['english']} {PROBLEMS[problem]['english']}?"
        assert f"₹{price}." in retrieve(english, "English")[1]
    for name in item["words"].replace("\\", "").split("|"):
        assert f"₹{item['prices'].get('leaking') or item['prices']['noise']}" in retrieve(
            f"{name} {'leaking' if 'leaking' in item['prices'] else 'noise'}, how much?", "Hindi")[1]


@pytest.mark.parametrize("words, price", [("How much if it is not cooling?", 1299), ("ठंडा नहीं कर रहा, कितना खर्च आएगा?", 1299),
                                          ("फ्रिज से पानी टपक रहा है, कितने पैसे लगेंगे?", 599)])
def test_the_booked_appliance_is_used(client, words, price):  # noqa: F811
    call = conversation(client, words)
    assert call["faq_source"] == "repair price list" and f"₹{price}" in call["turns"][-1]["text"]


@pytest.mark.parametrize("words", ["AC is leaking", "The fridge is not cooling", "एसी से पानी टपक रहा है", "It makes too much noise"])
def test_reporting_a_problem_is_not_a_price_question(client, words):  # noqa: F811
    call = conversation(client, "1", words)
    assert call["details"]["problem"] == words and "₹" not in call["turns"][-1]["text"]


def test_model_calling_a_time_request_a_question_changes_nothing(monkeypatch):
    from fastapi.testclient import TestClient
    from langchain_core.runnables import RunnableLambda
    from backend import calls
    from backend.main import create_app
    from backend.understanding import ConversationalTurn, Provider

    def answer(_):
        return ConversationalTurn(intent="question", language="English", problem=None, landmark=None, time="11 AM")
    chain = RunnableLambda(answer)
    monkeypatch.setattr(calls, "build_provider", lambda: Provider("Groq", chain, chain, 1))
    with TestClient(create_app("memory")) as session:
        first = conversation(session, "Can I get the 11 AM slot?")
        assert first["choice"] == "reschedule" and "11 AM" in first["details"]["time"]


@pytest.mark.parametrize("visit, words, full, price", [
    ("SR-1003", ["Motor noise.", "Near Metro gate.", "Can I get the 11 AM slot?", "4 p.m.", "How much does it cost?"],
     "is full tomorrow", "The inspection fee is 199 rupees."),
    ("SR-1002", ["एसी ठंडा नहीं कर रहा है।", "मेट्रो स्टेशन के पास।", "क्या ग्यारह बजे आ सकते हैं?", "शाम चार बजे।",
                 "कितना पैसा लगेगा?"], "भर चुका है", "जाँच शुल्क 199 रुपये है।")])
def test_time_and_price_questions_by_phone(visit, words, full, price):
    from backend.tests.test_phone import ring
    call, said, _, reviews = ring(["3", "speak", "speak", "speak", "1", "speak", "1", "speak"], words, visit=visit)
    assert any(full in s for s in said) and any(price in s for s in said)
    assert call["decision"].startswith("Moved to preferred time") and not reviews
