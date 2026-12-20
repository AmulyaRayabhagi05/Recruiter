"""Integration fixtures: a real MongoDB (local Atlas), a fresh database per test.

Start it with:  docker compose up -d mongo
These tests refuse to run against a cloud cluster, so they can never touch real data.
"""

import os
import uuid
from collections.abc import AsyncIterator

import pytest
from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase
from pymongo.errors import ServerSelectionTimeoutError

from app.repositories.mongo import Document, get_database

TEST_URI = os.environ.get("TEST_MONGODB_URI", "mongodb://localhost:27017/?directConnection=true")
# A cold Atlas Local container can take a while to start its search node.
SEARCH_WAIT_S = 120


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "tests/integration" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.integration)


@pytest.fixture
async def db() -> AsyncIterator[AsyncDatabase[Document]]:
    if "mongodb.net" in TEST_URI:
        pytest.fail("Integration tests must not run against a cloud cluster")
    client: AsyncMongoClient[Document] = AsyncMongoClient(TEST_URI, serverSelectionTimeoutMS=3000)
    name = f"test_{uuid.uuid4().hex[:12]}"
    try:
        await client.admin.command("ping")
    except ServerSelectionTimeoutError:
        await client.close()
        pytest.fail(f"MongoDB not reachable at {TEST_URI}. Start it: docker compose up -d mongo")
    try:
        yield get_database(client, name)
    finally:
        await client.drop_database(name)
        await client.close()
