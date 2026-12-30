"""Short, explicitly submitted recordings. No audio is written to disk."""
import os
from typing import Literal

from fastapi import HTTPException, Request
from openai import APIError, AsyncOpenAI, RateLimitError

MAX_AUDIO_BYTES = 2 * 1024 * 1024
FORMATS = {"audio/webm": "webm", "audio/mp4": "mp4", "audio/ogg": "ogg", "audio/wav": "wav"}


SPELLINGS = {
    "landmark": {
        "en": "Bengaluru landmarks: Kalikamba Temple, Banashankari, Jayanagar, Basavanagudi, Koramangala, Indiranagar.",
        "hi": "बेंगलुरु के स्थान: कालिकाम्बा मंदिर, बनशंकरी, जयनगर, बसवनगुड़ी, कोरमंगला, इंदिरानगर।",
    },
    "problem": {
        "en": "Appliance repair: compressor, evaporator coil, thermostat, capacitor, refrigerant, drain pump.",
        "hi": "उपकरण की मरम्मत: कंप्रेसर, इवैपोरेटर कॉइल, थर्मोस्टेट, कैपेसिटर, रेफ्रिजरेंट, ड्रेन पंप।",
    },
}


async def transcribe(request: Request, language: Literal["hi", "en"],
                     step: Literal["menu", "problem", "landmark", "time"] = "menu"):
    key = os.getenv("GROQ_API_KEY")
    if not key:
        raise HTTPException(503, "Recording transcription needs a Groq key on the server.")
    mime = request.headers.get("content-type", "").split(";")[0].strip()
    if mime not in FORMATS:
        raise HTTPException(415, "Unsupported recording format.")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "Recording too large. Try a shorter reply.")
        data.extend(chunk)
    if not data:
        raise HTTPException(422, "Empty recording. Please try again.")
    try:
        async with AsyncOpenAI(api_key=key, base_url="https://api.groq.com/openai/v1",
                               timeout=15, max_retries=0) as client:
            hints = {"prompt": SPELLINGS[step][language]} if step in SPELLINGS else {}
            result = await client.audio.transcriptions.create(
                model="whisper-large-v3" if step == "landmark" else "whisper-large-v3-turbo",
                language=language, temperature=0,
                **hints,
                file=("reply." + FORMATS[mime], bytes(data), mime))
    except RateLimitError:
        raise HTTPException(429, "Groq speech quota reached. Type your reply or try later.") from None
    except APIError:
        raise HTTPException(502, "Groq could not transcribe this recording. Try again or type.") from None
    transcript = result.text.strip()
    if not transcript or len(transcript) > 500 or transcript == hints.get("prompt"):
        raise HTTPException(422, "No usable transcript. Try a short, clear reply.")
    return {"text": transcript}
