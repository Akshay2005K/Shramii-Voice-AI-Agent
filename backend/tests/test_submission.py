import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langsmith.utils import LangSmithError

from backend.evaluate import DOCS, report
from backend.trace_demo import BookingFailed, booking, run, verify


def test_report_matches_fresh_assignment_run():
    assert report() == (DOCS / "results.md").read_text(encoding="utf8")


def test_booking_traces_offline(monkeypatch):
    monkeypatch.delenv("LANGSMITH_API_KEY", raising=False)
    asyncio.run(run(upload=False))


def test_forbidden_workspace_stops_before_upload(monkeypatch):
    monkeypatch.setenv("LANGSMITH_API_KEY", "test-token")
    monkeypatch.setenv("LANGSMITH_WORKSPACE_ID", "workspace")
    client = Mock()
    client.list_projects.side_effect = LangSmithError("403 Forbidden")
    factory = Mock(return_value=client)
    monkeypatch.setattr("backend.trace_demo.ls.Client", factory)
    with pytest.raises(SystemExit, match="403"):
        asyncio.run(run(upload=True))
    factory.assert_called_once_with(api_key="test-token", workspace_id="workspace")
    client.flush.assert_not_called()


@pytest.mark.parametrize("error", [None, "No suitable slot"])
def test_verify_trace_in_project(error):
    client = Mock()
    client.read_project.return_value.id = "project-id"
    client.runs.retrieve = AsyncMock(return_value=SimpleNamespace(
        end_time="finished", error=error, trace_id="root"))
    client.runs.get_url = AsyncMock(return_value=SimpleNamespace(url="trace-url"))
    assert asyncio.run(verify(client, "demo", "run", bool(error))) == "trace-url"
    client.runs.get_url.assert_awaited_once_with("run", project_id="project-id", trace_id="root")



def test_upload_needs_groq(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setattr("backend.trace_demo.connect", lambda project: Mock())
    with pytest.raises(SystemExit, match="GROQ_API_KEY"):
        asyncio.run(run(upload=True))


def test_traced_attempts_use_the_model():
    from langchain_core.runnables import RunnableLambda
    from backend.understanding import ConversationalTurn, Provider

    def interpret(payload):
        text = payload["reply"]
        first = payload["context"]["step"] == "problem"
        return ConversationalTurn(intent="details", language="English", time=None,
                                  problem=text if first else None, landmark=None if first else text)

    chain = RunnableLambda(interpret)
    attempt = booking(Provider("Groq", chain, chain, 1))
    result = asyncio.run(attempt("4 PM"))
    assert result["model_turns"] == 2 and result["hour"] == 16
    with pytest.raises(BookingFailed, match="No suitable slot"):
        asyncio.run(attempt("11 AM", "none of these", "none of these"))


@pytest.mark.parametrize("error,message", [(401, "rejected GROQ_API_KEY"), (429, "rate limit")])
def test_groq_failure_stops_before_tracing(monkeypatch, error, message):
    from langchain_core.runnables import RunnableLambda
    from backend.understanding import Provider

    class Refused(Exception):
        status_code = error
        response = None

    def refuse(payload):
        raise Refused()

    chain = RunnableLambda(refuse)
    client = Mock()
    monkeypatch.setattr("backend.trace_demo.connect", lambda project: client)
    monkeypatch.setattr("backend.trace_demo.build_provider", lambda: Provider("Groq", chain, chain, 1))
    with pytest.raises(SystemExit, match=message):
        asyncio.run(run(upload=True))
    assert not client.method_calls
