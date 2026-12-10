# D:\FYP\FORGE-1\agents\preview.py
"""
Live preview of a generated site (D-240): `next dev` on FORGE's server, in a build folder made by the build worker
(template, catalogue, the site's files, a link to the shared packages). The studio shows it in a frame. Files
written later go into the same folder, and the dev server's WebSocket updates the open page, so the owner watches
the site appear page by page. Uses webpack, as in the WebContainers spike (Turbopack refuses the linked packages
in dev). The server listens on 127.0.0.1 only. Model-written parts reach it only after the safety scan passed, and they
are loaded with `ssr: false`, so the dev server never runs them; only the browser showing the preview does (D-401).
"""
import json
import re
import shutil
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
# Several previews run at once, one per request, each on its own port (and its own public address while sharing).
# Past MAX_PREVIEWS the one used longest ago is stopped; its owner's studio starts it again when it is opened (D-276).
MAX_PREVIEWS = 3
TUNNEL_TIMEOUT_SECONDS = 25        # waiting for cloudflared to print the preview's public address
_TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
_running: dict[str, "Preview"] = {}
_lock = threading.Lock()

# Sharing (D-256, D-276): scripts/share.py tunnels the studio to a public address and writes this file with
# {"preview_tunnels": true}; while it exists every preview gets its own tunnel and the studio shows that preview's own
# public address. Read on every use, so starting or stopping sharing needs no restart. It holds no keys.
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
    tunnel: subprocess.Popen | None = None      # this preview's own tunnel while sharing
    public_url: str | None = None
    ready: bool = False
    used: float = field(default_factory=time.monotonic)      # last start or use, for the oldest-first stop

    @property
    def local_url(self) -> str:
        """Where FORGE itself reaches the preview (the integration live check)."""
        return f"http://localhost:{self.port}"

    @property
    def url(self) -> str:
        """Where the owner's browser reaches it: its own public address while sharing (D-256), else the local one."""
        return self.public_url or self.local_url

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
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _open_tunnel(port: int) -> tuple[subprocess.Popen | None, str | None]:
    """A quick Cloudflare tunnel to this preview alone and its public address; (None, None) when cloudflared is
    missing or gives no address in time (the preview then stays on its local address)."""
    exe = shutil.which("cloudflared")
    if not exe:
        return None, None
    proc = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://localhost:{port}"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    found: list[str] = []

    def read():                                    # keep draining: a full pipe would stop cloudflared
        for line in proc.stdout:
            if not found and (m := _TUNNEL_URL.search(line)):
                found.append(m.group(0))
    threading.Thread(target=read, daemon=True).start()
    deadline = time.monotonic() + TUNNEL_TIMEOUT_SECONDS
    while not found and proc.poll() is None and time.monotonic() < deadline:
        time.sleep(0.1)
    if not found:
        bw._kill_tree(proc)
        return None, None
    return proc, found[0]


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
    """A running preview of these files. Replaces this request's own earlier preview and, when MAX_PREVIEWS are
    already running, stops the one used longest ago. Other requests' previews keep running (D-276)."""
    with _lock:
        out = [p for p in [_running.pop(request_id, None)] if p]
        others = sorted(_running.values(), key=lambda p: p.used)
        for old in others[:max(0, len(others) - (MAX_PREVIEWS - 1))]:
            out.append(_running.pop(old.request_id))
            _stopped[old.request_id] = "too_many_previews"     # its studio is told so and asks again (KI-47)
        _stopped.pop(request_id, None)
    for old in out:
        _stop(old)
    try:
        # a fresh folder per start: another process (the demo script) may still hold an older preview's folder
        folder = bw.prepare(files, build_id=f"preview-{request_id[-12:]}-{uuid.uuid4().hex[:6]}")
    except bw.BuildError as error:
        raise PreviewError(str(error)) from error
    preview = None
    for _ in range(PORT_TRIES):          # a free port can be taken between the check and the server's bind (D-404)
        preview = _launch(request_id, folder, _free_port())
        if preview.proc.poll() is None:
            break
        if not any(_PORT_TAKEN in line for line in preview.log):
            break
    if preview.proc.poll() is not None or not preview.ready:
        _stop(preview)
        raise PreviewError("the preview server did not start: " + " | ".join(list(preview.log)[-5:]))
    if sharing().get("preview_tunnels"):
        preview.tunnel, preview.public_url = _open_tunnel(port)
    with _lock:
        _running[request_id] = preview
    return preview


PORT_TRIES = 3
_PORT_TAKEN = "EADDRINUSE"
_stopped: dict[str, str] = {}               # request id -> why its preview was stopped by FORGE (KI-47)


def _launch(request_id: str, folder: Path, port: int) -> Preview:
    """Start `next dev` on this port and wait until it is ready or has ended."""
    proc = subprocess.Popen([bw._tool(folder, "next"), "dev", "--webpack", "-p", str(port), "-H", "127.0.0.1"],
                            cwd=folder, env={**bw.build_env(), **site_env(request_id)}, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    preview, ready = Preview(request_id, folder, port, proc), threading.Event()
    threading.Thread(target=_drain, args=(preview, ready), daemon=True).start()
    preview.ready = ready.wait(READY_TIMEOUT_SECONDS)
    if preview.proc.poll() is not None:
        time.sleep(0.2)                      # let the reader take the last lines (the reason it ended)
    return preview


def status(request_id: str) -> dict:
    """What the studio needs to know about a request's preview: running (with its address), or stopped and why
    ("too_many_previews": FORGE stopped it for a newer one; "not_running": never started here or the server
    restarted). The studio asks for it again with POST .../preview (KI-47)."""
    live = get(request_id)
    if live:
        return {"running": True, "url": live.url}
    with _lock:
        why = _stopped.get(request_id, "not_running")
    return {"running": False, "url": None, "stopped": why}


def get(request_id: str) -> Preview | None:
    with _lock:
        live = _running.get(request_id)
        if live:
            live.used = time.monotonic()
        return live


def _stop(preview: Preview) -> None:
    if preview.tunnel and preview.tunnel.poll() is None:
        bw._kill_tree(preview.tunnel)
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
