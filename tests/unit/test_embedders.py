import math
import sys
import types
from collections.abc import Iterator

import pytest

from app.adapters.fastembed_embedder import FastEmbedEmbedder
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

    def __init__(self, model_name: str) -> None:
        type(self).loads += 1
        self.model_name = model_name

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


async def test_fastembed_dimension_mismatch_is_caught(
    fake_fastembed: type[_FakeTextEmbedding],
) -> None:
    with pytest.raises(ValueError, match="expected 384"):
        await FastEmbedEmbedder("some/model", 384).embed(["x"])
