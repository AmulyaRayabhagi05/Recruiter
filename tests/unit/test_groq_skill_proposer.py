import json
from typing import Any

import httpx

from app.adapters.groq_skill_proposer import GroqSkillProposer
from tests.unit.test_groq_client import chat_with, reply

PARENTS = {"database": "Databases", "frontend": "Frontend"}


async def test_returns_valid_proposals_only_for_asked_terms() -> None:
    seen: list[str] = []
    answer = {
        "proposals": [
            {
                "term": "supabase",
                "is_skill": True,
                "name": "Supabase",
                "parents": ["database", "made-up"],
                "confidence": 0.9,
            },
            {"term": "teamwork", "is_skill": False, "confidence": 0.95},
            {"term": "not-asked", "is_skill": True, "confidence": 1},
            {"term": "broken", "is_skill": "maybe?", "confidence": 7},
            {"no_term": True},
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content)["messages"][1]["content"])
        return reply(json.dumps(answer))(request)

    proposer = GroqSkillProposer(chat_with(handler))
    got = await proposer.propose(["supabase", "teamwork", "broken"], PARENTS)
    assert set(got) == {"supabase", "teamwork"}
    assert got["supabase"].parents == ["database"]  # ids not offered are dropped
    assert not got["teamwork"].is_skill
    assert "database: Databases" in seen[0] and "supabase" in seen[0]


async def test_empty_answer() -> None:
    handler: Any = reply("{}")
    assert await GroqSkillProposer(chat_with(handler)).propose(["x"], PARENTS) == {}
