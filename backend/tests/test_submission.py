import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from langsmith.utils import LangSmithError

from backend.evaluate import DOCS, report
from backend.trace_demo import run, verify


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


@pytest.mark.parametrize("error", [None, "Requested slot full"])
def test_verify_trace_in_project(error):
    client = Mock()
    client.read_project.return_value.id = "project-id"
    client.runs.retrieve = AsyncMock(return_value=SimpleNamespace(
        end_time="finished", error=error, trace_id="root"))
    client.runs.get_url = AsyncMock(return_value=SimpleNamespace(url="trace-url"))
    assert asyncio.run(verify(client, "demo", "run", bool(error))) == "trace-url"
    client.runs.get_url.assert_awaited_once_with("run", project_id="project-id", trace_id="root")

