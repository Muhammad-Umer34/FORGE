# D:\FYP\FORGE-1\backend\services\storage.py
"""
File storage for owners' images, visitors' uploads and site downloads (D-270): Supabase Storage through its REST API
with the service key, which stays in FORGE's backend. Three buckets:
  site-images      public: the owner's pictures, read by the sites from Supabase's CDN
  visitor-uploads  private: what visitors attach to a form; the owner opens it through a signed link
  site-downloads   private: a zip of a built site, opened through a signed link
Paths start with the project id, so a project's files are found and removed together.
"""
from typing import Protocol

import httpx

from backend.core.config import settings

IMAGES, VISITOR_FILES, DOWNLOADS = "site-images", "visitor-uploads", "site-downloads"
TIMEOUT = httpx.Timeout(30.0)


class StorageError(RuntimeError):
    """Storage could not be reached or refused the file; worded for the owner by the caller."""


class Storage(Protocol):
    async def put(self, bucket: str, path: str, data: bytes, mime: str) -> None: ...
    async def delete(self, bucket: str, paths: list[str]) -> None: ...
    async def delete_prefix(self, bucket: str, prefix: str) -> None: ...
    async def signed_url(self, bucket: str, path: str, seconds: int = 600) -> str: ...
    def public_url(self, bucket: str, path: str) -> str: ...


class SupabaseStorage:
    def __init__(self, url: str, key: str):
        self.base = f"{url.rstrip('/')}/storage/v1"
        self.headers = {"Authorization": f"Bearer {key}", "apikey": key}

    async def _call(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT, headers=self.headers) as client:
                res = await client.request(method, f"{self.base}/{path}", **kwargs)
        except httpx.HTTPError as error:
            raise StorageError(f"storage unreachable: {type(error).__name__}") from error
        if res.status_code >= 400:
            raise StorageError(f"storage refused ({res.status_code}): {res.text[:200]}")
        return res

    async def put(self, bucket: str, path: str, data: bytes, mime: str) -> None:
        await self._call("POST", f"object/{bucket}/{path}", content=data,
                         headers={"Content-Type": mime, "x-upsert": "true", "Cache-Control": "max-age=31536000"})

    async def delete(self, bucket: str, paths: list[str]) -> None:
        if paths:
            await self._call("DELETE", f"object/{bucket}", json={"prefixes": paths})

    async def delete_prefix(self, bucket: str, prefix: str) -> None:
        """Every file under `<prefix>/` (a project's folder), a page of 1000 at a time."""
        while True:
            res = await self._call("POST", f"object/list/{bucket}", json={"prefix": prefix, "limit": 1000})
            names = [f"{prefix}/{o['name']}" for o in res.json() if o.get("id")]   # folders have no id
            if not names:
                return
            await self.delete(bucket, names)

    async def signed_url(self, bucket: str, path: str, seconds: int = 600) -> str:
        res = await self._call("POST", f"object/sign/{bucket}/{path}", json={"expiresIn": seconds})
        return f"{self.base}{res.json()['signedURL']}"

    def public_url(self, bucket: str, path: str) -> str:
        return f"{self.base}/object/public/{bucket}/{path}"


class MemoryStorage:
    """For tests and for a FORGE without storage keys: files kept in memory, same interface."""

    def __init__(self):
        self.files: dict[tuple[str, str], tuple[bytes, str]] = {}

    async def put(self, bucket, path, data, mime):
        self.files[(bucket, path)] = (data, mime)

    async def delete(self, bucket, paths):
        for p in paths:
            self.files.pop((bucket, p), None)

    async def delete_prefix(self, bucket, prefix):
        await self.delete(bucket, [p for b, p in self.files if b == bucket and p.startswith(prefix + "/")])

    async def signed_url(self, bucket, path, seconds=600):
        return f"memory://{bucket}/{path}?expires={seconds}"

    def public_url(self, bucket, path):
        return f"https://storage.test/{bucket}/{path}"


_active: Storage | None = None


def active() -> Storage | None:
    """The configured storage, or None when SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are not set."""
    global _active
    if _active is None and settings.SUPABASE_URL and settings.SUPABASE_SERVICE_ROLE_KEY:
        _active = SupabaseStorage(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_ROLE_KEY)
    return _active


def use(storage: Storage | None) -> None:
    """Tests: put a MemoryStorage in place (None goes back to the configured one)."""
    global _active
    _active = storage
