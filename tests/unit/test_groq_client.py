import json
from typing import Any

import httpx
import pytest

from app.adapters.groq_client import GROQ_URL, GroqChat
from app.core.errors import UpstreamError


def chat_with(handler: Any, interval: float = 0.0) -> GroqChat:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GroqChat("key-123", "test-model", interval, client=client)


def reply(content: str, status: int = 200) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"choices": [{"message": {"content": content}}]})

    return handler


async def test_sends_json_mode_request_and_parses_reply() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return reply('{"ok": true}')(request)

    assert await chat_with(handler).complete_json("system", "user text") == {"ok": True}
    [req] = seen
    assert str(req.url) == GROQ_URL
    assert req.headers["Authorization"] == "Bearer key-123"
    sent = json.loads(req.content)
    assert sent["temperature"] == 0 and sent["model"] == "test-model"
    assert sent["response_format"] == {"type": "json_object"}
    assert [m["content"] for m in sent["messages"]] == ["system", "user text"]


@pytest.mark.parametrize(
    "handler",
    [
        reply("{}", status=429),  # rate limited
        reply("not json"),
        reply('["a list"]'),
        lambda r: httpx.Response(200, json={"unexpected": True}),
        lambda r: httpx.Response(200, content=b"<html>"),
    ],
)
async def test_any_bad_answer_is_upstream_error(handler: Any) -> None:
    with pytest.raises(UpstreamError):
        await chat_with(handler).complete_json("s", "u")


async def test_network_error_is_upstream_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow")

    with pytest.raises(UpstreamError, match="request failed"):
        await chat_with(handler).complete_json("s", "u")


async def test_calls_are_paced(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("app.adapters.groq_client.asyncio.sleep", fake_sleep)
    chat = chat_with(reply("{}"), interval=60.0)
    await chat.complete_json("s", "u")
    await chat.complete_json("s", "u")
    assert len(sleeps) == 1 and 59 < sleeps[0] <= 60
