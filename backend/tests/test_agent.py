import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


@pytest.fixture
def client(monkeypatch):
    with TestClient(create_app("memory")) as session:
        yield session


def conversation(client, *replies):
    visit = {"visit_id": "SR-1003"}
    call = client.post("/api/calls/start", json=visit).json()
    for reply in replies:
        result = client.post("/api/calls/respond", json={**visit, "version": call["version"], "text": reply})
        assert result.status_code == 200, result.text
        call = result.json()
    return call


@pytest.mark.parametrize("reply,reason", [
    ("[no answer]", "No answer"),
    ("There's a burning smell from the machine", "Urgent appliance issue"),
    ("जलने की गंध आ रही है", "Urgent appliance issue"),
    ("How much will the repair cost?", "Unknown repair price"),
    ("Please do not call me again", "Opt-out"),
    ("human", "Human requested"),
])
def test_review(client, reply, reason):
    call = conversation(client, reply)
    assert call["step"] == "done" and call["handoff"] == reason
    assert call["details"] == {}
    assert client.get("/api/escalations").json() == [{"visit_id": "SR-1003", "reason": reason}]
    if reason == "Opt-out":
        assert client.post("/api/calls/start", json={"visit_id": "SR-1003", "restart_version": 2}).status_code == 409


@pytest.mark.parametrize("reply,reason", [
    ("It smells of burning plastic", "Urgent appliance issue"),
    ("It caught fire", "Urgent appliance issue"),
    ("I got an electric shock from it", "Urgent appliance issue"),
    ("फ्रिज से करंट लग रहा है", "Urgent appliance issue"),
    ("machine mein aag lag gayi", "Urgent appliance issue"),
    ("Don't call again", "Opt-out"), ("Remove my number", "Opt-out"),
    ("मेरा नंबर हटा दो", "Opt-out"), ("dobara call mat karna", "Opt-out"),
])
def test_reworded_safety_and_opt_out(client, reply, reason):
    call = conversation(client, "1", reply)
    assert call["handoff"] == reason and call["details"] == {}


@pytest.mark.parametrize("reply", ["Actually I wont be home", "I am not going to be home tomorrow",
                                   "Nobody will be home", "मैं घर पर नहीं रहूँगा"])
def test_reworded_absence(client, reply):
    call = conversation(client, "1", reply)
    assert call["choice"] == "reschedule" and call["details"] == {}


@pytest.mark.parametrize("reply", ["The shock absorber is broken", "Don't call before 5, motor noise"])
def test_similar_words_are_not_escalated(client, reply):
    assert not conversation(client, "1", reply)["handoff"]


def test_filler_is_not_a_problem(client):
    call = conversation(client, "1", "hmm")
    assert call["details"] == {} and call["clarification_count"] == 1


def test_confirmation_waits_for_details(client):
    call = conversation(client, "1")
    assert "once I have a few details" in call["turns"][-1]["text"] and call["decision"] is None
    dropped = conversation(client, "Motor noise", "[no answer]")
    assert dropped["handoff"] == "Details incomplete" and dropped["details"] == {"problem": "Motor noise"}
    assert client.get("/api/escalations").json() == [{"visit_id": "SR-1003", "reason": "Details incomplete"}]
    client.post("/api/calls/start", json={"visit_id": "SR-1003", "restart_version": dropped["version"]})
    assert conversation(client, "1", "Motor noise", "Metro gate", "9 AM")["decision"] == "Confirmed original slot"
    assert client.get("/api/escalations").json() == []


def test_power_issue_and_tomorrow_question(client):
    before = client.get("/api/schedule").json()
    note = "There is a power issue now"
    call = conversation(client, "1", note, note + ". Can you come tomorrow?")
    assert call["details"] == {"problem": note}
    assert call["step"] == "landmark" and not call["handoff"]
    answer = call["turns"][-1]["text"]
    assert "tomorrow" in answer and "09:00" in answer and "Which landmark" in answer
    assert client.get("/api/schedule").json() == before
    assert client.get("/api/escalations").json() == []
    assert conversation(client, "Near metro", "4 PM")["step"] == "done"


def test_tomorrow_during_time_question(client):
    call = conversation(client, "1", "Motor noise", "Near school", "Can you come tomorrow?")
    assert call["step"] == "time" and not call["handoff"]
    assert call["details"] == {"problem": "Motor noise", "landmark": "Near school"}


def test_tomorrow_in_hindi(client):
    call = conversation(client, "1", "बिजली नहीं है। क्या आप कल आ सकते हैं?")
    assert call["step"] == "landmark" and not call["handoff"]
    assert "कल" in call["turns"][-1]["text"] and "09:00" in call["turns"][-1]["text"]


def test_tomorrow_does_not_override_urgent_issue(client):
    call = conversation(client, "1", "Power issue and sparks. Can you come tomorrow?")
    assert call["handoff"] == "Urgent appliance issue"


def test_power_issue_during_booking(client):
    note = "But there is a power issue"
    call = conversation(client, "1", "Motor noise", "Near Metro", note)
    assert call["step"] == "time" and call["clarification_count"] == 0
    assert call["details"] == {"problem": "Motor noise; " + note, "landmark": "Near Metro"}
    assert "noted the power issue" in call["turns"][-1]["text"]
    assert not call["handoff"] and call["understanding"] == "rules"
    result = client.post("/api/calls/respond", json={
        "visit_id": "SR-1003", "version": call["version"], "text": "4 PM"}).json()
    assert result["step"] == "done" and not result["handoff"]


def test_power_issue_before_landmark(client):
    call = conversation(client, "1", "Motor noise", "बिजली नहीं है")
    assert call["step"] == "landmark" and "बिजली" in call["turns"][-1]["text"]


def test_urgent_power_issue(client):
    call = conversation(client, "1", "Motor noise", "Near Metro", "Power issue and sparks")
    assert call["handoff"] == "Urgent appliance issue"


def test_change_of_plan(client):
    call = conversation(client, "7", "confirm", "Motor noise", "Actually, I will not be home")
    assert call["choice"] == "reschedule" and call["step"] == "landmark"
    assert call["details"] == {"problem": "Motor noise"}
    assert len(call["turns"]) == 9


@pytest.mark.parametrize("reply", ["Not sure what time", "After lunch", "पता नहीं"])
def test_wrong_problem_reprompts(client, reply):
    call = conversation(client, "1", reply)
    assert call["step"] == "problem" and call["details"] == {}
    assert call["clarification_count"] == 1


@pytest.mark.parametrize("reply,field", [("4 PM", "time"), ("Near the metro", "landmark")])
def test_early_detail_does_not_replace_problem(client, reply, field):
    call = conversation(client, "1", reply)
    assert call["step"] == "problem" and call["details"] == {field: reply}
    assert call["clarification_count"] == 0 and reply in call["turns"][-1]["text"]


def test_early_time_and_additional_symptom(client):
    call = conversation(client, "1", "Fan noise", "After 3 PM", "Not working")
    assert call["step"] == "landmark"
    assert call["details"] == {"problem": "Fan noise; Not working", "time": "After 3 PM"}
    booked = conversation(client, "Metro gate")
    assert booked["step"] == "done" and "16:00" in booked["turns"][-1]["text"]


@pytest.mark.parametrize("question", ["Is the inspection free?", "Do you charge for checking?",
                                      "जांच फ्री है?", "Is there a diagnostic fee?"])
def test_fee_paraphrases(client, question):
    call = conversation(client, "1", question)
    assert call["faq_source"] == "inspection" and "199" in call["turns"][-1]["text"]
    assert call["step"] == "problem"


@pytest.mark.parametrize("question,source,answer", [
    ("How much is the inspection fee?", "inspection", "₹199"),
    ("What are your charges for an inspection?", "inspection", "₹199"),
    ("How much does it cost to reschedule?", "rescheduling", "free"),
    ("भुगतान कैसे करूँ?", "payment", "यूपीआई"),
])
def test_faq_resumes_pending_question(client, question, source, answer):
    call = conversation(client, "1", "Motor noise", question)
    assert call["step"] == "landmark" and call["faq_source"] == source
    assert answer in call["turns"][-1]["text"]
    assert call["details"] == {"problem": "Motor noise"}
    assert conversation(client, "Metro gate")["faq_source"] is None


def test_unlisted_faq(client):
    call = conversation(client, "1", "Is there a warranty?")
    assert call["handoff"] == "Unanswered question" and not call["details"]


@pytest.mark.parametrize("text", [
    "It's not cooling, I live near Jayanagar Metro Station, and I prefer 4 PM",
    "4 PM, near Jayanagar Metro Station, motor noise",
    "motor noise near Metro gate after 3 PM",
    "मोटर खराब है, मेट्रो के पास, शाम चार बजे",
])
def test_multi_detail_rules(client, text):
    call = conversation(client, "1", text)
    assert call["step"] == "done" and not call["handoff"]
    assert set(call["details"]) == {"problem", "landmark", "time"}
    assert "16:00" in call["turns"][-1]["text"]


@pytest.mark.parametrize("text", ["4 p.m. to 6 p.m.", "4p.m. to 6p.m.", "Near Metro gate. 4 p.m. to 6 p.m."])
def test_time_range_with_dots(client, text):
    call = conversation(client, "1", "Motor noise", "Near Metro gate", text)
    assert call["step"] == "done" and not call["handoff"]
    assert "16:00" in call["turns"][-1]["text"]


def test_correction_and_faq(client):
    call = conversation(client, "1", "Near the park", "Actually, near Metro gate", "4 PM",
                        "What is the inspection fee?")
    assert call["details"] == {"landmark": "near Metro gate", "time": "4 PM"}
    assert call["step"] == "problem" and "199" in call["turns"][-1]["text"]
    changed = conversation(client, "Actually, 2 PM", "Motor noise")
    assert "14:00" in changed["turns"][-1]["text"]


@pytest.mark.parametrize("text", ["between 9am and 10am", "9 AM or 4 PM", "not at 4 PM", "maybe 4 PM"])
def test_no_silent_time_substitution(client, text):
    before = client.get("/api/schedule").json()
    call = conversation(client, "1", "Motor noise", "Near school", text)
    assert call["step"] == "time" and "time" not in call["details"]
    assert client.get("/api/schedule").json() == before
    assert not call["handoff"] and "two-hour" in call["turns"][-1]["text"]


def test_symptom_onset_is_not_a_booking_time(client):
    call = conversation(client, "1", "Near the park", "The fridge stopped at 4 PM")
    assert call["step"] == "time" and "time" not in call["details"]
    assert "fridge stopped" in call["details"]["problem"]


def test_groq_unavailable_multi_detail(monkeypatch):
    from backend import calls
    from backend.understanding import Provider
    from langchain_core.runnables import RunnableLambda

    def offline(payload):
        raise TimeoutError()

    chain = RunnableLambda(offline)
    monkeypatch.setattr(calls, "build_provider", lambda: Provider("Groq", chain, chain, 1))
    with TestClient(create_app("memory")) as session:
        call = conversation(session, "3", "Motor noise, near school, 4 PM")
        assert call["understanding"] == "fallback" and call["step"] == "done"
        assert "16:00" in call["turns"][-1]["text"]


def test_model_transport(monkeypatch):
    from langchain_openai import ChatOpenAI
    monkeypatch.setenv("GROQ_API_KEY", "fake-test-key")

    def provider(request):
        body = json.loads(request.content)
        assert body["response_format"]["type"] == "json_schema"
        assert "SR-1003" not in request.content.decode()
        fields = dict(intent="details", language="English", problem="motor noise",
                      landmark="Metro gate", time="3 PM")
        return httpx.Response(200, json={"id": "mock", "model": body["model"], "created": 1,
            "object": "chat.completion", "choices": [{"index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": json.dumps(fields)}}]})

    transport = httpx.AsyncClient(transport=httpx.MockTransport(provider))
    monkeypatch.setattr("langchain_openai.ChatOpenAI",
                        lambda **kw: ChatOpenAI(http_async_client=transport, **kw))
    with TestClient(create_app("memory")) as session:
        call = conversation(session, "1", "motor noise near Metro gate after 3 PM")
        assert call["understanding"] == "model" and call["step"] == "done"
        assert call["provider"] == "Groq"
        assert call["details"] == {"problem": "motor noise", "landmark": "Metro gate", "time": "after 3 PM"}
        assert not call["handoff"] and "16:00" in call["turns"][-1]["text"]
        session.post("/api/calls/start", json={"visit_id": "SR-1003", "restart_version": 3})
        call = conversation(session, "1", "Broken fan")
        assert call["understanding"] == "fallback"
        assert call["details"] == {"problem": "Broken fan"}


def groq_says(monkeypatch, *answers):
    """Replace Groq with fixed answers, one per reply that reaches it."""
    from backend import calls
    from backend.understanding import ConversationalTurn, Provider
    from langchain_core.runnables import RunnableLambda

    script = iter(answers)
    empty = dict(intent="details", language="English", problem=None, landmark=None, time=None)
    chain = RunnableLambda(lambda _: ConversationalTurn(**{**empty, **next(script)}))
    monkeypatch.setattr(calls, "build_provider", lambda: Provider("Groq", chain, chain, 1))


@pytest.mark.parametrize("problem,landmark,heard,time", [
    ("The water is not coming.", "Near Gandhi Bazar.", "Near Gandhi Bazar.", "4 PM to 6 PM"),
    ("The water is not coming", "Near Gandhi Bazar", "Gandhi Bazar", "4 p.m. to 6 p.m."),
])
def test_repeated_details_are_ignored(monkeypatch, caplog, problem, landmark, heard, time):
    """Groq's real answers: it repeats earlier details with each new one."""
    groq_says(monkeypatch, dict(problem=problem),
              dict(problem=problem, landmark=heard, acknowledgement="Thanks, I've noted [landmark]."),
              dict(problem=problem, landmark=landmark, time=time))
    with TestClient(create_app("memory")) as session:
        call = conversation(session, "3", problem)
        assert call["provider"] == "Groq"
        call = conversation(session, landmark)
        assert call["provider"] == "Groq" and call["turns"][-1]["text"].startswith("Thanks, I've noted ")
        assert call["details"] == {"problem": "The water is not coming", "landmark": heard.rstrip(".")}
        call = conversation(session, time)
        assert call["provider"] == "Groq" and call["step"] == "done" and not call["handoff"]
        assert call["details"]["problem"] == "The water is not coming" and call["details"]["landmark"] == heard.rstrip(".")
        assert "16:00" in call["turns"][-1]["text"]
    assert "didn't say" not in caplog.text


@pytest.mark.parametrize("answer,reply,understanding,details", [
    # A repeat alone adds nothing, so the rules read the reply.
    (dict(problem="Motor noise"), "Metro gate", "fallback", {"problem": "Motor noise", "landmark": "Metro gate"}),
    # An invented time is dropped and logged. The good landmark stays.
    (dict(landmark="metro gate", time="5 PM"), "Metro gate", "model", {"problem": "Motor noise", "landmark": "Metro gate"}),
])
def test_only_the_customers_words_are_kept(monkeypatch, caplog, answer, reply, understanding, details):
    groq_says(monkeypatch, dict(problem="Motor noise"), answer)
    with TestClient(create_app("memory")) as session:
        call = conversation(session, "3", "Motor noise", reply)
    assert call["understanding"] == understanding and call["details"] == details and call["step"] == "time"
    assert ("gave a time the customer didn't say" in caplog.text) == ("time" in answer)


def test_repeat_does_not_hide_a_request_for_a_person(monkeypatch):
    groq_says(monkeypatch, dict(problem="Motor noise"), dict(intent="human", problem="Motor noise"))
    with TestClient(create_app("memory")) as session:
        call = conversation(session, "3", "Motor noise", "Put me through to your manager's desk")
    assert call["handoff"] and call["details"] == {"problem": "Motor noise"}


@pytest.mark.parametrize("failure,delay", [(429, 90), (503, 90), (401, 300), ("timeout", 15)])
def test_failover(monkeypatch, failure, delay):
    from langchain_openai import ChatOpenAI
    from backend import understanding
    from types import SimpleNamespace

    monkeypatch.setenv("GROQ_API_KEY", "fake-groq")
    clock = [1000]
    monkeypatch.setattr(understanding, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    requests = []

    def provider(request):
        body = json.loads(request.content)
        requests.append((request.url.host, body["model"], request.headers["authorization"]))
        status = failure if len(requests) == 1 else 200
        if status == "timeout":
            raise httpx.ReadTimeout("Simulated slow model", request=request)
        if status != 200:
            return httpx.Response(status, headers={"Retry-After": "90"}, json={"error": {"message": "fail"}})
        fields = dict(intent="details", language="English", problem="Fan noise",
                      landmark=None, time=None)
        return httpx.Response(200, json={"id": "mock", "model": body["model"], "created": 1,
            "object": "chat.completion", "choices": [{"index": 0, "finish_reason": "stop",
            "message": {"role": "assistant", "content": json.dumps(fields)}}]})

    transport = httpx.AsyncClient(transport=httpx.MockTransport(provider))
    monkeypatch.setattr("langchain_openai.ChatOpenAI",
                        lambda **kw: ChatOpenAI(http_async_client=transport, **kw))
    groq = ("api.groq.com", "openai/gpt-oss-20b", "Bearer fake-groq")
    with TestClient(create_app("memory")) as session:
        call = conversation(session, "1", "Fan noise")
        assert requests == [groq]
        assert call["provider"] is None and call["understanding"] == "fallback"
        assert call["details"] == {"problem": "Fan noise"} and call["version"] == 3
        clock[0] += delay - 1
        call = conversation(session, "Metro gate")
        assert requests == [groq] and call["details"]["landmark"] == "Metro gate"
        clock[0] += 2
        session.post("/api/calls/start", json={"visit_id": "SR-1003", "restart_version": call["version"]})
        call = conversation(session, "1", "Fan noise")
        assert call["provider"] == "Groq" and requests == [groq, groq]
