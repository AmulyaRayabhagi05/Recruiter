import math
import sys
import types
from collections.abc import Iterator

import pytest

from app.adapters.fastembed_embedder import BGE_QUERY_PREFIX, FastEmbedEmbedder, query_prefix
from app.adapters.hash_embedder import HashEmbedder


async def test_hash_embedder_is_deterministic_unit_length() -> None:
    e = HashEmbedder(384)
    [a, b, a2] = await e.embed(["one", "two", "one"])
    assert e.dim == 384 and len(a) == 384
    assert a == a2 and a != b
    assert math.isclose(math.sqrt(sum(v * v for v in a)), 1.0)


class _FakeVector(list[float]):
    def tolist(self) -> list[float]:
        return list(self)


class _FakeTextEmbedding:
    loads = 0

    def __init__(self, model_name: str, threads: int | None = None) -> None:
        type(self).loads += 1
        self.model_name = model_name
        self.threads = threads

    def embed(self, texts: list[str]) -> Iterator[_FakeVector]:
        return (_FakeVector([float(len(t)), 0.0, 1.0]) for t in texts)


@pytest.fixture
def fake_fastembed(monkeypatch: pytest.MonkeyPatch) -> type[_FakeTextEmbedding]:
    # Stand-in for the real package so unit tests don't download a 130 MB model.
    _FakeTextEmbedding.loads = 0
    module = types.ModuleType("fastembed")
    module.TextEmbedding = _FakeTextEmbedding  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "fastembed", module)
    return _FakeTextEmbedding


async def test_fastembed_loads_lazily_once(fake_fastembed: type[_FakeTextEmbedding]) -> None:
    e = FastEmbedEmbedder("some/model", 3)
    assert fake_fastembed.loads == 0  # constructing is free
    assert await e.embed(["ab", "abc"]) == [[2.0, 0.0, 1.0], [3.0, 0.0, 1.0]]
    await e.embed(["x"])
    assert fake_fastembed.loads == 1 and e.dim == 3


async def test_fastembed_passes_its_thread_count(
    fake_fastembed: type[_FakeTextEmbedding],
) -> None:
    e = FastEmbedEmbedder("some/model", 3, threads=4)
    await e.embed(["x"])
    assert e._model is not None and e._model.threads == 4  # type: ignore[attr-defined]


async def test_fastembed_dimension_mismatch_is_caught(
    fake_fastembed: type[_FakeTextEmbedding],
) -> None:
    with pytest.raises(ValueError, match="expected 384"):
        await FastEmbedEmbedder("some/model", 384).embed(["x"])


async def test_hash_embedder_query_matches_passage_and_names_itself() -> None:
    e = HashEmbedder(8)
    assert await e.embed_query("aws") == (await e.embed(["aws"]))[0]
    assert e.name == "hash-8"


async def test_fastembed_query_gets_the_bge_instruction(
    fake_fastembed: type[_FakeTextEmbedding],
) -> None:
    e = FastEmbedEmbedder("BAAI/bge-small-en-v1.5", 3)
    vector = await e.embed_query("aws")
    assert vector == [float(len(BGE_QUERY_PREFIX + "aws")), 0.0, 1.0]
    assert e.name == "BAAI/bge-small-en-v1.5"
    assert query_prefix("intfloat/e5-small") == ""


async def test_fastembed_query_cache_reuses_and_evicts(
    fake_fastembed: type[_FakeTextEmbedding], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.adapters.fastembed_embedder.QUERY_VECTOR_CACHE", 2)
    e = FastEmbedEmbedder("some/model", 3)
    calls: list[list[str]] = []
    real = e._embed_sync

    def counted(texts: list[str]) -> list[list[float]]:
        calls.append(texts)
        return real(texts)

    monkeypatch.setattr(e, "_embed_sync", counted)
    for q in ["a", "b", "a", "c", "b"]:  # "a" reused; "c" evicts "b" (least recent)
        await e.embed_query(q)
    assert calls == [["a"], ["b"], ["c"], ["b"]]
