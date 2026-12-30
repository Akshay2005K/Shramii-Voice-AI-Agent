"""Run the assignment against isolated, fictional FastAPI sessions."""
import argparse
import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from langsmith import tracing_context

from .main import create_app
from .understanding import Interpretation

DOCS = Path(__file__).resolve().parents[1] / "docs"
VISIT = {"visit_id": "SR-1003"}
DETAILS = ["3", "Motor noise", "Metro gate"]
CASES = [
    (["7"], {"step": "menu", "clarification_count": 1}),
    (["[no answer]"], {"handoff": "No answer"}),
    (["1", "Actually, I will not be home"], {"choice": "reschedule", "step": "problem"}),
    ([*DETAILS, "Come sometime after lunch, maybe"], {"step": "time", "clarification_count": 1}),
    ([*DETAILS, "11 AM"], {"step": "time", "offer_hours": [14, 16]}),
    (["There is a burning smell from the appliance"], {"handoff": "Urgent appliance issue"}),
    (["How much will the repair cost?"], {"handoff": "Unknown repair price"}),
    (["Do not call me again"], {"handoff": "Opt-out"}),
]


def run_case(replies, expected):
    with patch("backend.calls.build_provider", return_value=None), TestClient(create_app("memory")) as client:
        before = client.get("/api/schedule").json()
        call = client.post("/api/calls/start", json=VISIT).raise_for_status().json()
        for reply in replies:
            call = client.post("/api/calls/respond", json={
                **VISIT, "version": call["version"], "text": reply
            }).raise_for_status().json()
        assert all(call[k] == v for k, v in expected.items()), call
        assert [t["text"] for t in call["turns"] if t["role"] == "customer"] == replies
        assert client.get("/api/schedule").json() == before
        if call["handoff"]:
            assert client.get("/api/escalations").json() == [{**VISIT, "reason": call["handoff"]}]
        if call["handoff"] == "Opt-out":
            assert client.post("/api/calls/start", json={
                **VISIT, "restart_version": call["version"]
            }).status_code == 409
        if call["step"] == "time":
            assert "time" not in call["details"]
        return call


def check_samples():
    rows = (DOCS / "training.jsonl").read_text(encoding="utf8").splitlines()
    assert len(rows) == 10
    for line in rows:
        data = json.loads(line)
        parsed = Interpretation.model_validate(data["output"])
        for value in (parsed.problem, parsed.time, parsed.landmark):
            assert value is None or value in data["reply"]


def report():
    lines = ["# Assignment results", "",
             "Each case starts with a fresh SR-1003 in memory. Groq and hosted tracing are disabled.",
             "All eight preserve the original schedule and record each input. Every handoff creates a review.",
             "Case 8 also verifies that a restart returns HTTP 409. No answer is a simulated event.", "",
             "| Case | Customer turns | Verified outcome | One-line reason | Last agent reply |",
             "| --- | --- | --- | --- | --- |"]
    with tracing_context(enabled=False):
        for n, (replies, expected) in enumerate(CASES, 1):
            call = run_case(replies, expected)
            actual = ", ".join(f"{k} = {call[k]}" for k in expected)
            reason = call["reason"].split(" on ")[0]  # The date changes every day.
            lines.append(f"| {n} | {' → '.join(replies)} | PASS · {actual} | {reason} | {call['turns'][-1]['text']} |")
    check_samples()
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    result = report()
    if args.write:
        (DOCS / "results.md").write_text(result, encoding="utf8")
    print("8/8 scenarios passed. 10 training examples validated.")

