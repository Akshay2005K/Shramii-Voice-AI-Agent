import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


@pytest.fixture
def client():
    with TestClient(create_app("memory")) as session:
        yield session


def test_mock_queue(client):
    assert client.get("/api/health").json() == {"status": "ok", "storage": "memory"}
    customers = {c["id"]: c for c in client.get("/api/customers").json()}
    visits = client.get("/api/visits").json()
    assert len(visits) == len({v["id"] for v in visits}) == 10
    assert len(customers) == 14
    assert [v["hour"] for v in visits] == sorted(v["hour"] for v in visits)
    assert all(v["customer"] == customers[v["customer_id"]]["name"] for v in visits)
    assert {v["language"] for v in visits} == {None, "Hindi", "English"}
    assert len(client.get("/api/technicians").json()) == 3
    assert len(client.get("/api/schedule").json()) == 10
    assert client.get("/api/escalations").json() == []


def test_cors_and_api_schema(client):
    assert "/api/visits" in client.get("/openapi.json").json()["paths"]
    for origin, allowed in [("http://localhost:5173", True), ("https://example.org", False)]:
        result = client.options("/api/visits", headers={
            "Origin": origin, "Access-Control-Request-Method": "GET",
        })
        assert (result.headers.get("access-control-allow-origin") == origin) == allowed
