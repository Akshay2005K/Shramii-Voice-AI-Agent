import pytest


@pytest.fixture(autouse=True)
def offline_providers(monkeypatch):
    # Empty values also prevent dotenv from loading real credentials during tests.
    monkeypatch.setenv("GROQ_API_KEY", "")
