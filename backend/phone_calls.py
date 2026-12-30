"""The dashboard's Call button. It keeps one request, which backend/phone.py collects and dials.

The app never talks to Exotel and holds no Exotel keys. The phone program asks for work every
second, so the button also knows whether that program is running.
"""
import logging
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .models import VisitRequest

OLD_PROGRAM = "Restart the phone program to call in Hindi."
OFFLINE = "Start the phone program to use Call."
STOPPED = "The phone program stopped during the call."
AGAIN = {"No answer", "Details incomplete", "Repeated unclear replies"}  # Follow-ups worth another call.
ACTIVE = {"waiting", "ringing", "answered"}
WORDS = {"waiting": "Starting the call…", "ringing": "Ringing the customer…",
         "answered": "On the call. The replies appear here as they are saved.",
         "ended": "The call has ended.", "no_answer": "No answer. A follow-up is in Reviews."}

# These routes are asked every second or two, which would bury the useful lines in the app's window.
logging.getLogger("uvicorn.access").addFilter(lambda record: "/api/phone/" not in record.getMessage())


class Phone(BaseModel):
    problem: str = Field(default="", max_length=300)  # Why the phone program can't dial.
    hindi_problem: str = Field(default=OLD_PROGRAM, max_length=300)  # Why it can't speak Hindi.
    busy: bool = False


class Progress(BaseModel):
    id: int
    status: Literal["ringing", "answered", "ended", "no_answer", "failed"]
    message: str = Field(default="", max_length=300)


def phone_routes(visits, calls, blocked, clock=time.monotonic) -> APIRouter:
    router = APIRouter(prefix="/api/phone", tags=["Phone"])
    phone, seen = Phone(), None
    latest = {"id": 0, "visit_id": None, "status": "", "message": "", "at": 0.0}

    def online() -> bool:
        return seen is not None and clock() - seen < 10

    def update(status: str, message: str = ""):
        latest.update(status=status, message=message or WORDS.get(status, ""), at=clock())

    def refresh():
        if latest["status"] in ACTIVE and not online():
            update("failed", STOPPED)

    def reason(visit_id: str) -> str:
        """Why this visit can't be called now. Empty means it can."""
        visit, call = visits[visit_id], calls.get(visit_id)
        if visit.customer_id in blocked:
            return "This customer asked not to be called."
        if not visit.language:
            return "This customer hasn't chosen a language yet. Use Text for this visit."
        if call and call.handoff:  # This also ends the conversation, so check it first.
            if call.handoff not in AGAIN:
                return "A person is reviewing this visit."
        elif call and call.step in {"done", "cancelled"}:
            return "This visit is finished. Restart it in the text window to call again."
        if not online():
            return OFFLINE
        if phone.problem:
            return phone.problem
        if visit.language == "Hindi" and phone.hindi_problem:
            return phone.hindi_problem
        if phone.busy or latest["status"] in ACTIVE:
            return "The phone is on a call."
        return ""

    def view(visit_id: str) -> dict:
        refresh()
        recent = latest["visit_id"] == visit_id and (latest["status"] in ACTIVE or clock() - latest["at"] < 120)
        return {"reason": reason(visit_id), "status": latest["status"] if recent else "",
                "message": latest["message"] if recent else ""}

    def check(visit_id: str, request: Request):
        if not request.state.demo:
            raise HTTPException(404, "Phone calls are part of the local demo only.")
        if visit_id not in visits:
            raise HTTPException(404, "Visit not found.")

    # These are async so that they run one at a time and need no lock.
    @router.get("/{visit_id}")
    async def read(visit_id: str, request: Request):
        check(visit_id, request)
        return view(visit_id)

    @router.post("/call")
    async def call(body: VisitRequest, request: Request):
        check(body.visit_id, request)
        refresh()
        if why := reason(body.visit_id):
            raise HTTPException(409, why)
        latest.update(id=latest["id"] + 1, visit_id=body.visit_id)
        update("waiting")
        return view(body.visit_id)

    @router.post("/next")
    async def collect(body: Phone, request: Request):
        """The phone program is running. Hand it the waiting request, once."""
        nonlocal phone, seen
        if not request.state.demo:
            raise HTTPException(404, "Phone calls are part of the local demo only.")
        refresh()
        phone, seen = body, clock()
        if latest["status"] != "waiting" or body.busy or body.problem:
            return {"id": None}
        update("ringing", WORDS["waiting"])
        return {"id": latest["id"], "visit_id": latest["visit_id"]}

    @router.post("/progress")
    async def progress(body: Progress, request: Request):
        if not request.state.demo or body.id != latest["id"] or latest["status"] not in ACTIVE:
            raise HTTPException(409, "That call is over.")
        update(body.status, body.message)
        return {"ok": True}

    return router
