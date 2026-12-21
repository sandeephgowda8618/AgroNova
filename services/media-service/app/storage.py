"""Object storage behind one interface: MinIO in the stack, in-memory in tests (AGN-DOC-05 §5: injectable clients)."""
import asyncio
import io
from datetime import timedelta
from typing import Protocol
from urllib.parse import urlencode


class ObjectStore(Protocol):
    async def ensure_buckets(self, buckets: list[str]) -> None: ...
    async def presign_put(self, bucket: str, key: str, ttl_s: int, content_type: str) -> str: ...
    async def presign_get(self, bucket: str, key: str, ttl_s: int, filename: str, content_type: str) -> str: ...
    async def get(self, bucket: str, key: str, max_bytes: int) -> bytes | None: ...
    async def put(self, bucket: str, key: str, data: bytes, content_type: str) -> None: ...
    async def delete(self, bucket: str, key: str) -> None: ...


class MinioStore:
    def __init__(self, endpoint: str, public_endpoint: str, access_key: str, secret_key: str, secure: bool,
                 region: str) -> None:
        from minio import Minio

        self.client = Minio(endpoint, access_key=access_key, secret_key=secret_key, secure=secure, region=region)
        # Presigned URLs are signed for the host the browser will use.
        self.public = Minio(public_endpoint, access_key=access_key, secret_key=secret_key, secure=secure, region=region)

    async def ensure_buckets(self, buckets: list[str]) -> None:
        def _run():
            for b in buckets:
                if not self.client.bucket_exists(b):
                    self.client.make_bucket(b)
        await asyncio.to_thread(_run)

    async def presign_put(self, bucket, key, ttl_s, content_type):
        return await asyncio.to_thread(self.public.presigned_put_object, bucket, key, timedelta(seconds=ttl_s))

    async def presign_get(self, bucket, key, ttl_s, filename, content_type):
        headers = {"response-content-disposition": f'attachment; filename="{filename}"',
                   "response-content-type": content_type}
        return await asyncio.to_thread(self.public.presigned_get_object, bucket, key, timedelta(seconds=ttl_s),
                                       headers)

    async def get(self, bucket, key, max_bytes):
        from minio.error import S3Error

        def _run():
            try:
                resp = self.client.get_object(bucket, key)
            except S3Error as exc:
                if exc.code in ("NoSuchKey", "NoSuchBucket"):
                    return None
                raise
            try:
                return resp.read(max_bytes + 1)
            finally:
                resp.close()
                resp.release_conn()
        return await asyncio.to_thread(_run)

    async def put(self, bucket, key, data, content_type):
        await asyncio.to_thread(self.client.put_object, bucket, key, io.BytesIO(data), len(data),
                                content_type=content_type)

    async def delete(self, bucket, key):
        await asyncio.to_thread(self.client.remove_object, bucket, key)


class MemoryStore:
    """Test double with the same behaviour; presigned URLs point at a fake host."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], tuple[bytes, str]] = {}
        self.buckets: set[str] = set()

    async def ensure_buckets(self, buckets):
        self.buckets |= set(buckets)

    async def presign_put(self, bucket, key, ttl_s, content_type):
        return f"http://minio.test/{bucket}/{key}?" + urlencode({"X-Amz-Expires": ttl_s, "op": "put"})

    async def presign_get(self, bucket, key, ttl_s, filename, content_type):
        return f"http://minio.test/{bucket}/{key}?" + urlencode(
            {"X-Amz-Expires": ttl_s, "response-content-disposition": f'attachment; filename="{filename}"'})

    async def get(self, bucket, key, max_bytes):
        obj = self.objects.get((bucket, key))
        return obj[0][:max_bytes + 1] if obj else None

    async def put(self, bucket, key, data, content_type):
        self.objects[(bucket, key)] = (data, content_type)

    async def delete(self, bucket, key):
        self.objects.pop((bucket, key), None)
