"""Run with python -m backend.check_providers. Uses fictional data and no database."""
import asyncio
import time

from .agent import build_agent
from .data import VISITS
from .dialogue import opening
from .scheduling import Board
from .main import env_path  # Load the same project key overrides as FastAPI.
from .understanding import build_provider


async def check():
    print(f"Checking Groq and local rules with {env_path.name} and environment settings")
    provider = build_provider()
    visit = VISITS["SR-1003"]
    async def run(selected):
        graph = build_agent(selected)
        call = opening(visit, version=1)
        started = time.monotonic()
        for reply in ("1", "Motor noise"):
            state = await graph.ainvoke({"call": call, "visit": visit, "text": reply, "board": Board.demo()})
            call = state["call"]
        print(f"Reply handled by {call.provider or call.understanding} in {time.monotonic()-started:.1f}s, next step: {call.step}")
        if call.version != 3 or call.step != "landmark" or not call.details.get("problem"):
            print("Unexpected conversation result")
            return None
        return call.provider or call.understanding

    if provider is None:
        print("No Groq key configured. Checking local rules only.")
        return 0 if await run(None) == "rules" else 1
    if await run(provider) != "Groq":
        print("Groq live check incomplete.")
        return 1
    print("Simulating Groq cooldown")
    provider.retry_at = float("inf")
    if await run(provider) == "fallback":
        print("PASS: Groq and local rules")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(check()))
