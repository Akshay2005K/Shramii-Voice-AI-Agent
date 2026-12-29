import asyncio
import logging
from collections import defaultdict

import anyio
from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from .dialogue import advance, opening
from .models import Call, ReplyRequest, StartRequest

logger = logging.getLogger("uvicorn.error.shramii.calls")


def call_routes(origins, visits, calls, blocked, database) -> APIRouter:
    router = APIRouter(prefix="/api", tags=["Simulated calls"])
    locks = defaultdict(asyncio.Lock)
    listeners: dict[str, set[asyncio.Queue[Call]]] = defaultdict(set)

    def current(visit_id: str) -> Call:
        if visit_id not in visits:
            raise HTTPException(404, "Visit not found.")
        return calls.get(visit_id) or opening(visits[visit_id])

    def check_version(call: Call, expected: int):
        if expected != call.version:
            raise HTTPException(409, "This call changed. Check the current question before replying.")

    async def save(call: Call, reply=None, reason=None) -> Call:
        visit = visits[call.visit_id]
        async with locks[call.visit_id]:
            check_version(current(call.visit_id), call.version - 1)
            if visit.customer_id in blocked:
                raise HTTPException(409, "Customer opted out of calls.")
            db = database()
            if db:
                if not await anyio.to_thread.run_sync(db.save, call, reply, reason):
                    calls.update(await anyio.to_thread.run_sync(db.snapshots))
                    raise HTTPException(409, "Call changed. Refresh and retry.")
                if call.source == "Requested":
                    visits[visit.id] = visit.model_copy(update={"language": call.language})
                if reason == "Opt-out":
                    blocked.add(visit.customer_id)
            calls[call.visit_id] = call
        for queue in listeners[call.visit_id]:
            # Snapshots contain all turns. A slow viewer only needs the latest one.
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(call)
        logger.info("visit=%s version=%d step=%s", call.visit_id, call.version, call.step)
        return call

    @router.get("/calls/{visit_id}")
    async def read_call(visit_id: str) -> Call:
        """Version zero previews a visit without initiating a call."""
        return current(visit_id)

    @router.post("/calls/start")
    async def start(body: StartRequest) -> Call:
        """Resume an existing session unless restarting a specific version."""
        call = current(body.visit_id)
        if body.restart_version is not None:
            check_version(call, body.restart_version)
        elif call.version:
            return call
        return await save(opening(visits[body.visit_id], call.version + 1))

    @router.post("/calls/respond")
    async def respond(body: ReplyRequest) -> Call:
        call = current(body.visit_id)
        if not call.version:
            raise HTTPException(409, "Start the call first.")
        check_version(call, body.version)
        if call.step in {"done", "cancelled"}:
            raise HTTPException(409, "Restart the completed call to reply.")
        updated = advance(call, body.text, visits[body.visit_id])
        reason = None
        if database():
            command = body.text.lower().rstrip(".!।")
            if command in {"do not call me again", "stop calling", "opt out", "फोन मत करो", "call mat karo"}:
                reason = "Opt-out"
            elif command in {"human", "talk to a human", "human agent", "इंसान से बात करनी है"}:
                reason = "Human requested"
            if reason:
                updated.details = call.details.copy()
                updated.step = "done"
                if updated.language == "Hindi":
                    updated.turns[-1].text = (
                        "हम आपको दोबारा फ़ोन नहीं करेंगे।" if reason == "Opt-out"
                        else "आपका अनुरोध हमारी टीम को भेज दिया गया है।"
                    )
                else:
                    updated.turns[-1].text = (
                        "We will not call you again." if reason == "Opt-out"
                        else "Your request has been sent for human review."
                    )
        return await save(updated, body.text, reason)

    @router.websocket("/ws/calls/{visit_id}")
    async def watch(socket: WebSocket, visit_id: str):
        origin = socket.headers.get("origin")
        if visit_id not in visits or (origin and origin not in origins):
            await socket.close(code=1008)
            return
        await socket.accept()
        queue: asyncio.Queue[Call] = asyncio.Queue(maxsize=1)
        listeners[visit_id].add(queue)
        queue.put_nowait(current(visit_id))

        async def stream(scope: anyio.CancelScope):
            try:
                while True:
                    snapshot = await queue.get()
                    await socket.send_json(snapshot.model_dump())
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
            listeners[visit_id].discard(queue)

    return router
