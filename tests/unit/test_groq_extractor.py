import json
from typing import Any

import httpx
import pytest

from app.adapters.groq_extractor import GROQ_URL, GroqExtractor
from app.core.errors import UpstreamError
from app.models.resume import ResumeSections


def _extractor(handler: Any, interval: float = 0.0) -> GroqExtractor:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return GroqExtractor("key-123", "test-model", interval, client=client)


def _reply(content: str, status: int = 200) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"choices": [{"message": {"content": content}}]})

    return handler


async def test_extracts_and_normalises_skills() -> None:
    seen: list[httpx.Request] = []
    body = {
        "name": "Jane",
        "skills": [" AWS ", "K8s", "kubernetes", ""],
        "jobs": [{"company": "Acme", "title": "Dev", "start": "2020-12-01", "end": None}],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _reply(json.dumps(body))(request)

    r = await _extractor(handler).extract("resume text", ResumeSections())
    assert r.name == "Jane"
    assert r.skills == ["aws", "kubernetes"]
    assert r.skill_categories == ["cloud", "devops"]
    assert r.years_experience == 6.0  # computed from job dates, not asked of the model
    [req] = seen
    assert str(req.url) == GROQ_URL
    assert req.headers["Authorization"] == "Bearer key-123"
    sent = json.loads(req.content)
    assert sent["temperature"] == 0 and sent["model"] == "test-model"
    assert sent["messages"][1]["content"] == "resume text"


@pytest.mark.parametrize(
    "handler",
    [
        _reply("{}", status=429),  # rate limited
        _reply("not json"),
        _reply('{"skills": []}'),  # missing required name
        _reply('["a list"]'),
        lambda r: httpx.Response(200, json={"unexpected": True}),
        lambda r: httpx.Response(200, content=b"<html>"),
    ],
)
async def test_any_bad_answer_is_upstream_error(handler: Any) -> None:
    with pytest.raises(UpstreamError):
        await _extractor(handler).extract("x", ResumeSections())


async def test_network_error_is_upstream_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow")

    with pytest.raises(UpstreamError, match="request failed"):
        await _extractor(handler).extract("x", ResumeSections())


async def test_calls_are_paced(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr("app.adapters.groq_extractor.asyncio.sleep", fake_sleep)
    ex = _extractor(_reply('{"name": "A"}'), interval=60.0)
    await ex.extract("x", ResumeSections())
    await ex.extract("x", ResumeSections())
    assert len(sleeps) == 1 and 59 < sleeps[0] <= 60
