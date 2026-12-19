"""Shared --uri/--db arguments for scripts, with a guard against touching the cloud by accident.

Defaults come from Settings (so `.env`). Because `.env` usually points at Atlas cloud,
a cloud URI is refused unless --allow-cloud is passed explicitly.
"""

import argparse

from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from app.core.config import get_settings
from app.repositories.mongo import Document, get_database

LOCAL_URI = "mongodb://localhost:27017/?directConnection=true"


def is_cloud(uri: str) -> bool:
    return "mongodb.net" in uri


def add_target_args(parser: argparse.ArgumentParser, default_uri: str | None = None) -> None:
    settings = get_settings()
    parser.add_argument("--uri", default=default_uri or settings.mongodb_uri.get_secret_value())
    parser.add_argument("--db", default=settings.mongodb_db)
    parser.add_argument("--allow-cloud", action="store_true", help="permit an Atlas cloud URI")


def open_db(args: argparse.Namespace) -> tuple[AsyncMongoClient[Document], AsyncDatabase[Document]]:
    """Raises SystemExit for a cloud URI without --allow-cloud."""
    if is_cloud(args.uri) and not args.allow_cloud:
        raise SystemExit("Refusing to use a cloud cluster without --allow-cloud")
    client: AsyncMongoClient[Document] = AsyncMongoClient(args.uri, serverSelectionTimeoutMS=5000)
    return client, get_database(client, args.db)
