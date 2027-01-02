"""
A small map of a site's code, and the code that belongs to a question.

`read` makes the map from the files as they are now: pages, parts of big files, tables, access rules. A model reads the
map and names what it needs; `gather` returns the real code of those parts and of what they use. Nothing here asks a
model, and nothing is stored, so the map cannot be out of date.

The TypeScript files are read with tree-sitter. The SQL files are read with patterns: its SQL grammars lose access rules.
"""
import posixpath
import re
from dataclasses import dataclass, field

import tree_sitter
import tree_sitter_typescript
from tree_sitter import Node

from lib.backend.secret_scan import scrub

_TSX = tree_sitter.Language(tree_sitter_typescript.language_tsx())
_TS = tree_sitter.Language(tree_sitter_typescript.language_typescript())
_CODE = (".tsx", ".ts", ".jsx", ".js")
_TEXT = (*_CODE, ".css", ".json", ".sql", ".yaml", ".yml", ".md", ".html")
_OURS = ("src/", "spec/", "supabase/")
# The same on every site, or written by a program: they say nothing about this one.
_STOCK = ("src/components/ui/", "src/vite-env.d.ts", "src/lib/utils.ts", "src/photos.json", "src/admin/", "supabase/config.toml")
_FUNCTIONS = ("arrow_function", "function_expression", "function_declaration")

BIG = 6_000                            # characters; a larger component is cut into its own functions and branches
MAX_CODE = 200_000                     # characters of code given to a model, about 50,000 tokens
DEPTH = 3                              # how far links are followed from what was picked


@dataclass
class Part:
    file: str
    name: str
    text: str
    owner: str = ""                    # the component this was cut from
    facts: str = ""


@dataclass
class SiteMap:
    text: str = ""
    files: dict[str, str] = field(default_factory=dict)                  # path -> its text
    parts: dict[str, list[Part]] = field(default_factory=dict)           # code files only
    uses: dict[str, list[str]] = field(default_factory=dict)             # file -> own files it imports
    pages: dict[str, list[str]] = field(default_factory=dict)            # file -> its page addresses
    tables: dict[str, list[str]] = field(default_factory=dict)           # table -> every SQL statement that names it


# ---------------------------------------------------------------- reading one code file
def _text(node: Node | None) -> str:
    return node.text.decode("utf-8", "replace") if node and node.text else ""


def _walk(node: Node):
    """The node and everything in it, in reading order."""
    stack = [node]
    while stack:
        node = stack.pop()
        yield node
        stack.extend(reversed(node.children))


def _facts(*nodes: Node) -> str:
    """What a piece of code does with data, sign-in, the browser's storage and links, and its headings."""
    found: dict[str, list[str]] = {"data": [], "sign-in": [], "browser storage": [], "links to": [], "headings": []}
    for n in (n for node in nodes for n in _walk(node)):
        if n.type == "call_expression":
            called, args = _text(n.child_by_field_name("function")), _text(n.child_by_field_name("arguments"))
            if m := re.search(r"""\.from\(\s*["'`](\w+)["'`]\s*\)\s*\.(select|insert|update|delete|upsert)$""", called):
                found["data"].append(f"{m[2]} {m[1]}")
            elif re.search(r"supabase\W*\.from$", called) and not re.match(r"""\(\s*["'`]\w+["'`]""", args):
                found["data"].append("unknown table")
            elif called.endswith(".rpc"):
                found["data"].append("database function " + (args.split(",")[0].strip("()\"'` ") or "unknown"))
            elif m := re.search(r"\.auth\.(\w+)$", called):
                found["sign-in"].append(m[1])
            elif m := re.search(r"(?:local|session)Storage\.(\w+)$", called):
                found["browser storage"].append(f"{m[1]} {args.split(',')[0].strip('()')[:40]}")
        elif n.type == "jsx_element" and re.fullmatch(r"h[1-3]", _text(n.children[0].child_by_field_name("name"))):
            if words := " ".join(re.sub(r"<[^<>]+>", " ", _text(n)).split()):
                found["headings"].append(words[:50])
        elif n.type == "jsx_attribute" and (m := re.match(r"""(?:to|href)=\{?["'`](/[^"'`]*)""", _text(n))):
            found["links to"].append(m[1])
    return "; ".join(f"{kind}: {', '.join(list(dict.fromkeys(items))[:9])}" for kind, items in found.items() if items)


def _named(node: Node) -> tuple[str, Node]:
    """(the name a statement gives something, the thing itself)."""
    if node.type == "export_statement":
        node = node.child_by_field_name("declaration") or node.child_by_field_name("value") or node
    if node.type in ("lexical_declaration", "variable_declaration"):
        for child in node.children:
            if child.type == "variable_declarator":
                return _text(child.child_by_field_name("name")), child.child_by_field_name("value") or child
    return _text(node.child_by_field_name("name")), node


def _body(node: Node) -> Node | None:
    """The statements of the outermost function in a piece of code."""
    for n in _walk(node):
        if n.type in _FUNCTIONS and (body := n.child_by_field_name("body")) and body.type == "statement_block":
            return body
    return None


def _branches(rel: str, owner: str, node: Node | None) -> list[Part]:
    """An if/else chain as one part per branch: some sites keep several pages in one component this way."""
    parts = []
    while node:
        condition = " ".join(_text(node.child_by_field_name("condition")).split())[1:-1][:60]
        then, other = node.child_by_field_name("consequence"), node.child_by_field_name("alternative")
        parts.append(Part(rel, f"when {condition}", _text(then), owner, _facts(then)))
        node = other.named_children[0] if other and other.named_children else None
        if node and node.type != "if_statement":
            parts.append(Part(rel, "otherwise", _text(node), owner, _facts(node)))
            node = None
    return parts


def _parts(rel: str, text: str) -> list[Part]:
    """The top-level things of a file. A big component is cut again, into its functions, branches and page."""
    language = _TS if rel.endswith(".ts") else _TSX
    parts: list[Part] = []
    for node in tree_sitter.Parser(language).parse(text.encode()).root_node.named_children:
        if node.type in ("import_statement", "comment"):
            continue
        name, thing = _named(node)
        body = _body(thing) if len(_text(node)) > BIG else None
        if not body:
            parts.append(Part(rel, name or node.type, _text(node), facts=_facts(node)))
            continue
        head, setup = node.text[: body.start_byte - node.start_byte].decode("utf-8", "replace"), []
        for inner in body.named_children:
            inner_name, value = _named(inner)
            if inner.type == "if_statement" and len(_text(inner)) > 1_500:
                parts += _branches(rel, name, inner)
            elif inner.type == "return_statement":
                parts.append(Part(rel, f"{name} page", _text(inner), name, _facts(inner)))
            elif inner_name and (value.type in _FUNCTIONS or len(_text(inner)) > 350):
                parts.append(Part(rel, inner_name, _text(inner), name, _facts(inner)))
            else:
                setup.append(inner)
        parts.append(Part(rel, f"{name} setup", "\n".join([head, *map(_text, setup)]), name, _facts(*setup)))
    return parts


# ---------------------------------------------------------------- links between files
def _imports(rel: str, text: str, files: dict[str, str]) -> dict[str, str]:
    """What a file calls something it imports -> the own file it comes from (stock components are left out)."""
    found = {}
    static = re.findall(r"""import\s+(?:type\s+)?([^;"']*?)\s*from\s*["']([^"']+)["']""", text)
    lazy = re.findall(r"""const\s+(\w+)\s*=\s*(?:React\.)?lazy\([^"'`]*import\(\s*["']([^"']+)["']""", text)
    for names, source in static + lazy:
        if source.startswith("@/"):
            path = "src/" + source[2:]
        elif source.startswith("."):
            path = posixpath.normpath(posixpath.join(posixpath.dirname(rel), source))
        else:
            continue
        target = next((p for p in (path, *(path + e for e in _CODE), *(f"{path}/index{e}" for e in _CODE)) if p in files), "")
        if target:
            found |= dict.fromkeys(re.findall(r"\w+", re.sub(r"\w+\s+as\s+", "", names)), target)
    return found


def _pages(rel: str, text: str, imported: dict[str, str]) -> dict[str, list[str]]:
    """file -> the addresses it is shown at, from the <Route> elements."""
    found: dict[str, list[str]] = {}
    if "<Route" not in text:
        return found
    for node in _walk(tree_sitter.Parser(_TSX).parse(text.encode()).root_node):
        if node.type in ("jsx_self_closing_element", "jsx_opening_element") and _text(node.child_by_field_name("name")) == "Route":
            path = re.search(r"""\spath=\{?["'`]([^"'`]+)""", _text(node))
            address = path[1] if path else "/" if re.search(r"\sindex\b", _text(node)) else ""
            for name in re.findall(r"<(\w+)", _text(node)[1:]) if address else []:
                file = imported.get(name)
                if file and address not in found.setdefault(file, []):
                    found[file].append(address)
    return found


# ---------------------------------------------------------------- the database files
_STATEMENT = re.compile(r"""(?:\$(\w*)\$.*?\$\1\$|'(?:[^']|'')*'|"[^"]*"|--[^\n]*|[^;])+;?""", re.S)
_NAME = r'(?:"?\w+"?\.)?"?(\w+)"?'


def _statements(sql: str) -> list[str]:
    """Cut at ';', but not inside a function's body, a text or a comment."""
    return [s for m in _STATEMENT.finditer(sql) if (s := m[0].strip()) and s != ";"]


def _sql_line(statement: str) -> str:
    """What one statement does, for the map: tables, access rules, functions and triggers."""
    s = " ".join(re.sub(r"--[^\n]*", " ", statement).split())
    if m := re.match(rf"create table (?:if not exists )?{_NAME}", s, re.I):
        return f"table {m[1]}"
    if m := re.match(rf'(create|alter|drop) policy (?:if exists )?("[^"]+"|\w+) on {_NAME}(.*)', s, re.I):
        if m[1].lower() != "create":
            return f"access rule {m[2]} on {m[3]} {'changed' if m[1].lower() == 'alter' else 'removed'}"
        head = re.split(r"\b(?:using|with check)\b", m[4], flags=re.I)[0]
        does = re.search(r"\bfor (\w+)", head, re.I)
        who = re.search(r"\bto ([\w, ]+)", head, re.I)
        limited = " with a condition" if len(head) < len(m[4]) and not re.fullmatch(r"\W*(using|with check)\W*true\W*", m[4][len(head):], re.I) else ""
        return f"access rule {m[2]} on {m[3]}: {does[1].lower() if does else 'all'} for {who[1].strip(' ;') if who else 'everyone'}{limited}"
    if m := re.match(rf"alter table (?:only )?{_NAME} (enable|disable) row level security", s, re.I):
        return f"access rules {'on' if m[2].lower() == 'enable' else 'OFF'} for {m[1]}"
    if m := re.match(rf"create (?:or replace )?(?:constraint )?(function|trigger|view) {_NAME}", s, re.I):
        return f"{m[1].lower()} {m[2]}"
    return ""


# ---------------------------------------------------------------- the map
def read(sandbox) -> SiteMap:
    """The map of the site as its files are now."""
    site = SiteMap()
    for rel in sandbox.list_files():
        ours = rel.startswith(_OURS) or rel == "index.html"
        # .env files hold keys; the database types repeat the migrations
        if ours and rel.endswith(_TEXT) and not rel.startswith(_STOCK) and "/.env" not in rel and not rel.endswith("database.types.ts"):
            site.files[rel] = scrub(sandbox.read_file(rel))[0]
    imports = {rel: _imports(rel, text, site.files) for rel, text in site.files.items() if rel.endswith(_CODE)}
    for rel, names in imports.items():
        site.uses[rel] = list(dict.fromkeys(names.values()))
        for file, addresses in _pages(rel, site.files[rel], names).items():
            site.pages.setdefault(file, []).extend(addresses)
    lines, statements = [], []
    for rel, text in site.files.items():
        line = f"{rel} ({len(text)})"
        line += f" page {', '.join(site.pages[rel])}" if rel in site.pages else ""
        line += f" uses {', '.join(site.uses[rel])}" if site.uses.get(rel) else ""
        lines.append(line)
        if rel.endswith(_CODE):
            site.parts[rel] = _parts(rel, text)
            lines += [f"  #{p.name} ({len(p.text)}) {p.facts}".rstrip() for p in site.parts[rel] if p.facts or len(p.text) > 600]
        elif rel.endswith(".sql"):
            found = _statements(text)
            statements += found
            lines += [f"  {line}" for line in map(_sql_line, found) if line]
    tables = [t[1] for s in statements if (t := re.fullmatch(r"table (\w+)", _sql_line(s)))]
    site.tables = {t: [s for s in statements if re.search(rf"\b{t}\b", s)] for t in dict.fromkeys(tables)}
    site.text = "\n".join(lines)
    return site


def whole(site: SiteMap) -> str:
    """All of the site's own code, for when nothing could be picked. Empty when it is too much."""
    text = "\n\n".join(f"--- {rel} ---\n{text}" for rel, text in site.files.items())
    return text if len(text) <= MAX_CODE else ""


def gather(site: SiteMap, picked: list[str]) -> str:
    """The code of the picked files and parts ("file" or "file#part"), and of what they use: functions, own files that
    are not pages themselves, and every database statement about the tables they touch. Unknown names are dropped."""
    chosen: list[Part] = []
    plain: list[str] = []
    for item in picked:
        rel, _, name = item.strip().partition("#")
        if rel in site.parts:
            parts = [p for p in site.parts[rel] if not name or name in (p.name, p.owner)]
            chosen += [p for p in parts or site.parts[rel] if p not in chosen]
        elif rel in site.files and rel not in plain:
            plain.append(rel)
    new = list(chosen)
    for _ in range(DEPTH):
        added: list[Part] = []
        for part in new:
            words = set(re.findall(r"\w+", part.text))
            near = [part.file, *(f for f in site.uses[part.file] if f not in site.pages)]
            for other in (p for f in near for p in site.parts.get(f, [])):
                same = other.file == part.file and other.owner == part.owner          # two parts of one component
                wanted = {other.name} if same else {other.name, other.owner}
                if other not in chosen and (words & wanted or (same and other.owner and other.name == f"{other.owner} setup")):
                    chosen.append(other)
                    added.append(other)
        new = added
    blocks = [f"--- {rel} ---\n{site.files[rel]}" for rel in plain]
    for rel in dict.fromkeys(p.file for p in chosen):
        blocks.append(f"--- {rel} ---\n" + "\n".join(p.text for p in site.parts[rel] if p in chosen))
    code = "\n".join(p.text for p in chosen)
    touched = [t for t in site.tables if re.search(rf"""["'`]{t}["'`]""", code)]
    # a file that was picked whole already shows its statements
    shown = "\n".join(site.files[rel] for rel in plain if rel.endswith(".sql"))
    rules = dict.fromkeys(s for t in touched for s in site.tables[t] if s not in shown)
    if rules:
        blocks.append("--- the database, for the tables used above ---\n" + "\n".join(rules))
    out: list[str] = []
    for block in blocks:
        if sum(map(len, out)) + len(block) > MAX_CODE:
            out.append(f"[left out, too long: {block.splitlines()[0]}]")
        else:
            out.append(block)
    return "\n\n".join(out)
