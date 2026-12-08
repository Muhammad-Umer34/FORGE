"""
Group 3 of the hard-coded fixes plan (D-305): a rule moved into a model prompt or schema, with the old code check kept
as a fallback. Every time the old check is what decided, one log line says so, under the logger "forge.fallback":

    fallback decided [<item>]: <detail>

and every time the model's answer and the old check disagree:

    model and old check differ [<item>]: <detail>

After paid runs, grep the server log for "[<item>]" (plans/group-3-paid-runs.md): an item whose fallback never decided
and whose differences all favour the model can have its old check deleted. Logging only: nothing is blocked here.
Warning level on purpose: the server sets no log level, so Python shows warnings and drops info lines.
"""
import logging

logger = logging.getLogger("forge.fallback")
_MAX = 80                                   # owner words are cut short: the log needs the case, not the request


def _short(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= _MAX else text[:_MAX] + "..."


def fallback_decided(item: str, detail: str) -> None:
    logger.warning("fallback decided [%s]: %s", item, _short(detail))


def differs(item: str, detail: str) -> None:
    logger.warning("model and old check differ [%s]: %s", item, _short(detail))


def model_decided(item: str, detail: str) -> None:
    """D-310: what the model itself judged (no fallback), so a paid run's log shows every judgement, not only the
    ones a fallback replaced."""
    logger.warning("model decided [%s]: %s", item, _short(detail))


tool_logger = logging.getLogger("forge.tool")


def tool_logged(name: str, accepted: bool, args: str, result: str) -> None:
    """D-313: one line per tool call of the chat agent, so a paid run can be read like the [wish_fit] lines."""
    tool_logger.warning("tool %s [%s]: %s -> %s", name, "saved" if accepted else "refused", _short(args), _short(result))
