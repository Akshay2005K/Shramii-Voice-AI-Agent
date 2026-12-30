import pytest
from fastapi.testclient import TestClient

from backend import semantic
from backend.faq import retrieve
from backend.main import create_app
from backend.scheduling import nearest_window


@pytest.fixture
def client():
    with TestClient(create_app("memory")) as session:
        yield session


def reply(client, text, visit="SR-1008"):
    current = client.post("/api/calls/start", json={"visit_id": visit}).json()
    return client.post("/api/calls/respond", json={
        "visit_id": visit, "version": current["version"], "text": text,
    }).raise_for_status().json()


def offer(client, choice="1", visit="SR-1008"):
    reply(client, choice, visit)
    reply(client, "There is a power issue now", visit)
    return reply(client, "Near Jayadeva Hospital, you can come at 1pm", visit)


def test_offer_requires_confirmation(client):
    before = client.get("/api/schedule").json()
    call = offer(client)
    assert call["suggested_hour"] == 14 and "time" not in call["details"]
    assert call["details"]["landmark"] == "Near Jayadeva Hospital"
    assert all(word in call["turns"][-1]["text"] for word in ("Jayadeva", "1pm", "current booking", "14:00"))
    assert client.get("/api/schedule").json() == before
    accepted = reply(client, "Yes")
    assert accepted["decision"] == "Confirmed original slot" and accepted["suggested_hour"] is None


def test_decline_or_interruption_expires_offer(client):
    assert offer(client, "3")["suggested_hour"] == 16
    assert reply(client, "How can I pay?")["suggested_hour"] is None
    assert reply(client, "Yes")["step"] == "time"
    assert reply(client, "1 PM")["suggested_hour"] == 16
    declined = reply(client, "No thanks")
    assert declined["suggested_hour"] is None and declined["offer_hours"] == [16]
    assert reply(client, "1 PM")["suggested_hour"] is None  # The list stays open instead.
    assert reply(client, "4 PM")["step"] == "done"


def test_offer_rechecks_live_capacity(client):
    for visit in ("SR-1003", "SR-1006"):
        assert offer(client, "3", visit)["suggested_hour"] == 14
    assert not reply(client, "Yes", "SR-1003")["handoff"]
    late = reply(client, "Yes", "SR-1006")
    assert late["step"] == "time" and 14 not in late["offer_hours"] and late["offer_hours"]


def test_closest_slot():
    assert nearest_window("1 PM", [9, 14, 16], 9) == 14
    assert nearest_window("3 PM", [14, 16], 16) == 16
    assert nearest_window("1 PM", [], 14) is None


@pytest.mark.parametrize("question,topic", [
    ("Is there a surcharge if I move my appointment?", "rescheduling"),
    ("How do I settle my bill?", "payment"),
    ("Do I owe anything for the technician just looking at it?", "inspection"),
    ("कौन सा समय खाली है?", "slots"),
])
def test_paraphrases_without_weights(monkeypatch, question, topic):
    monkeypatch.setattr(semantic, "encoder", lambda: None)
    assert retrieve(question, "English", semantic=True)[0] == topic


def test_semantic_retrieval_and_abstention(client, monkeypatch):
    class Encoder:
        def scores(self, text):
            return dict(inspection=0.19, payment=0.88, slots=0.1, rescheduling=0.15)
    monkeypatch.setattr(semantic, "encoder", Encoder)
    reply(client, "1")
    answer = reply(client, "Which tender do you take?")
    assert answer["faq_source"] == "payment" and answer["step"] == "problem"
    assert "UPI" in answer["turns"][-1]["text"]
    assert reply(client, "How much will the repair cost?")["handoff"] == "Unknown repair price"


def test_mixed_retrieval_rejects_ambiguous_scores(monkeypatch):
    monkeypatch.setattr("backend.faq.semantic_scores", lambda text: dict(
        inspection=0.81, payment=0.16, slots=0.78, rescheduling=0.13))
    assert retrieve("What about an appointment?", "English", semantic=True) is None


def test_cancellation_fee_is_not_the_inspection_charge():
    source, answer = retrieve("Is there a fee to cancel a visit?", "English", semantic=True)
    assert source == "cancellation" and "199" not in answer


@pytest.mark.parametrize("question,topic", [
    ("What are your working hours?", "hours"), ("Which areas do you cover?", "areas"),
    ("How long will the repair take?", "duration"), ("How much is AC service?", "ac_service"),
    ("What does water purifier servicing cost?", "purifier_service"),
    ("रद्द करने के कितने पैसे लगेंगे", "cancellation"),
])
def test_price_list_entries(question, topic):
    assert retrieve(question, "English", semantic=True)[0] == topic


@pytest.mark.parametrize("text", [
    "How much to fix my AC?", "How much does a new compressor cost?", "How much for washing machine service?",
    "Do you give refunds if I cancel?", "AC service needed", "Near the service area office",
])
def test_unlisted_prices_and_plain_replies_do_not_match(text):
    assert retrieve(text, "English", semantic=True) is None


def test_groq_acknowledgement_uses_only_saved_fields(monkeypatch):
    from backend import calls
    from backend.understanding import ConversationalTurn, Provider
    from langchain_core.runnables import RunnableLambda

    def generate(payload):
        assert payload["context"]["recent_turns"]
        text = payload["reply"]
        first = text == "Motor noise"
        return ConversationalTurn(intent="details", language="English", time=None,
                                  problem=text if first else None, landmark=None if first else text,
                                  acknowledgement="Thanks, I've recorded [problem]." if first
                                  else "Your visit at [landmark] is guaranteed for 4 PM.")

    chain = RunnableLambda(generate)
    monkeypatch.setattr(calls, "build_provider", lambda: Provider("Groq", chain, chain, 1))
    with TestClient(create_app("memory")) as session:
        reply(session, "1")
        first = reply(session, "Motor noise")
        assert "Thanks, I've recorded Motor noise." in first["turns"][-1]["text"]
        second = reply(session, "Near Metro gate")
        assert "guaranteed" not in second["turns"][-1]["text"]
        assert second["step"] == "time" and "Near Metro gate" in second["turns"][-1]["text"]
