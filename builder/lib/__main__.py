"""Start the builder's servers: `python -m lib` from the builder folder. The API on BUILDER_API_PORT and the preview
server on BUILDER_PREVIEW_PORT, in one process."""
import threading

import uvicorn

from lib import settings


def main() -> None:
    preview = uvicorn.Server(uvicorn.Config("lib.api.preview:app", host=settings.API_HOST, port=settings.PREVIEW_PORT, log_level="warning"))
    threading.Thread(target=preview.run, name="preview", daemon=True).start()
    print(f"API      http://localhost:{settings.API_PORT}\nPreviews {settings.preview_url('<project>')}\nData     {settings.DATA}", flush=True)
    uvicorn.run("lib.api.app:app", host=settings.API_HOST, port=settings.API_PORT, log_level="info")


if __name__ == "__main__":
    main()
