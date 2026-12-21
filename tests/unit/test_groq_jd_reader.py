import json

import pytest

from app.adapters.groq_jd_reader import GroqJdReader
from app.core.errors import UpstreamError
from tests.unit.test_groq_client import chat_with, reply


async def test_reads_requirements_ignoring_extra_keys_and_nulls() -> None:
    body = {"title": "SRE", "skills": ["Go"], "nice_to_have": None, "summary": "extra"}
    reader = GroqJdReader(chat_with(reply(json.dumps(body))))
    r = await reader.read("text")
    assert (r.title, r.skills, r.nice_to_have) == ("SRE", ["Go"], [])
    assert reader.name  # the model, shown as read_by


@pytest.mark.parametrize("content", ['{"skills": "go"}', '{"min_years": -1}'])
async def test_wrong_shape_is_upstream_error(content: str) -> None:
    with pytest.raises(UpstreamError, match="wrong shape"):
        await GroqJdReader(chat_with(reply(content))).read("x")
