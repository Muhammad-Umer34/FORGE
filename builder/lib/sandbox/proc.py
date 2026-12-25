"""Small process helpers for the sandbox: a clean environment for the site's tools, stopping a process tree, and
sharing the template's installed packages with a project."""
import os
import subprocess
import sys
from pathlib import Path

# What Node and npm need to run. Nothing else of the builder's environment (keys, settings) reaches a site's tools.
_KEPT = {"PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "HOME",
         "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMDATA", "LANG",
         "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "HOMEDRIVE", "HOMEPATH", "NODE_OPTIONS"}


def build_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k.upper() in _KEPT}


def kill_tree(proc: subprocess.Popen) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], capture_output=True)
    else:
        proc.kill()


def link(source: Path, target: Path) -> None:
    """Make `target` point at `source` (a junction on Windows, which needs no admin rights; a symlink elsewhere)."""
    if sys.platform == "win32":
        done = subprocess.run(["cmd", "/c", "mklink", "/J", str(target), str(source)], capture_output=True, text=True)
        if done.returncode:
            raise OSError(f"could not link {target}: {done.stdout or done.stderr}")
    else:
        target.symlink_to(source, target_is_directory=True)
