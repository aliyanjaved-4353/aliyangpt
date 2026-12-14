"""Automated tests for the AliyanGPT FastAPI backend."""

from __future__ import annotations

import json
from pathlib import Path
from typing import AsyncIterator

import pytest
from fastapi.testclient import TestClient

from backend.ai_client import AIUpstreamError
from backend.config import ProviderSettings
from backend.main import create_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Provide an isolated TestClient backed by a temporary SQLite database."""
    for var in (
        "AI_PROVIDER",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "OPENAI_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
        "AI_API_KEY",
        "AI_BASE_URL",
    ):
        monkeypatch.delenv(var, raising=False)

    app = create_app(db_path=tmp_path / "test_chat.db")
    return TestClient(app)


def test_index_renders_welcome_screen(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "Welcome to AliyanGPT" in response.text
    assert "How can I help you?" in response.text
    assert 'placeholder="Ask anything..."' in response.text


def test_health_unconfigured_and_configured(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    unconf = client.get("/api/health")
    assert unconf.status_code == 200
    body = unconf.json()
    assert body["configured"] is False
    assert body["provider"] is None

    secret = "test-secret-key-should-never-leak"
    monkeypatch.setenv("GEMINI_API_KEY", secret)
    conf = client.get("/api/health")
    assert conf.status_code == 200
    conf_body = conf.json()
    assert conf_body["configured"] is True
    assert conf_body["provider"] == "gemini"
    assert secret not in conf.text


def test_empty_message_rejected(client: TestClient) -> None:
    for endpoint in ("/api/chat", "/api/chat/stream"):
        res = client.post(endpoint, json={"message": "   \n  "})
        assert res.status_code == 400
        assert "empty" in res.json()["detail"].lower()


def test_missing_api_key_returns_503(client: TestClient) -> None:
    res = client.post("/api/chat", json={"message": "Hello"})
    assert res.status_code == 503
    assert "GEMINI_API_KEY" in res.json()["detail"]


def test_multi_turn_chat_and_history_management(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-key")
    captured_histories: list[list[dict[str, str]]] = []

    async def fake_generate_reply(
        messages: list[dict[str, str]],
        settings: ProviderSettings | None = None,
    ) -> tuple[str, ProviderSettings]:
        captured_histories.append(list(messages))
        reply = f"Answer #{len(captured_histories)} to: {messages[-1]['content']}"
        cfg = settings or ProviderSettings("openai", "sk-test", "https://example.com", "gpt-4o-mini")
        return reply, cfg

    monkeypatch.setattr("backend.main.generate_reply", fake_generate_reply)

    # Turn 1 creates conversation
    res1 = client.post("/api/chat", json={"message": "What is FastAPI?"})
    assert res1.status_code == 200
    data1 = res1.json()
    conv_id = data1["conversation"]["id"]
    assert data1["conversation"]["title"] == "What is FastAPI?"
    assert data1["assistant_message"]["content"] == "Answer #1 to: What is FastAPI?"
    assert len(data1["conversation"]["messages"]) == 2

    # Turn 2 sends prior history
    res2 = client.post(
        "/api/chat",
        json={"message": "Give a short example.", "conversation_id": conv_id},
    )
    assert res2.status_code == 200
    data2 = res2.json()
    assert len(data2["conversation"]["messages"]) == 4
    assert len(captured_histories[1]) == 3
    assert captured_histories[1][0]["role"] == "user"
    assert captured_histories[1][1]["role"] == "assistant"
    assert captured_histories[1][2]["content"] == "Give a short example."

    # List conversations
    list_res = client.get("/api/conversations")
    assert list_res.status_code == 200
    convs = list_res.json()["conversations"]
    assert len(convs) == 1
    assert convs[0]["message_count"] == 4

    # Clear conversation
    clear_res = client.post(f"/api/conversations/{conv_id}/clear")
    assert clear_res.status_code == 200
    assert clear_res.json()["conversation"]["messages"] == []
    assert clear_res.json()["conversation"]["title"] == "New Chat"

    # Delete conversation
    del_res = client.delete(f"/api/conversations/{conv_id}")
    assert del_res.status_code == 200
    assert client.get(f"/api/conversations/{conv_id}").status_code == 404


def test_upstream_error_handled_without_orphan_messages(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-bad-key")

    async def failing_generate_reply(*args, **kwargs):
        raise AIUpstreamError("Authentication failed with openai.", status_code=502)

    monkeypatch.setattr("backend.main.generate_reply", failing_generate_reply)

    res = client.post("/api/chat", json={"message": "Test failure"})
    assert res.status_code == 502
    assert "Authentication failed" in res.json()["detail"]

    convs = client.get("/api/conversations").json()["conversations"]
    assert convs == []


def test_streaming_endpoint_persists_messages(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "gem-test-key")

    async def fake_stream_reply(
        messages: list[dict[str, str]],
        settings: ProviderSettings | None = None,
    ) -> AsyncIterator[str]:
        for token in ("Hello ", "from ", "AliyanGPT!"):
            yield token

    monkeypatch.setattr("backend.main.stream_reply", fake_stream_reply)

    res = client.post("/api/chat/stream", json={"message": "Say hi"})
    assert res.status_code == 200

    events = []
    for line in res.text.splitlines():
        if line.startswith("data:"):
            events.append(json.loads(line[5:].strip()))

    deltas = [e["content"] for e in events if e["type"] == "delta"]
    done_events = [e for e in events if e["type"] == "done"]
    assert "".join(deltas) == "Hello from AliyanGPT!"
    assert len(done_events) == 1
    assert done_events[0]["assistant_message"]["content"] == "Hello from AliyanGPT!"

    convs = client.get("/api/conversations").json()["conversations"]
    assert len(convs) == 1
    assert convs[0]["message_count"] == 2
