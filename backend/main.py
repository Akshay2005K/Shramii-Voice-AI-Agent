from contextlib import asynccontextmanager
import logging

import anyio
import os
from pathlib import Path

from dotenv import dotenv_values, load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .calls import call_routes
from .access import OperatorAccess, deployment
from .phone_calls import phone_routes
from .reviews import MemoryReviews
from .speech import transcribe
from .scheduling import Board
from .data import CUSTOMERS, TECHNICIANS, VISITS, WAITING_CUSTOMERS
from .models import Assignment, Customer, Escalation, Technician, Visit

env_path = Path(__file__).with_name(".env")
# Project keys supersede stale machine keys. An explicitly empty environment
# variable keeps a provider disabled for offline tests.
local_key = dotenv_values(env_path, interpolate=False).get("GROQ_API_KEY")
if local_key is not None and os.environ.get("GROQ_API_KEY") != "" and os.getenv("SHRAMII_ENV", "demo") == "demo":
    os.environ["GROQ_API_KEY"] = local_key
del local_key
load_dotenv(env_path)
logger = logging.getLogger("uvicorn.error.shramii")
logger.setLevel(os.getenv("SHRAMII_LOG_LEVEL", "INFO").upper())
DEFAULT_ORIGINS = ",".join(
    f"http://{host}:{port}" for host in ("localhost", "127.0.0.1") for port in (5173, 5174, 4173)
)


def create_app(storage=None) -> FastAPI:
    mode = storage or os.getenv("SHRAMII_STORAGE", "memory")
    if mode not in {"memory", "database"}:
        raise ValueError("Set SHRAMII_STORAGE to memory or database")
    db = None
    visits_by_id = VISITS.copy()
    calls = {}
    blocked = set()
    reviews = MemoryReviews()
    board = Board.demo()

    @asynccontextmanager
    async def lifespan(app):
        nonlocal db
        if mode == "memory":
            yield
            return
        from .storage import Storage
        db = Storage()

        def load():
            db.initialize()
            visits_by_id.clear()
            visits_by_id.update({v["id"]: Visit.model_validate(v) for v in db.rows("visits")})
            calls.update(db.snapshots())
            blocked.update(c["id"] for c in db.rows("customers") if c["opted_out"])

        async def retry():
            while True:
                await anyio.sleep(5)
                try:
                    await anyio.to_thread.run_sync(db.flush)
                except Exception:
                    logger.warning("Could not drain database outbox. Will retry.")

        try:
            await anyio.to_thread.run_sync(load)
            async with anyio.create_task_group() as tasks:
                tasks.start_soon(retry)
                try:
                    yield
                finally:
                    tasks.cancel_scope.cancel()
        finally:
            db.close()

    origins = [s.strip() for s in os.getenv("SHRAMII_ORIGINS", DEFAULT_ORIGINS).split(",") if s.strip()]
    secret = deployment(mode, origins)
    app = FastAPI(title="DoorStepAI Service Operations", version="0.7.0", lifespan=lifespan,
                  openapi_url=None if secret else "/openapi.json")
    app.add_middleware(OperatorAccess, secret=secret, origins=origins)
    app.add_middleware(
        CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        # Do not echo customer replies in error payloads or logs.
        field = exc.errors()[0]["loc"][-1]
        logger.warning("Rejected invalid request on %s", request.url.path)
        return JSONResponse(status_code=422, content={"detail": f"Invalid {field}."})

    @app.exception_handler(Exception)
    async def server_error(request: Request, exc: Exception):
        logger.error("Unexpected failure (%s)", type(exc).__name__)
        return JSONResponse(status_code=500, content={"detail": "The simulator encountered an error."})

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "storage": mode}

    @app.get("/api/ready")
    def ready():
        if mode == "database":
            try:
                if db is None or db.readiness() >= 1000:
                    return JSONResponse({"status": "degraded"}, 503)
            except Exception:
                return JSONResponse({"status": "unavailable"}, 503)
        return {"status": "ready"}

    @app.get("/api/customers")
    def customers() -> list[Customer]:
        return db.rows("customers") if db else [
            c.model_copy(update={"opted_out": c.id in blocked}) for c in CUSTOMERS + WAITING_CUSTOMERS
        ]

    @app.get("/api/visits")
    def visits() -> list[Visit]:
        return db.rows("visits") if db else list(visits_by_id.values())

    @app.get("/api/technicians")
    def technicians() -> list[Technician]:
        return db.rows("technicians") if db else TECHNICIANS

    @app.get("/api/schedule")
    def schedule() -> list[Assignment]:
        return db.rows("schedule") if db else list(board.slots.values())

    @app.get("/api/escalations")
    def escalations() -> list[Escalation]:
        return db.rows("escalations") if db else [
            Escalation(visit_id=key, reason=value.reason) for key, value in reviews.open.items()
        ]

    @app.get("/api/waitlist")
    def waitlist():
        return db.rows("waitlist") if db else list(board.waiting)

    app.post("/api/speech/transcribe")(transcribe)
    app.include_router(call_routes(origins, visits_by_id, calls, blocked, lambda: db, reviews, board))
    app.include_router(phone_routes(visits_by_id, calls, blocked))
    return app


app = create_app()
