import os
import sys
import tempfile
from pathlib import Path

# Tests never touch real data: the database and the projects go to a throwaway folder.
os.environ["BUILDER_DATA"] = tempfile.mkdtemp(prefix="builder-test-")
os.environ.setdefault("BUILDER_INVITE_CODE", "")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
