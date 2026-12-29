import asyncio
import logging
from collections import defaultdict

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect

from .data import VISITS
from .dialogue import advance, opening
from .models import Call, ReplyRequest, StartRequest

logger = logging.getLogger("uvicorn.error.shramii.calls")


def call_routes(origins: list[str]) -> APIRouter:
    """One in-memory store per app. Each mutation runs without yielding on one event loop."""
    router = APIRouter(prefix="/api", tags=["Simulated calls"])
    calls = {key: opening(visit) for key, visit in VISITS.items()}
    listeners: dict[str, set[asyncio.Queue[Call]]] = defaultdict(set)

    def current(visit_id: str) -> Call:
        if visit_id not in calls:
            raise HTTPException(404, "Visit not found.")
        return calls[visit_id]

    def check_version(call: Call, expected: int):
        if expected != call.version:
            raise HTTPException(409, "This call changed. Check the current question before replying.")

    def save(call: Call) -> Call:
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
        return save(opening(VISITS[body.visit_id], call.version + 1))

    @router.post("/calls/respond")
    async def respond(body: ReplyRequest) -> Call:
        call = current(body.visit_id)
        if not call.version:
            raise HTTPException(409, "Start the call first.")
        check_version(call, body.version)
        if call.step in {"done", "cancelled"}:
            raise HTTPException(409, "Restart the completed call to reply.")
        return save(advance(call, body.text, VISITS[body.visit_id]))

    @router.websocket("/ws/calls/{visit_id}")
    async def watch(socket: WebSocket, visit_id: str):
        origin = socket.headers.get("origin")
        if visit_id not in calls or (origin and origin not in origins):
            await socket.close(code=1008)
            return
        await socket.accept()
        queue: asyncio.Queue[Call] = asyncio.Queue(maxsize=1)
        listeners[visit_id].add(queue)
        queue.put_nowait(current(visit_id))

        async def stream():
            while True:
                snapshot = await queue.get()
                await socket.send_json(snapshot.model_dump())

        async def receive():
            # Writes go through validated REST endpoints, even during live viewing.
            async for _ in socket.iter_text():
                await socket.close(code=1008)
                return

        tasks = [asyncio.create_task(stream()), asyncio.create_task(receive())]
        try:
            completed, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in completed:
                task.result()
        except (WebSocketDisconnect, OSError):
            pass
        finally:
            listeners[visit_id].discard(queue)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    return router
