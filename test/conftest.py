import os
import sys
import tempfile
from pathlib import Path

# Tests never touch real data: the database and the projects go to a throwaway folder.
os.environ["BUILDER_DATA"] = tempfile.mkdtemp(prefix="builder-test-")
os.environ.setdefault("BUILDER_INVITE_CODE", "")
os.environ["SMTP_HOST"] = ""                      # no test may send a real email
os.environ["PIXABAY_API_KEY"] = ""                 # or search for a real photo
os.environ["SUPABASE_CLIENT_ID"] = ""             # or reach the real Supabase
os.environ["BUILDER_SPEND_PATH"] = os.path.join(os.environ["BUILDER_DATA"], "spend.db")     # or count against the real cap
os.environ["CLAUDE_API_KEY"] = "test"              # or pay for a real call
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest


@pytest.fixture(autouse=True)
def _no_real_browser(monkeypatch):
    """The Builder looks at the site in a real browser before it may finish. Tests answer for the browser."""
    from lib.agents import qa
    monkeypatch.setattr(qa, "runtime_errors", lambda base, routes, limit=5, database="": [])
