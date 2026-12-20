import argparse
import asyncio

import pytest

from app.adapters.hash_embedder import HashEmbedder
from app.services.embedding_service import embed_stale
from app.services.resume_text import vector_tag
from scripts import embed_resumes
from tests.fakes.fake_resume_repository import FakeResumeRepository, new_resume


async def test_embeds_missing_and_other_model_vectors_only() -> None:
    repo = FakeResumeRepository()
    embedder = HashEmbedder(8)
    tag = vector_tag(embedder.name)
    [current] = await repo.insert_many([new_resume("A")], [[1.0] * 8], tag)
    [old] = await repo.insert_many([new_resume("B")], [[1.0] * 8], embedder.name)  # text v1
    missing = await repo.insert_many([new_resume(f"C{i}") for i in range(5)])
    assert await embed_stale(repo, embedder, batch=2, parallel=2) == 6
    assert repo.embedded_with[current] == repo.embedded_with[old] == tag
    assert all(repo.embedded_with[r] == tag for r in missing)
    assert repo.embeddings[current] == [1.0] * 8  # left alone
    assert repo.embeddings[old] != [1.0] * 8
    assert await embed_stale(repo, embedder, batch=2) == 0  # re-run: nothing left


def test_embed_script_refuses_the_cloud() -> None:
    args = argparse.Namespace(
        uri="mongodb+srv://x.mongodb.net",
        db="d",
        allow_cloud=False,
        embedder="hash",
        batch=4,
        parallel=1,
    )
    with pytest.raises(SystemExit):
        asyncio.run(embed_resumes.run(args))
