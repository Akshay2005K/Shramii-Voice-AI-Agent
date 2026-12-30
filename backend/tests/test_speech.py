from unittest.mock import AsyncMock
from types import SimpleNamespace

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.speech import MAX_AUDIO_BYTES


def test_audio_draft_only(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-only")
    transport = AsyncMock()
    transport.__aenter__.return_value.audio.transcriptions.create.return_value = SimpleNamespace(text="  मोटर खराब है  ")
    monkeypatch.setattr("backend.speech.AsyncOpenAI", lambda **kwargs: transport)
    with TestClient(create_app("memory")) as client:
        url = "/api/speech/transcribe?language=hi"
        headers = {"Content-Type": "audio/webm;codecs=opus"}
        response = client.post(url, headers=headers, content=b"audio")
        assert response.json() == {"text": "मोटर खराब है"}
        args = transport.__aenter__.return_value.audio.transcriptions.create.await_args.kwargs
        assert args["language"] == "hi" and args["file"][1] == b"audio"
        assert "prompt" not in args
        assert client.get("/api/calls/SR-1003").json()["version"] == 0
        assert client.post(url, headers=headers, content=b"").status_code == 422
        assert client.post(url, content=b"invalid").status_code == 415
        assert client.post(url, headers=headers, content=b"x" * (MAX_AUDIO_BYTES + 1)).status_code == 413
        assert client.post(url.replace("hi", "fr"), headers=headers, content=b"audio").status_code == 422
        transport.__aenter__.return_value.audio.transcriptions.create.assert_awaited_once()
        for step, word in [("landmark", "Kalikamba Temple"), ("problem", "evaporator coil")]:
            response = client.post("/api/speech/transcribe?language=en&step=" + step,
                                   headers=headers, content=b"audio")
            assert response.status_code == 200
            args = transport.__aenter__.return_value.audio.transcriptions.create.await_args.kwargs
            assert word in args["prompt"]
            assert args["model"] == ("whisper-large-v3" if step == "landmark" else "whisper-large-v3-turbo")
            assert ("Kalikamba" in args["prompt"]) == (step == "landmark")


def test_audio_unavailable_without_key():
    with TestClient(create_app("memory")) as client:
        assert client.post("/api/speech/transcribe?language=en", content=b"test").status_code == 503
