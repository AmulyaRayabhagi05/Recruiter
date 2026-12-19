"""The loader script end to end against local Atlas (offline extractor, pinned by conftest)."""

import argparse
from pathlib import Path

import pytest
from pymongo import AsyncMongoClient

from app.core.config import get_settings
from app.repositories.mongo import Document
from scripts.load_resumes import load
from tests.fakes.pdf_builder import build_pdf
from tests.fakes.sample_resume import SAMPLE_TEXT
from tests.integration.conftest import TEST_URI


async def test_load_folder_into_mongo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILE_STORE_DIR", str(tmp_path / "store"))
    get_settings.cache_clear()
    pdfs = tmp_path / "pdfs"
    pdfs.mkdir()
    (pdfs / "10554236.pdf").write_bytes(build_pdf(SAMPLE_TEXT))
    db_name = f"test_load_{tmp_path.name[-8:]}"
    args = argparse.Namespace(
        dir=str(pdfs), uri=TEST_URI, db=db_name, allow_cloud=False, queue_only=False
    )
    client: AsyncMongoClient[Document] = AsyncMongoClient(TEST_URI)
    try:
        assert await load(args) == {"queued": 1, "done": 1}
        assert await load(args) == {"already_loaded": 1}  # reload is a no-op
        doc = await client[db_name].resumes.find_one({"external_id": "10554236"})
        assert doc is not None and doc["name"] == "Jane Doe"
    finally:
        await client.drop_database(db_name)
        await client.close()


async def test_missing_folder(tmp_path: Path) -> None:
    args = argparse.Namespace(dir=str(tmp_path / "nope"), queue_only=False)
    with pytest.raises(SystemExit, match="Not a folder"):
        await load(args)
