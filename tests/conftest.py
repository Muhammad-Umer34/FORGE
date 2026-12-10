"""Shared test setup: the cost and abuse limits (D-189 - D-194) are counted in the test database
and would build up across tests and runs, so every test starts with very high limits. The tests in
test_limits.py lower the one they check."""
import os

import pytest

os.environ.setdefault("WARM_UP", "off")      # the backend's start-up warm-up must not call a model in tests
# D-400 turned these on by default for real use; tests never start dev servers, real builds or site schemas
# unless a test switches one on itself. The chat agent stays at its default (on).
for _flag in ("FORGE_PREVIEW", "FORGE_BUILD_GATE", "FORGE_DATABASE"):
    os.environ[_flag] = "off"

from backend.core.config import settings

_LIMITS = [
    "LIMIT_REQUESTS_PER_USER_DAY", "LIMIT_REQUESTS_PER_DAY", "LIMIT_SIGNUPS_PER_IP_HOUR", "LIMIT_SIGNUPS_PER_IP_DAY",
    "LIMIT_SIGNUPS_PER_DAY", "LIMIT_FORGOT_PER_IP_HOUR", "LIMIT_EMAILS_PER_DAY", "LIMIT_LOGIN_FAILS_PER_ACCOUNT_HOUR",
    "LIMIT_LOGIN_FAILS_PER_IP", "LIMIT_WEBSITE_READS_PER_USER_DAY", "LIMIT_IMAGE_READS_PER_USER_HOUR",
    "LIMIT_RESUMES_PER_REQUEST_HOUR",
]


@pytest.fixture(autouse=True)
def generous_limits(monkeypatch):
    for name in _LIMITS:
        monkeypatch.setattr(settings, name, 1_000_000)


@pytest.fixture(autouse=True)
def no_invite_code(monkeypatch):
    """Sign-up tests must not depend on the machine's .env invite code (D-274); test_invite.py sets its own."""
    monkeypatch.setattr(settings, "INVITE_CODE", "")


@pytest.fixture(autouse=True)
def memory_storage():
    """Pictures and files go to memory in every test, never to the real Supabase Storage (D-270)."""
    from backend.services import storage
    store = storage.MemoryStorage()
    storage.use(store)
    yield store
    storage.use(None)


def real_image(fmt: str = "PNG", size: tuple[int, int] = (40, 30), gps: bool = False) -> bytes:
    """A small decodable picture; `gps` adds a location in its EXIF data, as phone photos have."""
    import io

    from PIL import Image
    image = Image.new("RGB", size, (200, 120, 40))
    buffer = io.BytesIO()
    if gps:
        exif = Image.Exif()
        exif[0x8825] = {1: "N", 2: (31.0, 31.0, 0.0), 3: "E", 4: (74.0, 21.0, 0.0)}   # GPSInfo: Lahore
        image.save(buffer, fmt, exif=exif)
    else:
        image.save(buffer, fmt)
    return buffer.getvalue()


@pytest.fixture(autouse=True)
def _fresh_model_clients():
    """The gateway keeps one client per model (D-327); a test that changes the environment needs a client built for it."""
    from agents import gateway
    gateway._CLIENTS.clear()
    yield
    gateway._CLIENTS.clear()


@pytest.fixture(autouse=True)
def _empty_agent_cache():
    from agents import gateway
    gateway._AGENT_CACHE.clear()
    gateway._REPLY_CACHE.clear()
    yield
    gateway._AGENT_CACHE.clear()
    gateway._REPLY_CACHE.clear()
