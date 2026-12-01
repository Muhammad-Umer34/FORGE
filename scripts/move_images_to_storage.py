"""Move pictures uploaded before Supabase Storage (D-270) out of the database: each site_assets row that still holds
its bytes is cleaned, stored in three widths, and keeps only the link. Ids stay the same, so the business details
that name them and the site rows that point at /api/photos/<id> keep working. Safe to run again.

    .venv/Scripts/python.exe scripts/move_images_to_storage.py            # what would move
    .venv/Scripts/python.exe scripts/move_images_to_storage.py --apply    # move it
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import psycopg  # noqa: E402

from backend.core.config import settings  # noqa: E402
from backend.db.checkpoints import libpq_url  # noqa: E402
from backend.services import images, storage  # noqa: E402


async def main(apply: bool) -> None:
    if storage.active() is None:
        sys.exit("Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY in .env first.")
    with psycopg.connect(libpq_url(settings.SUPABASE_DB_URL), prepare_threshold=None) as conn:
        rows = conn.execute("SELECT id, project_id, key, bytes FROM site_assets WHERE url IS NULL AND bytes IS NOT NULL"
                            ).fetchall()
        print(f"{len(rows)} picture(s) still in the database")
        for asset_id, project_id, key, data in rows:
            if not apply:
                print(f"  would move {key} of project {project_id} ({len(data)} bytes)")
                continue
            try:
                stored = await images.store(str(project_id), bytes(data))
            except images.ImageRefused as error:
                print(f"  skipped {asset_id}: {error}")
                continue
            conn.execute("UPDATE site_assets SET url = %s, path = %s, mime = 'image/webp', bytes = NULL WHERE id = %s",
                         (stored["url"], stored["path"], asset_id))
            conn.commit()
            print(f"  moved {key} of project {project_id}")


asyncio.run(main("--apply" in sys.argv), loop_factory=asyncio.SelectorEventLoop)
