import json

import pytest

from app.adapters.groq_extractor import GroqExtractor
from app.core.errors import UpstreamError
from app.models.resume import ResumeSections
from tests.unit.test_groq_client import chat_with, reply


async def test_extracts_fields_and_computes_years() -> None:
    body = {
        "name": "Jane",
        "skills": [" AWS ", "K8s", ""],
        "jobs": [{"company": "Acme", "title": "Dev", "start": "2020-12-01", "end": None}],
    }
    r = await GroqExtractor(chat_with(reply(json.dumps(body)))).extract("text", ResumeSections())
    assert r.name == "Jane"
    assert r.skills == ["AWS", "K8s"]  # as written: the knowledge base maps them later
    assert r.years_experience == 6.0  # computed from job dates, not asked of the model


@pytest.mark.parametrize("content", ['{"skills": []}', '{"name": "A", "skills": "aws"}'])
async def test_wrong_shape_is_upstream_error(content: str) -> None:
    with pytest.raises(UpstreamError, match="wrong shape"):
        await GroqExtractor(chat_with(reply(content))).extract("x", ResumeSections())
