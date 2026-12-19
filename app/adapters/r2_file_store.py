"""FileStore on Cloudflare R2 (S3-compatible API): staging/production.

boto3 is synchronous, so calls run in a worker thread. Chosen over an async S3
client because boto3 is the reference S3 implementation R2 documents and tests
against; the thread hop costs microseconds next to the network round trip.
"""

import asyncio
from typing import TYPE_CHECKING

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from app.core.errors import NotFoundError, UpstreamError

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client


class R2FileStore:
    def __init__(self, endpoint_url: str, bucket: str, access_key_id: str, secret: str) -> None:
        self._bucket = bucket
        self._s3: S3Client = boto3.client(
            "s3",
            endpoint_url=endpoint_url,
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret,
            region_name="auto",  # R2 ignores regions; "auto" is what Cloudflare documents
            config=Config(retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=5),
        )

    async def put(self, key: str, data: bytes, content_type: str) -> None:
        try:
            await asyncio.to_thread(
                self._s3.put_object,
                Bucket=self._bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
        except (BotoCoreError, ClientError) as exc:
            raise UpstreamError("File storage write failed") from exc

    async def get(self, key: str) -> bytes:
        try:
            obj = await asyncio.to_thread(self._s3.get_object, Bucket=self._bucket, Key=key)
            body: bytes = await asyncio.to_thread(obj["Body"].read)
            return body
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("NoSuchKey", "404"):
                raise NotFoundError("Stored file not found") from exc
            raise UpstreamError("File storage read failed") from exc
        except BotoCoreError as exc:
            raise UpstreamError("File storage read failed") from exc
