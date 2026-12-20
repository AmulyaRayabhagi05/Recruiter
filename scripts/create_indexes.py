"""Create every index, search indexes included (idempotent). The app also does this at startup.

python -m scripts.create_indexes                 # local / whatever .env points to
python -m scripts.create_indexes --allow-cloud   # Atlas cloud
"""

import argparse
import asyncio

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.repositories.indexes import ensure_indexes, ensure_search_indexes
from scripts.db_target import add_target_args, open_db


async def main(args: argparse.Namespace) -> None:
    client, db = open_db(args)
    try:
        await ensure_indexes(db)
        await ensure_search_indexes(db, get_settings().embedding_dim)
    finally:
        await client.close()


if __name__ == "__main__":
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    add_target_args(parser)
    asyncio.run(main(parser.parse_args()))
