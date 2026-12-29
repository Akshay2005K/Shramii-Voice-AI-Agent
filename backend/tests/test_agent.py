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


def test_change_of_plan(client):
    call = conversation(client, "7", "confirm", "Motor noise", "Actually, I will not be home")
    assert call["choice"] == "reschedule" and call["step"] == "landmark"
    assert call["details"] == {"problem": "Motor noise"}
    assert len(call["turns"]) == 9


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
        assert call["details"] == {"problem": "motor noise", "landmark": "Metro gate", "time": "3 PM"}
        session.post("/api/calls/start", json={"visit_id": "SR-1003", "restart_version": 3})
        call = conversation(session, "1", "Broken fan")
        assert call["understanding"] == "fallback"
        assert call["details"] == {"problem": "Broken fan"}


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
