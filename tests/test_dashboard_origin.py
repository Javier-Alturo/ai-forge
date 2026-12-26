"""A web page the user visits must not be able to use the dashboard."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from dashboard.app import app  # noqa: E402
from dashboard.local_origin import is_allowed  # noqa: E402

HOST = "127.0.0.1:8000"


@pytest.fixture
def client():
    return TestClient(app, base_url=f"http://{HOST}")


@pytest.mark.parametrize(("host", "origin", "allowed"), [
    (HOST, None, True),
    (HOST, f"http://{HOST}", True),
    ("localhost:8000", "http://localhost:8000", True),
    ("[::1]:8000", "http://[::1]:8000", True),
    (HOST, "https://evil.example", False),
    (HOST, "null", False),
    (HOST, "http://127.0.0.1:9999", False),
    ("evil.example:8000", "http://evil.example:8000", False),  # DNS rebinding
    ("", None, False),
])
def test_rules(host, origin, allowed):
    assert is_allowed(host, origin) is allowed


def test_extra_host(monkeypatch):
    monkeypatch.setenv("AIFORGE_DASHBOARD_HOSTS", "mi-pc")
    assert is_allowed("mi-pc:8000", "http://mi-pc:8000")


def test_http_from_another_site(client):
    assert client.post("/chat", json={"message": "hi"}, headers={"Origin": "https://evil.example"}).status_code == 403
    preflight = client.options("/chat", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in preflight.headers


@pytest.mark.parametrize("path", ["/ws/chat/x", "/ws/logs"])
def test_websocket_from_another_site(client, path):
    with pytest.raises(WebSocketDisconnect), client.websocket_connect(f"ws://{HOST}{path}", headers={"Origin": "https://evil.example"}):
        pass


def test_websocket_from_the_dashboard(client, monkeypatch):
    async def fake_turn(text, thread_id):
        yield f"eco {text}"

    monkeypatch.setattr("agents.orchestrator.arun_turn_stream", fake_turn)
    with client.websocket_connect(f"ws://{HOST}/ws/chat/x", headers={"Origin": f"http://{HOST}"}) as ws:
        ws.send_text("hola")
        assert ws.receive_text() == "eco hola"
