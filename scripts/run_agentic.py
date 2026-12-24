"""
The headless runner (plan: cli/run.ts): one prompt + one config -> one built site, with no browser open and no
server running. The evaluation and the smoke tests use it; so can anyone at a terminal.

    .venv\\Scripts\\python.exe scripts/run_agentic.py "A landing page for a bakery" --config eval/configs/full.json

The site is left in builds/agentic/<project>/ (a git repository, one commit per turn) and the run log in
builds/agentic/_runs/<run>.jsonl. Prints the result and the requests, tokens and dollars per role.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agents.agentic.config import AgenticConfig, load_config          # noqa: E402
from agents.agentic.run import run_project as run                     # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Build one site with the agentic pipeline.")
    parser.add_argument("prompt", help="the request, or @file to read it from a file")
    parser.add_argument("--config", help="a run config (JSON); default: every role on, local sandbox")
    parser.add_argument("--project", help="an existing project to change, or the name for a new one")
    args = parser.parse_args()
    prompt = Path(args.prompt[1:]).read_text(encoding="utf-8") if args.prompt.startswith("@") else args.prompt
    result = run(prompt, load_config(args.config) if args.config else AgenticConfig(), args.project)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["status"] in ("done", "answered") else 1


if __name__ == "__main__":
    sys.exit(main())
