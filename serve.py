"""Start the builder's API and preview servers from any folder: `python serve.py`."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

if __name__ == "__main__":
    from lib.__main__ import main
    main()
