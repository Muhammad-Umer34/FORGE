"""The progress lines of each request's run, kept in memory for GET .../events (D-233, D-404).

Each line gets an id that only grows for a request, also when the lines of a new step replace the old ones, so a
reader never skips or repeats a line (it used to count by list position, which broke when old lines were dropped).
A reader waits on its own asyncio.Event, set the moment a line arrives, instead of checking every 0.1 s. The lines of
a run are dropped a while after the run ends, so the server's memory does not grow with every request.
"""
import asyncio

MAX_LINES = 200            # a long chat stream keeps only its newest lines
FORGET_AFTER_S = 300       # a reader that comes back within 5 minutes still sees how the run ended


class ProgressLog(list):
    """The lines of one step. Line k has id first_id + k."""

    def __init__(self, first_id: int = 1):
        super().__init__()
        self.first_id = first_id


progress: dict[str, list] = {}
_next_id: dict[str, int] = {}
_readers: dict[str, set[asyncio.Event]] = {}


def fresh(request_id: str) -> ProgressLog:
    """Start a new list of lines for a step (a chat turn, a build); ids go on from the last one."""
    log = progress[request_id] = ProgressLog(_next_id.get(request_id, 1))
    _notify(request_id)
    return log


def add(request_id: str, line: dict) -> None:
    log = progress.get(request_id)
    if not isinstance(log, ProgressLog):
        old = log or []
        log = fresh(request_id)
        for kept in old:
            _append(request_id, log, kept)
    _append(request_id, log, line)
    _notify(request_id)


def _append(request_id: str, log: ProgressLog, line: dict) -> None:
    log.append(line)
    _next_id[request_id] = log.first_id + len(log)
    if len(log) > MAX_LINES:
        drop = len(log) - MAX_LINES
        del log[:drop]
        log.first_id += drop


def lines_after(request_id: str, last_id: int) -> list[tuple[int, dict]]:
    log = progress.get(request_id) or []
    first = getattr(log, "first_id", 1)
    return [(first + k, line) for k, line in enumerate(log) if first + k > last_id]


def reader(request_id: str) -> asyncio.Event:
    event = asyncio.Event()
    _readers.setdefault(request_id, set()).add(event)
    return event


def leave(request_id: str, event: asyncio.Event) -> None:
    readers = _readers.get(request_id)
    if readers is not None:
        readers.discard(event)
        if not readers:
            _readers.pop(request_id, None)


def _notify(request_id: str) -> None:
    for event in list(_readers.get(request_id, ())):
        event.set()


def ended(request_id: str) -> None:
    """The run stopped: wake the readers (they then send "end") and forget the lines a while later."""
    _notify(request_id)
    log = progress.get(request_id)
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    loop.call_later(FORGET_AFTER_S, _forget, request_id, log)


def _forget(request_id: str, log) -> None:
    from backend.services.requests import running_ids
    if progress.get(request_id) is log and request_id not in running_ids():
        progress.pop(request_id, None)          # _next_id stays: a later run of the request goes on counting
