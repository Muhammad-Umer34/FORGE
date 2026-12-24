"""
The edit engine (plan component 6): apply one SEARCH/REPLACE edit to a file, forgiving the small mismatches models
make, and say exactly why when it cannot. The ladder is the one Aider's editblock applier uses (the idea is taken
from aider/coders/editblock_coder.py, Apache-2.0; this is our own code, see NOTICE):

1. exact text;
2. the same lines with different indentation or trailing spaces (the replacement is re-indented to fit);
3. `...` lines in the search that stand for lines left out;
4. no match: a hint with the closest lines in the file (similarity 0.6 or more), so the model can repair its edit.

An edit that fits more than one place is refused: the model must add lines until it fits one place only.
"""
import difflib
from dataclasses import dataclass

CLOSE_ENOUGH = 0.6


@dataclass
class EditResult:
    ok: bool
    content: str = ""          # the new file text when ok
    how: str = ""              # exact | whitespace | elision
    problem: str = ""          # what to tell the model when not ok


def _lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").split("\n")


def _exact(content: str, search: str, replace: str) -> EditResult | None:
    count = content.count(search)
    if count == 1:
        return EditResult(True, content.replace(search, replace, 1), "exact")
    if count > 1:
        return EditResult(False, problem=f"The search text fits {count} places in the file. Add more of the "
                                         "surrounding lines so it fits one place only.")
    return None


def _indent(line: str) -> str:
    return line[:len(line) - len(line.lstrip())]


def _whitespace(content: str, search: str, replace: str) -> EditResult | None:
    """Lines equal once leading and trailing whitespace is ignored; blank lines at either end of the search are dropped."""
    file_lines, want = _lines(content), _lines(search)
    while want and not want[0].strip():
        want.pop(0)
    while want and not want[-1].strip():
        want.pop()
    if not want:
        return None
    stripped = [w.strip() for w in want]
    hits = [i for i in range(len(file_lines) - len(want) + 1)
            if [l.strip() for l in file_lines[i:i + len(want)]] == stripped]
    if len(hits) > 1:
        return EditResult(False, problem=f"The search text fits {len(hits)} places in the file. Add more of the "
                                         "surrounding lines so it fits one place only.")
    if not hits:
        return None
    start = hits[0]
    first = next(i for i, w in enumerate(want) if w.strip())
    have, said = _indent(file_lines[start + first]), _indent(want[first])
    new = _lines(replace)
    while new and not new[-1].strip() and len(new) > 1:
        new.pop()
    if have != said:                                     # move the replacement by the same indentation difference
        new = [(have + l[len(said):] if l.startswith(said) else have + l.lstrip()) if l.strip() else l for l in new]
    return EditResult(True, "\n".join(file_lines[:start] + new + file_lines[start + len(want):]), "whitespace")


def _elision(content: str, search: str, replace: str) -> EditResult | None:
    """`...` on a line of its own stands for lines left out. Search and replace must use it the same number of times;
    each piece between the dots is then replaced on its own, in order."""
    def pieces(text: str) -> list[str]:
        out, current = [], []
        for line in _lines(text):
            if line.strip() == "...":
                out.append("\n".join(current))
                current = []
            else:
                current.append(line)
        out.append("\n".join(current))
        return out

    old, new = pieces(search), pieces(replace)
    if len(old) < 2 or len(old) != len(new):
        return None
    result, position = content, 0
    for before, after in zip(old, new):
        if not before.strip():
            if after.strip():
                return None                               # nothing to anchor the new lines to
            continue
        at = result.find(before, position)
        if at < 0 or result.find(before, at + 1) >= 0 and before.count("\n") == 0:
            return None
        result = result[:at] + after + result[at + len(before):]
        position = at + len(after)
    return EditResult(True, result, "elision")


def closest_lines(content: str, search: str) -> tuple[float, int, str]:
    """(similarity, first line number, the lines) of the part of the file most like the search text."""
    file_lines, want = _lines(content), [l for l in _lines(search)]
    size = max(1, len(want))
    best = (0.0, 1, "")
    target = "\n".join(l.strip() for l in want)
    for start in range(0, max(1, len(file_lines) - size + 1)):
        chunk = file_lines[start:start + size]
        ratio = difflib.SequenceMatcher(None, "\n".join(l.strip() for l in chunk), target).ratio()
        if ratio > best[0]:
            best = (ratio, start + 1, "\n".join(chunk))
    return best


def apply_edit(content: str, search: str, replace: str) -> EditResult:
    """Replace `search` with `replace` in `content`. Never guesses: a result is either one clear match or a reason."""
    content, search, replace = (t.replace("\r\n", "\n") for t in (content, search, replace))
    if not search.strip():
        return EditResult(False, problem="The search text is empty. To make a new file or replace a whole file, use write.")
    if search == replace:
        return EditResult(False, problem="The search and replace texts are the same, so nothing would change.")
    for attempt in (_exact, _whitespace, _elision):
        result = attempt(content, search, replace)
        if result is not None:
            return result
    ratio, line, chunk = closest_lines(content, search)
    if ratio >= CLOSE_ENOUGH:
        return EditResult(False, problem=f"The search text is not in the file. The closest lines start at line {line}:\n"
                                         f"{chunk}\nCopy the search text from the file exactly and try again.")
    return EditResult(False, problem="The search text is not in the file and nothing is close to it. "
                                     "View the file again and copy the lines you want to change.")
