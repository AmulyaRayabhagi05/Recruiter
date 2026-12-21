import os

import pytest

from app.adapters.factory import (
    build_embedder,
    build_extractor,
    build_file_store,
    build_jd_reader,
    build_skill_proposer,
)
from app.adapters.fastembed_embedder import FastEmbedEmbedder
from app.adapters.groq_extractor import GroqExtractor
from app.adapters.groq_jd_reader import GroqJdReader
from app.adapters.groq_skill_proposer import GroqSkillProposer
from app.adapters.hash_embedder import HashEmbedder
from app.adapters.heuristic_extractor import HeuristicExtractor
from app.adapters.local_file_store import LocalFileStore
from app.adapters.null_skill_proposer import NullSkillProposer
from app.adapters.r2_file_store import R2FileStore
from app.core.config import Settings


def test_offline_defaults() -> None:
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert isinstance(build_file_store(s), LocalFileStore)
    assert isinstance(build_extractor(s), HeuristicExtractor)
    assert isinstance(build_embedder(s), HashEmbedder)
    assert isinstance(build_skill_proposer(s), NullSkillProposer)
    assert build_jd_reader(s) is None


def test_cloud_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in {
        "FILE_STORE": "r2",
        "R2_ENDPOINT_URL": "https://acct.r2.cloudflarestorage.com",
        "R2_BUCKET": "resumes",
        "R2_ACCESS_KEY_ID": "id",
        "R2_SECRET_ACCESS_KEY": "secret",
        "EXTRACTOR": "groq",
        "GROQ_API_KEY": "gk",
        "EMBEDDER": "fastembed",
    }.items():
        monkeypatch.setenv(key, value)
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert isinstance(build_file_store(s), R2FileStore)
    assert isinstance(build_extractor(s), GroqExtractor)
    embedder = build_embedder(s)
    assert isinstance(embedder, FastEmbedEmbedder)
    assert embedder._threads == min(4, os.cpu_count() or 1)
    assert isinstance(build_skill_proposer(s), GroqSkillProposer)
    assert isinstance(build_jd_reader(s), GroqJdReader)
