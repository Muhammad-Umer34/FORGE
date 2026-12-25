"""
Static publish to the team's own Cloudflare Pages account (plan: "publishing only to team accounts"). The token
stays in builder/.env on the server and is given only to the upload command, never to a site's sandbox.

    CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID    a token with the "Cloudflare Pages: Edit" permission
"""
import os
import re
import subprocess
import sys

from lib import settings

_URL = re.compile(r"https://[a-z0-9.-]+\.pages\.dev")


class PublishError(Exception):
    """Shown to the team member as it is."""


def setup_problem() -> str:
    missing = [name for name in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID") if not os.getenv(name)]
    return "" if not missing else ("Publishing is not set up yet. Add " + " and ".join(missing) +
                                   " to builder/.env and start the server again.")


def publish(project_id: str) -> str:
    """Upload the project's built site and return its public address."""
    if problem := setup_problem():
        raise PublishError(problem)
    dist = settings.PROJECTS / project_id / "dist"
    if not (dist / "index.html").is_file():
        raise PublishError("This project has no finished build to publish yet.")
    name = f"builder-{project_id}".lower()
    npx = "npx.cmd" if sys.platform == "win32" else "npx"
    env = {**os.environ, "CI": "1"}
    run = lambda *args: subprocess.run([npx, "--yes", "wrangler@4", "pages", *args], capture_output=True, text=True,
                                       encoding="utf-8", errors="replace", timeout=300, env=env)
    run("project", "create", name, "--production-branch", "main")          # fails harmlessly when it exists
    done = run("deploy", str(dist), "--project-name", name, "--branch", "main", "--commit-dirty=true")
    found = _URL.findall(done.stdout + done.stderr)
    if done.returncode or not found:
        raise PublishError("Cloudflare did not accept the upload: " + (done.stderr or done.stdout).strip()[-300:])
    return f"https://{name}.pages.dev"
