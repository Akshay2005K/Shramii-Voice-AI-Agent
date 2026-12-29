import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .calls import call_routes
from .data import CUSTOMERS, TECHNICIANS, VISITS
from .models import Assignment, Customer, Escalation, Technician, Visit

load_dotenv(Path(__file__).with_name(".env"))
logger = logging.getLogger("uvicorn.error.shramii")
logger.setLevel(os.getenv("SHRAMII_LOG_LEVEL", "INFO").upper())
DEFAULT_ORIGINS = ",".join(
    f"http://{host}:{port}" for host in ("localhost", "127.0.0.1") for port in (5173, 5174, 4173)
)


def create_app() -> FastAPI:
    app = FastAPI(title="Shramii · Repair visit simulator", version="0.2.0")
    origins = [s.strip() for s in os.getenv("SHRAMII_ORIGINS", DEFAULT_ORIGINS).split(",") if s.strip()]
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
        logger.exception("Unexpected failure on %s", request.url.path)
        return JSONResponse(status_code=500, content={"detail": "The simulator encountered an error."})

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "storage": "memory"}

    @app.get("/api/customers")
    async def customers() -> list[Customer]:
        return CUSTOMERS

    @app.get("/api/visits")
    async def visits() -> list[Visit]:
        return list(VISITS.values())

    @app.get("/api/technicians")
    async def technicians() -> list[Technician]:
        return TECHNICIANS

    @app.get("/api/schedule", description="No assignments until the scheduling agent is connected.")
    async def schedule() -> list[Assignment]:
        return []

    @app.get("/api/escalations", description="No cases until the handoff workflow is connected.")
    async def escalations() -> list[Escalation]:
        return []

    app.include_router(call_routes(origins))
    return app


app = create_app()
