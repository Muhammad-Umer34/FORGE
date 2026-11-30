# D:\FYP\FORGE-1\agents\preview.py
"""
Live preview of a generated site (D-240): `next dev` on FORGE's server, in a build folder made by the build worker
(template, catalogue, the site's files, a link to the shared packages). The studio shows it in a frame. Files
written later go into the same folder, and the dev server's WebSocket updates the open page, so the owner watches
the site appear page by page. Uses webpack, as in the WebContainers spike (Turbopack refuses the linked packages
in dev). Every file is made by code (no model-written code yet), and the server listens on 127.0.0.1 only.
"""
import json
import socket
import subprocess
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from agents import build_worker as bw

READY_TIMEOUT_SECONDS = 120        # PLACEHOLDER: first start of next dev took about 10-20 s locally
# shortcut: one preview at a time (starting one stops the last); a pool with idle time-outs for several users later.
_running: dict[str, "Preview"] = {}
_lock = threading.Lock()

# Sharing (D-256): scripts/share.py tunnels the studio and the preview to public addresses and writes this file;
# while it exists the preview uses its fixed port and the studio shows its public address. Read on every use, so
# starting or stopping sharing needs no restart. The file holds addresses only, never keys.
SHARE_FILE = bw.ROOT / ".forge_share.json"


def sharing() -> dict:
    try:
        return json.loads(SHARE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


class PreviewError(Exception):
    """The preview could not start. The run carries on without it."""


@dataclass
class Preview:
    request_id: str
    folder: Path
    port: int
    proc: subprocess.Popen
    log: deque = field(default_factory=lambda: deque(maxlen=60))

    @property
    def local_url(self) -> str:
        """Where FORGE itself reaches the preview (the integration live check)."""
        return f"http://localhost:{self.port}"

    @property
    def url(self) -> str:
        """Where the owner's browser reaches it: the public address while sharing (D-256)."""
        public = sharing().get("preview_url")
        return public if public and self.port == sharing().get("preview_port") else self.local_url

    def write(self, files: dict[str, str | bytes]) -> None:
        """Write files into the running site; the dev server picks them up and updates the open page. Bytes are
        written as they are (the owner's images, D-259)."""
        for rel, content in files.items():
            target = bw._safe_path(self.folder, rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                target.write_bytes(content)
            else:
                target.write_text(content, encoding="utf-8")


def _free_port() -> int:
    if port := sharing().get("preview_port"):           # sharing: the port the tunnel points at
        return int(port)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _drain(preview: Preview, ready: threading.Event) -> None:
    """Read the dev server's output for as long as it runs (a full pipe would stop it) and spot 'Ready'."""
    for line in preview.proc.stdout:
        preview.log.append(line.rstrip())
        if "Ready" in line:                  # next dev prints "✓ Ready in 2.1s"
            ready.set()
    ready.set()


_site_keys: dict[str, str] = {}             # request id -> the preview key of its site's storage (D-247)


def set_site_key(request_id: str, key: str) -> None:
    """The key the preview's server sends to FORGE's site data API; kept only in memory, never written to a file."""
    with _lock:
        _site_keys[request_id] = key


def site_key(request_id: str) -> str | None:
    with _lock:
        return _site_keys.get(request_id)


def site_env(request_id: str) -> dict[str, str]:
    from backend.core.config import settings
    with _lock:
        key = _site_keys.get(request_id)
    return {"FORGE_API_URL": settings.FORGE_API_URL, "FORGE_SITE_KEY": key} if key else {}


def start(request_id: str, files: dict[str, str]) -> Preview:
    """A running preview of these files. Stops any other preview first."""
    stop_all()
    try:
        # a fresh folder per start: another process (the demo script) may still hold an older preview's folder
        folder = bw.prepare(files, build_id=f"preview-{request_id[-12:]}-{uuid.uuid4().hex[:6]}")
    except bw.BuildError as error:
        raise PreviewError(str(error)) from error
    port = _free_port()
    proc = subprocess.Popen([bw._tool(folder, "next"), "dev", "--webpack", "-p", str(port), "-H", "127.0.0.1"],
                            cwd=folder, env={**bw.build_env(), **site_env(request_id)}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, encoding="utf-8", errors="replace")
    preview, ready = Preview(request_id, folder, port, proc), threading.Event()
    threading.Thread(target=_drain, args=(preview, ready), daemon=True).start()
    if not ready.wait(READY_TIMEOUT_SECONDS) or proc.poll() is not None:
        _stop(preview)
        raise PreviewError("the preview server did not start: " + " | ".join(list(preview.log)[-5:]))
    with _lock:
        _running[request_id] = preview
    return preview


def get(request_id: str) -> Preview | None:
    with _lock:
        return _running.get(request_id)


def _stop(preview: Preview) -> None:
    if preview.proc.poll() is None:
        bw._kill_tree(preview.proc)
    time.sleep(0.5)                          # Windows releases the folder's files a moment after the process ends
    try:
        bw.cleanup(preview.folder)
    except OSError:
        pass                                 # a file still held; the next start of this request makes a fresh folder


def stop_all() -> None:
    """Stop every preview (server shutdown, or before a new one starts)."""
    with _lock:
        running = list(_running.values())
        _running.clear()
    for preview in running:
        _stop(preview)
