"""Two booking attempts, one successful and one failed. Upload only with explicit --upload.

The local rehearsal uses rules. Uploaded runs use Groq, so the traces include model calls.
"""
import argparse
import asyncio
import os
from uuid import uuid4

import langsmith as ls
from langsmith._exceptions import APIError, NotFoundError
from langsmith.utils import LangSmithError, LangSmithNotFoundError

from .agent import build_agent
from .data import VISITS
from .dialogue import opening
from .scheduling import Board
from .understanding import build_provider, interpret


class BookingFailed(Exception):
    """Raised only by this evaluation when the requested booking failed."""


def booking(provider):
    """Build the traced attempt. The provider stays out of the trace inputs because it holds the key."""
    graph = build_agent(provider)

    @ls.traceable(name="Attempt repair reschedule")
    async def attempt(*time_replies: str):
        visit = VISITS["SR-1003"]
        call = opening(visit, version=1)
        board = Board.demo()
        model_turns = 0
        for reply in ["3", "Motor noise", "Metro gate", *time_replies]:
            result = await graph.ainvoke({"visit": visit, "call": call, "text": reply, "board": board})
            call = result["call"]
            model_turns += call.understanding == "model"
        if provider and not model_turns:
            raise RuntimeError("Groq did not interpret any reply")
        plan = result.get("plan")
        if plan is None or plan.offer_hours:
            raise RuntimeError("The call ended before a decision")
        if plan.handoff:
            raise BookingFailed(plan.handoff)
        board.commit(plan)
        if not board.slots[visit.id].finalized:
            raise RuntimeError("Reservation was not finalized")
        return {"decision": call.decision, "details": call.details, "model_turns": model_turns,
                "hour": board.slots[visit.id].hour, "promoted": plan.promoted.id if plan.promoted else None}

    return attempt


async def check_groq():
    """Make one untraced call first, so a bad key never leaves a broken trace behind."""
    provider = build_provider()
    if provider is None:
        raise SystemExit("Set GROQ_API_KEY in backend/.env. These runs should include model calls.")
    with ls.tracing_context(enabled=False):
        parsed, _ = await interpret(provider, opening(VISITS["SR-1003"], version=1), "Motor noise")
    if parsed:
        print("Groq key accepted.")
        return provider
    if provider.error in {401, 403}:
        raise SystemExit(f"Groq rejected GROQ_API_KEY ({provider.error}). Create a key at "
                         "https://console.groq.com/keys, save it in backend/.env and run this again. No traces sent.")
    if provider.error == 429:
        raise SystemExit("Groq's rate limit was reached (429). Wait a minute and run this again. No traces sent.")
    raise SystemExit(f"Groq did not return a usable reply ({provider.error or 'unexpected format'}). "
                     "Try again in a minute. No traces sent.")


def connect(project):
    key = os.getenv("LANGSMITH_API_KEY")
    if not key:
        raise SystemExit("Set LANGSMITH_API_KEY in backend/.env before uploading.")
    workspace = os.getenv("LANGSMITH_WORKSPACE_ID") or None
    client = ls.Client(api_key=key, workspace_id=workspace)
    # A new project may not exist yet. Listing with a name filter checks read access
    # without requiring the project to have received its first trace.
    try:
        next(iter(client.list_projects(name=project, limit=1)), None)
    except LangSmithError as exc:
        if "403" in str(exc) or "Forbidden" in str(exc):
            target = "specified" if workspace else "default"
            raise SystemExit(
                f"LangSmith denied project access (403) in the {target} workspace. "
                "No demo traces sent. Check the token, workspace ID and API region."
            ) from None
        raise
    print("LangSmith project read access confirmed.")
    return client


async def verify(client, project, run_id, expect_error):
    # The first upload can create a project and its traces asynchronously.
    for delay in (0, 1, 2, 4):
        await asyncio.sleep(delay)
        try:
            project_id = str(client.read_project(project_name=project).id)
            saved = await client.runs.retrieve(str(run_id), project_id=project_id,
                                               selects=["END_TIME", "ERROR", "TRACE_ID"])
            if saved.end_time is None:
                continue
            if bool(saved.error) != expect_error:
                raise RuntimeError("Unexpected remote trace status")
            link = await client.runs.get_url(str(run_id), project_id=project_id,
                                             trace_id=str(saved.trace_id or run_id))
            if link.url:
                return link.url
        except (LangSmithNotFoundError, NotFoundError):
            continue
    raise SystemExit(f"Could not verify trace {run_id} in project {project}.")


@ls.traceable(name="Groq repair visit via FastAPI")
async def live_booking():
    from httpx import ASGITransport, AsyncClient
    from .main import create_app

    async with AsyncClient(transport=ASGITransport(app=create_app("memory")),
                           base_url="http://localhost") as api:
        visit = {"visit_id": "SR-1003"}
        call = (await api.post("/api/calls/start", json=visit)).raise_for_status().json()
        model_turns = 0
        for text in ["3", "Motor noise", "Metro gate", "4 PM"]:
            response = await api.post("/api/calls/respond", json={
                **visit, "version": call["version"], "text": text})
            call = response.raise_for_status().json()
            print("Step", call["step"], call["provider"] or call["understanding"], sorted(call["details"]))
            model_turns += int(call["provider"] == "Groq")
        slots = (await api.get("/api/schedule")).raise_for_status().json()
        by_id = {slot["visit_id"]: slot for slot in slots}
        if not model_turns or not by_id["SR-1003"]["finalized"] or by_id["SR-1003"]["hour"] != 16 or "SR-2001" not in by_id:
            raise RuntimeError("Groq interpretation or final booking was not verified.")
        return {"model_turns": model_turns, "details": call["details"], "decision": call["decision"]}


async def run(upload=False, groq=False):
    client = None
    project = os.getenv("LANGSMITH_PROJECT") or "shramii-demo"
    provider = None
    if upload:
        client = connect(project)
    if upload or groq:
        provider = await check_groq()
    attempt = booking(provider)
    ids = []
    with ls.tracing_context(enabled=upload, project_name=project, client=client, parent=False):
        if groq:
            ids.append(uuid4())
            result = await live_booking(langsmith_extra={"run_id": ids[0]})
            print("Groq turns:", result["model_turns"], result["decision"])
        for replies in (() if groq else (("4 PM",), ("11 AM", "none of these", "none of these"))):
            run_id = uuid4()
            ids.append(run_id)
            try:
                result = await attempt(*replies, langsmith_extra={"run_id": run_id})
            except BookingFailed as error:
                if replies[0] != "11 AM" or str(error) != "No suitable slot":
                    raise
                print("11 AM was full and no other slot suited. Failed as expected, sent to review.")
            else:
                if replies != ("4 PM",) or result["hour"] != 16 or result["promoted"] != "SR-2001":
                    raise RuntimeError("Unexpected scheduling result")
                print("4 PM booked. SR-2001 promoted.")
    if client:
        client.flush()
        for index, run_id in enumerate(ids):
            print(await verify(client, project, run_id, expect_error=index == 1))
    else:
        print("Local rehearsal only. No traces uploaded.")


if __name__ == "__main__":
    from .main import env_path  # noqa: F401  Loads .env with the app's rules, so its Groq key wins.
    parser = argparse.ArgumentParser()
    parser.add_argument("--upload", action="store_true")
    parser.add_argument("--groq", action="store_true", help="Run one live Groq booking instead of the two rehearsals.")
    args = parser.parse_args()
    try:
        asyncio.run(run(upload=args.upload, groq=args.groq))
    except (LangSmithError, APIError) as exc:
        raise SystemExit(
            f"LangSmith verification failed ({type(exc).__name__}). "
            "Check network access and workspace read/write permissions."
        ) from None

