import pytest

from app.adapters.hash_embedder import HashEmbedder
from app.main import warm_embedder


class _Counting(HashEmbedder):
    calls = 0

    async def embed_query(self, text: str) -> list[float]:
        type(self).calls += 1
        return await super().embed_query(text)


class _Broken(HashEmbedder):
    async def embed_query(self, text: str) -> list[float]:
        raise OSError("model download failed")


async def test_warm_embedder_loads_the_model_once_at_startup() -> None:
    await warm_embedder(_Counting(8))
    assert _Counting.calls == 1


async def test_warm_embedder_failure_is_logged_not_fatal(caplog: pytest.LogCaptureFixture) -> None:
    await warm_embedder(_Broken(8))
    assert "embedder.warm_failed" in caplog.messages
