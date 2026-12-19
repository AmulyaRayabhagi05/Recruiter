"""In-memory FileStore for unit tests."""

from app.core.errors import NotFoundError


class FakeFileStore:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        self.files[key] = data

    async def get(self, key: str) -> bytes:
        if key not in self.files:
            raise NotFoundError(f"No file {key}")
        return self.files[key]
