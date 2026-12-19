from collections.abc import Iterator
from pathlib import Path

import boto3
import pytest
from botocore.exceptions import EndpointConnectionError
from moto import mock_aws

from app.adapters.local_file_store import LocalFileStore
from app.adapters.r2_file_store import R2FileStore
from app.core.errors import NotFoundError, UpstreamError


async def test_local_put_get_round_trip(tmp_path: Path) -> None:
    store = LocalFileStore(str(tmp_path))
    await store.put("resumes/abc.pdf", b"%PDF-1", "application/pdf")
    assert await store.get("resumes/abc.pdf") == b"%PDF-1"
    assert (tmp_path / "resumes" / "abc.pdf").exists()


async def test_local_missing_is_not_found(tmp_path: Path) -> None:
    with pytest.raises(NotFoundError):
        await LocalFileStore(str(tmp_path)).get("resumes/none.pdf")


async def test_local_disk_errors_are_upstream(tmp_path: Path) -> None:
    blocker = tmp_path / "resumes"
    blocker.write_bytes(b"a file where the folder should be")
    store = LocalFileStore(str(tmp_path))
    with pytest.raises(UpstreamError, match="write"):
        await store.put("resumes/a.pdf", b"x", "application/pdf")
    (tmp_path / "other" / "dir.pdf").mkdir(parents=True)
    with pytest.raises(UpstreamError, match="read"):
        await store.get("other/dir.pdf")


@pytest.mark.parametrize("key", ["../x.pdf", "resumes/../../x", "/etc/passwd", "a\\b", ""])
async def test_local_rejects_unsafe_keys(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError, match="unsafe"):
        await LocalFileStore(str(tmp_path)).put(key, b"", "application/pdf")


@pytest.fixture
def r2() -> Iterator[R2FileStore]:
    # moto fakes the S3 API that R2 implements, so no Cloudflare account is needed.
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="resumes")
        yield R2FileStore("https://s3.amazonaws.com", "resumes", "id", "secret")


async def test_r2_put_get_round_trip(r2: R2FileStore) -> None:
    await r2.put("resumes/abc.pdf", b"%PDF-1", "application/pdf")
    assert await r2.get("resumes/abc.pdf") == b"%PDF-1"


async def test_r2_missing_is_not_found(r2: R2FileStore) -> None:
    with pytest.raises(NotFoundError):
        await r2.get("resumes/none.pdf")


async def test_r2_other_client_errors_are_upstream() -> None:
    with mock_aws():  # bucket never created
        store = R2FileStore("https://s3.amazonaws.com", "missing-bucket", "id", "secret")
        with pytest.raises(UpstreamError):
            await store.put("k", b"x", "application/pdf")
        with pytest.raises(UpstreamError):
            await store.get("k")


async def test_r2_network_errors_are_upstream(monkeypatch: pytest.MonkeyPatch) -> None:
    store = R2FileStore("https://example.invalid", "b", "id", "secret")

    def boom(**_: object) -> None:
        raise EndpointConnectionError(endpoint_url="https://example.invalid")

    monkeypatch.setattr(store._s3, "get_object", boom)
    with pytest.raises(UpstreamError):
        await store.get("k")
