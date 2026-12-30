"""Two deterministic booking attempts. Upload only with explicit --upload."""
import argparse
import asyncio
import os
from pathlib import Path
from uuid import uuid4

import langsmith as ls
from dotenv import load_dotenv
from langsmith._exceptions import APIError, NotFoundError
from langsmith.utils import LangSmithError, LangSmithNotFoundError

from .agent import build_agent
from .data import VISITS
from .dialogue import opening
from .scheduling import Board


class BookingFailed(Exception):
    """Raised only by this evaluation when the requested booking failed."""


@ls.traceable(name="Attempt repair reschedule")
async def attempt(requested_time: str):
    visit = VISITS["SR-1003"]
    call = opening(visit, version=1)
    graph = build_agent(None)
    for reply in ["3", "Motor noise", "Metro gate", requested_time]:
        result = await graph.ainvoke({"visit": visit, "call": call, "text": reply})
        call = result["call"]
    board = Board.demo()
    promoted = board.apply(call)
    if call.handoff:
        raise BookingFailed(call.handoff)
    if not board.slots[visit.id].finalized:
        raise RuntimeError("Reservation was not finalized")
    return {"decision": call.decision, "details": call.details,
            "hour": board.slots[visit.id].hour, "promoted": promoted.id if promoted else None}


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


async def run(upload=False):
    client = None
    project = os.getenv("LANGSMITH_PROJECT") or "shramii-demo"
    if upload:
        client = connect(project)
    ids = []
    with ls.tracing_context(enabled=upload, project_name=project, client=client, parent=False):
        for time in ("4 PM", "11 AM"):
            run_id = uuid4()
            ids.append(run_id)
            try:
                result = await attempt(time, langsmith_extra={"run_id": run_id})
            except BookingFailed as error:
                if time != "11 AM" or str(error) != "Requested slot full":
                    raise
                print("11 AM booking failed as expected. Requested slot full, sent to review.")
            else:
                if time != "4 PM" or result["hour"] != 16 or result["promoted"] != "SR-2001":
                    raise RuntimeError("Unexpected scheduling result")
                print("4 PM booked. SR-2001 promoted.")
    if client:
        client.flush()
        for index, run_id in enumerate(ids):
            print(await verify(client, project, run_id, expect_error=index == 1))
    else:
        print("Local rehearsal only. No traces uploaded.")


if __name__ == "__main__":
    load_dotenv(Path(__file__).with_name(".env"))
    parser = argparse.ArgumentParser()
    parser.add_argument("--upload", action="store_true")
    try:
        asyncio.run(run(parser.parse_args().upload))
    except (LangSmithError, APIError) as exc:
        raise SystemExit(
            f"LangSmith verification failed ({type(exc).__name__}). "
            "Check network access and workspace read/write permissions."
        ) from None

