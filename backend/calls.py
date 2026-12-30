import asyncio
import logging
from collections import defaultdict

import anyio
from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect

from .agent import build_agent
from .understanding import build_provider
from .dialogue import opening
from .scheduling import BOOKING_REVIEWS, ScheduleChanged
from .reviews import Change
from .models import Call, ReplyRequest, StartRequest, Visit

logger = logging.getLogger("uvicorn.error.shramii.calls")


def call_routes(origins, visits, calls, blocked, database, escalations, board) -> APIRouter:
    agent = build_agent(build_provider())
    router = APIRouter(prefix="/api", tags=["Simulated calls"])
    write_lock = asyncio.Lock()
    listeners: dict[str, set[asyncio.Event]] = defaultdict(set)
    roster_listeners: set[asyncio.Event] = set()

    def current(visit_id: str) -> Call:
        if visit_id not in visits:
            raise HTTPException(404, "Visit not found.")
        return calls.get(visit_id) or opening(visits[visit_id])

    def check_version(call: Call, expected: int):
        if expected != call.version:
            raise HTTPException(409, "This call changed. Check the current question before replying.")

    async def save(call: Call, actor: str, reply=None, plan=None) -> Call:
        visit = visits[call.visit_id]
        async with write_lock:
            check_version(current(call.visit_id), call.version - 1)
            if visit.customer_id in blocked:
                raise HTTPException(409, "Customer opted out of calls.")
            db = database()
            if db:
                if not await anyio.to_thread.run_sync(db.save, call, reply, actor, plan):
                    calls.update(await anyio.to_thread.run_sync(db.snapshots))
                    raise HTTPException(409, "Call changed. Refresh and retry.")
                if call.source == "Requested" or call.step in {"cancelled", "done"}:
                    rows = await anyio.to_thread.run_sync(db.rows, "visits")
                    visits.update({r["id"]: Visit.model_validate(r) for r in rows})
            else:
                if plan:
                    board.commit(plan)
                    if plan.promoted:
                        visits[plan.promoted.id] = plan.promoted
                if call.handoff:
                    escalations.record(visit.id, call.handoff, "opened")
                elif call.decision:
                    prior = escalations.open.get(visit.id)
                    if prior and prior.reason in BOOKING_REVIEWS:
                        escalations.record(visit.id, prior.reason, "booking_updated")
                    if visit.id in board.slots:
                        visits[visit.id] = visit.model_copy(update={
                            "hour": board.slots[visit.id].hour, "service_date": board.slots[visit.id].service_date})
            reason = call.handoff
            if reason == "Opt-out":
                blocked.add(visit.customer_id)
            calls[call.visit_id] = call
        for event in listeners.get(call.visit_id, ()):
            event.set()
        if call.step in {"cancelled", "done"} or call.handoff or visits[visit.id] != visit:
            for event in roster_listeners:
                event.set()
        logger.info("visit=%s version=%d step=%s", call.visit_id, call.version, call.step)
        return call

    @router.get("/reviews")
    def queue(request: Request):
        db = database()
        rows = db.rows("escalations") if db else list(escalations.open.values())
        return {"operator": request.state.operator, "reviews": rows, "demo": request.state.demo}

    @router.get("/reviews/{visit_id}")
    def history(visit_id: str):
        current(visit_id)
        db = database()
        if db:
            return db.review_history(visit_id)
        return [item for item in reversed(escalations.events) if item["visit_id"] == visit_id][:100]

    @router.post("/reviews")
    async def change_review(body: Change, request: Request):
        async with write_lock:
            db = database()
            if db:
                await anyio.to_thread.run_sync(db.change_review, body, request.state.operator)
            else:
                escalations.change(body, request.state.operator)
        for event in roster_listeners:
            event.set()
        return {"ok": True}

    @router.get("/calls/{visit_id}")
    async def read_call(visit_id: str) -> Call:
        """Version zero previews a visit without initiating a call."""
        return current(visit_id)

    @router.post("/calls/start")
    async def start(body: StartRequest, request: Request) -> Call:
        """Resume an existing session unless restarting a specific version."""
        call = current(body.visit_id)
        if body.restart_version is not None:
            check_version(call, body.restart_version)
        elif call.version:
            return call
        return await save(opening(visits[body.visit_id], call.version + 1), request.state.operator)

    @router.post("/calls/respond")
    async def respond(body: ReplyRequest, request: Request) -> Call:
        call = current(body.visit_id)
        if not call.version:
            raise HTTPException(409, "Start the call first.")
        check_version(call, body.version)
        if call.step in {"done", "cancelled"}:
            raise HTTPException(409, "Restart the completed call to reply.")
        db = database()
        for _ in range(3):
            snapshot = await anyio.to_thread.run_sync(db.board) if db else board
            result = await agent.ainvoke({"call": call, "text": body.text, "visit": visits[body.visit_id],
                                          "board": snapshot, "phone": body.phone})
            try:
                return await save(result["call"], request.state.operator, body.text, result.get("plan"))
            except ScheduleChanged:
                # Another call took the slot while this one was deciding. Decide again.
                continue
        raise HTTPException(409, "The schedule keeps changing. Try the reply again.")

    @router.post("/calls/ask")
    async def ask(body: ReplyRequest, request: Request) -> Call:
        """Answer a question after the booking. This saves no plan, so the schedule can't change."""
        call = current(body.visit_id)
        check_version(call, body.version)
        if not call.takes_questions:
            raise HTTPException(409, "This call isn't taking questions.")
        result = await agent.ainvoke({"call": call.model_copy(update={"questions": call.questions + 1}),
                                      "text": body.text, "visit": visits[body.visit_id], "board": board})
        return await save(result["call"], request.state.operator, body.text)

    async def subscribe(socket: WebSocket, subscribers: set[asyncio.Event], snapshot):
        origin = socket.headers.get("origin")
        if origin and origin not in origins:
            await socket.close(code=1008)
            return
        await socket.accept()
        # Register before the first snapshot. Slow clients need only the latest state.
        changed = asyncio.Event()
        subscribers.add(changed)
        changed.set()

        async def stream(scope: anyio.CancelScope):
            try:
                while True:
                    await changed.wait()
                    changed.clear()
                    await socket.send_json(snapshot())
            except (WebSocketDisconnect, OSError):
                scope.cancel()

        try:
            async with anyio.create_task_group() as group:
                group.start_soon(stream, group.cancel_scope)
                # This channel is read-only. All writes use validated REST requests.
                message = await socket.receive()
                if message["type"] == "websocket.receive":
                    await socket.close(code=1008)
                group.cancel_scope.cancel()
        finally:
            subscribers.discard(changed)

    @router.websocket("/ws/calls/{visit_id}")
    async def watch(socket: WebSocket, visit_id: str):
        if visit_id not in visits:
            await socket.close(code=1008)
            return
        await subscribe(socket, listeners[visit_id], lambda: current(visit_id).model_dump(mode="json"))

    @router.websocket("/ws/roster")
    async def watch_roster(socket: WebSocket):
        await subscribe(socket, roster_listeners, lambda: {"type": "roster.refresh"})

    return router
