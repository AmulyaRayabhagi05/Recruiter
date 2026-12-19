"""Where original PDFs live. Local disk for local/mock, Cloudflare R2 for staging/prod."""

from typing import Protocol


class FileStore(Protocol):
    async def put(self, key: str, data: bytes, content_type: str) -> None:
        """Store `data` under `key`, overwriting. Raises UpstreamError if storage fails."""
        ...

    async def get(self, key: str) -> bytes:
        """Raises NotFoundError if `key` doesn't exist, UpstreamError if storage fails."""
        ...
