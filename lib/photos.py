"""
Stock photos for the generated sites, from Pixabay. The Builder only reads descriptions and names a number: this file
does the searching and the downloading, so the key and Pixabay's addresses never reach a model or a site.

Every problem is a PhotoError in plain words. The search address holds the key, so an httpx error is never shown or
chained, and httpx's own request log is switched off.
"""
import json
import logging
import re
from datetime import datetime, timedelta, timezone

import httpx

from lib import db, settings

API = "https://pixabay.com/api/"
HOST = "pixabay.com"
MAX_BYTES = 3_000_000
SHAPES = {"wide": "horizontal", "tall": "vertical"}
KEEP = timedelta(hours=24)                       # Pixabay's rule: remember search answers for 24 hours
logging.getLogger("httpx").setLevel(logging.WARNING)


class PhotoError(Exception):
    """Told to the Builder as it is."""


def ready() -> bool:
    return settings.PHOTOS and bool(settings.PIXABAY_API_KEY)


def search(query: str, shape: str) -> list[dict]:
    """Photos for `query`, best first, without the ones Pixabay marks as AI-made or low quality."""
    query = " ".join(query.lower().split())[:100]                # 100 characters is Pixabay's limit
    key, now = f"{shape}:{query}", datetime.now(timezone.utc)
    db.run("DELETE FROM photo_searches WHERE at < ?", (now - KEEP).isoformat())
    if kept := db.one("SELECT answer FROM photo_searches WHERE query = ?", key):
        return json.loads(kept["answer"])
    try:
        reply = httpx.get(API, timeout=15, params={
            "key": settings.PIXABAY_API_KEY, "q": query, "orientation": SHAPES[shape], "image_type": "photo",
            "safesearch": "true", "per_page": 30})
        hits = reply.json()["hits"] if reply.status_code == 200 else None
        found = None if hits is None else [_photo(h) for h in hits if not h.get("isAiGenerated") and not h.get("isLowQuality")]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise PhotoError("the photo service could not be reached") from None
    if found is None:
        raise PhotoError("the photo service is busy" if reply.status_code == 429 else "the photo service refused the search")
    db.run("INSERT OR REPLACE INTO photo_searches VALUES (?,?,?)", key, json.dumps(found), now.isoformat())
    return found


def _photo(hit: dict) -> dict:
    wide, high = int(hit["imageWidth"]), int(hit["imageHeight"])
    scale = min(1, 1280 / max(wide, high))                       # largeImageURL is at most 1280 pixels on a side
    text = " ".join(str(hit.get("description") or hit.get("tags") or "").split())[:160]
    return {"id": int(hit["id"]), "description": text, "url": hit["largeImageURL"], "page": hit["pageURL"],
            "photographer": str(hit.get("user", "")), "width": round(wide * scale), "height": round(high * scale)}


def download(url: str) -> bytes:
    """The photo's bytes: only from Pixabay, only a JPEG, at most MAX_BYTES. Redirects are not followed."""
    data = b""
    try:
        address = httpx.URL(url)
        if address.scheme != "https" or address.host != HOST:
            raise PhotoError("the photo is not on the photo service's own address")
        with httpx.stream("GET", address, timeout=20) as reply:
            if reply.status_code != 200:
                raise PhotoError("the photo could not be downloaded")
            for part in reply.iter_bytes():
                data += part
                if len(data) > MAX_BYTES:
                    raise PhotoError("the photo is too large")
    except (httpx.HTTPError, httpx.InvalidURL):
        raise PhotoError("the photo could not be downloaded") from None
    if not data.startswith(b"\xff\xd8\xff"):
        raise PhotoError("the file is not a photo")
    return data


def file_name(query: str, photo_id: int) -> str:
    return "-".join([*re.findall(r"[a-z0-9]+", query.lower())[:4], str(photo_id)]) + ".jpg"
