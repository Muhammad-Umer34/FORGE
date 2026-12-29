"""Look at a public website the owner likes, and describe its design and features (plans/link-plan.md)."""
import re
import shutil
from pathlib import Path

from lib import settings

FIELD = "Website to follow:"           # the studio's own field arrives as this line of the message
_TLD = "xyz|ly|gl|tv|edu|gov|it|es|nl|sa|qa|lk|bd|com|net|org|pk|io|co|app|dev|shop|store|uk|ae|in|me|ai|info|biz|online|site|us|ca|au|de|fr|eu"
_LINK = re.compile(rf"""(?<![\w@./-])(?:[a-z]+://[^\s<>"')\]]+|www\.(?:[a-z0-9-]+\.)+[a-z]{{2,}}(?:/[^\s<>"')\]]*)?|(?:[a-z0-9-]+\.)+(?:{_TLD})\b(?!\.?@)(?:/[^\s<>"')\]]*)?)""", re.I)
_LINE = re.compile(rf"^{FIELD}\s*(\S+)", re.M)


def links_in(message: str) -> list[str]:
    return [m.rstrip(".,;:!?") for m in _LINK.findall(message)]


def link_field(message: str) -> str:
    """The link from the studio's own field, or ''."""
    found = _LINE.search(message)
    return found[1] if found else ""


def folder(run_id: str) -> Path:
    """The pictures of the other site. Outside the project, or they would be in the owner's zip."""
    return settings.DATA / "captures" / run_id


def forget(run_id: str) -> None:
    shutil.rmtree(folder(run_id), ignore_errors=True)


def forget_all_but(run_ids: set[str]) -> None:
    root = settings.DATA / "captures"
    for left in root.iterdir() if root.is_dir() else ():
        if left.name not in run_ids:
            shutil.rmtree(left, ignore_errors=True)


def pictures(run_id: str, name: str, most: int) -> list[bytes]:
    return [f.read_bytes() for f in sorted(folder(run_id).glob(f"{name}-*.png"))[:most]]
