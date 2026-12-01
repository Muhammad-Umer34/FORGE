# D:\FYP\FORGE-1\backend\services\images.py
"""
Every picture an owner or a visitor uploads goes through here before it is stored (D-270):
- the type comes from the file's first bytes (PNG, JPEG, WebP; never SVG, which can carry scripts);
- the picture is decoded and saved again, so nothing but pixels survives: no location or camera data from a phone,
  no file that only pretends to be an image;
- it is saved in three widths (400, 800, 1600 px, never enlarged) as WebP, so phones load the small one.
"""
import io
import uuid

import hashlib
import textwrap

from PIL import Image, ImageDraw, ImageFont, ImageOps, UnidentifiedImageError

from backend.services import storage

SIZES = (400, 800, 1600)
MAX_PIXELS = 40_000_000            # refuse decompression bombs before decoding
_SIGNATURES = [(b"\x89PNG\r\n\x1a\n", "image/png"), (b"\xff\xd8\xff", "image/jpeg")]


class ImageRefused(ValueError):
    """Worded for the person who uploaded it."""


def image_type(data: bytes) -> str | None:
    """The mime type of a PNG, JPEG or WebP, told by its first bytes; None for anything else."""
    for signature, mime in _SIGNATURES:
        if data.startswith(signature):
            return mime
    return "image/webp" if data[:4] == b"RIFF" and data[8:12] == b"WEBP" else None


def variants(data: bytes) -> dict[int, bytes]:
    """{width: WebP bytes} for the three widths, from the decoded pixels only."""
    if not image_type(data):
        raise ImageRefused("Please upload a PNG, JPEG or WebP picture.")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS:
                raise ImageRefused("That picture is too large. Please upload a smaller one.")
            image = ImageOps.exif_transpose(image)          # phones store the turn in the data we drop
            image = image.convert("RGBA" if image.mode in ("RGBA", "LA", "P") else "RGB")
            out = {}
            for width in SIZES:
                copy = image.copy()
                copy.thumbnail((width, width * 4))           # width first; very tall pictures stay readable
                buffer = io.BytesIO()
                copy.save(buffer, "WEBP", quality=80, method=4)   # no exif= argument: nothing else is written
                out[width] = buffer.getvalue()
            return out
    except ImageRefused:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, SyntaxError) as error:
        raise ImageRefused("We couldn't open that picture. Please upload a PNG, JPEG or WebP file.") from error


ICON_SIZES = (32, 180)            # browser tab, phone home screen


def icons(data: bytes) -> dict[int, bytes]:
    """{size: PNG bytes}: the logo centred on a transparent square, for the favicon and the home-screen icon."""
    with Image.open(io.BytesIO(variants(data)[400])) as image:      # already cleaned
        image = image.convert("RGBA")
        out = {}
        for size in ICON_SIZES:
            square = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            copy = image.copy()
            copy.thumbnail((size, size))
            square.paste(copy, ((size - copy.width) // 2, (size - copy.height) // 2), copy)
            buffer = io.BytesIO()
            square.save(buffer, "PNG")
            out[size] = buffer.getvalue()
        return out


SHARE_SIZE = (1200, 630)          # what WhatsApp, Facebook and X show for a shared link


def _ink_on(colour: tuple[int, int, int]) -> tuple[int, int, int]:
    """White on a dark brand colour, near-black on a light one."""
    r, g, b = colour
    return (255, 255, 255) if 0.299 * r + 0.587 * g + 0.114 * b < 150 else (24, 24, 27)


def share_card(name: str, headline: str, colour: str, logo: bytes | None = None) -> bytes:
    """The card a shared link shows (D-270): the brand colour, the logo, the business name and the headline. PNG."""
    try:
        bg = tuple(int(colour.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        bg = (154, 52, 18)
    ink = _ink_on(bg)
    card = Image.new("RGB", SHARE_SIZE, bg)
    draw = ImageDraw.Draw(card)
    x, y = 80, 90
    if logo:
        try:
            with Image.open(io.BytesIO(variants(logo)[400])) as image:
                image = image.convert("RGBA")
                image.thumbnail((160, 160))
                plate = Image.new("RGBA", (image.width + 32, image.height + 32), (255, 255, 255, 255))
                plate.paste(image, (16, 16), image)
                card.paste(plate, (x, y), plate)
                y += plate.height + 40
        except ImageRefused:
            pass
    draw.text((x, y), name[:40], font=ImageFont.load_default(size=72), fill=ink)
    y += 100
    for line in textwrap.wrap(headline, 38)[:3]:
        draw.text((x, y), line, font=ImageFont.load_default(size=44), fill=ink)
        y += 58
    buffer = io.BytesIO()
    card.save(buffer, "PNG")
    return buffer.getvalue()


async def store_share_card(project_id: str, card: bytes) -> str:
    """The card's public link; the same card keeps the same link (named by its content)."""
    store_to = storage.active()
    if store_to is None:
        raise storage.StorageError("storage is not set up")
    path = f"{project_id}/share-{hashlib.sha256(card).hexdigest()[:16]}.png"
    await store_to.put(storage.IMAGES, path, card, "image/png")
    return store_to.public_url(storage.IMAGES, path)


def sized(url: str, width: int) -> str:
    """The same picture at another stored width (urls end in -1600.webp)."""
    return url.replace("-1600.webp", f"-{width}.webp") if url.endswith("-1600.webp") else url


async def store(project_id: str, data: bytes, bucket: str = storage.IMAGES, with_icons: bool = False) -> dict:
    """Clean and store one picture: {"path": base path, "url": the 1600 px link (public bucket)}. A logo also gets
    its icons (`<base>-icon-32.png`, `-icon-180.png`). Raises ImageRefused for a bad picture and
    storage.StorageError when storage fails or is not set up."""
    store_to = storage.active()
    if store_to is None:
        raise storage.StorageError("storage is not set up (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)")
    files = variants(data)
    base = f"{project_id}/{uuid.uuid4().hex}"
    for width, content in files.items():
        await store_to.put(bucket, f"{base}-{width}.webp", content, "image/webp")
    if with_icons:
        for size, content in icons(data).items():
            await store_to.put(bucket, f"{base}-icon-{size}.png", content, "image/png")
    return {"path": base, "url": store_to.public_url(bucket, f"{base}-1600.webp")}


async def remove(path: str | None, bucket: str = storage.IMAGES) -> None:
    """All widths of one stored picture; nothing when it was never stored there."""
    store_to = storage.active()
    if path and store_to:
        await store_to.delete(bucket, [f"{path}-{w}.webp" for w in SIZES] + [f"{path}-icon-{s}.png" for s in ICON_SIZES])
