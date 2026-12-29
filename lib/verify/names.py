"""Does an installed package really have the names the site's code imports from it? The answer comes from the package's own
types, so it holds for every package and version, and no list of names has to be kept here."""
import difflib
import json
import re

from lib.verify.gate import package_of

_NAMED = re.compile(r"""import\s+(?:type\s+)?(?:[\w$]+\s*,\s*)?\{([^}]*)\}\s*from\s*['"]([^'"]+)['"]""")
_READ = r"""const ts = require("typescript"), names = process.argv.slice(1), out = {};
const text = names.map((n, i) => `import * as m${i} from ${JSON.stringify(n)};`).join("\n");
const options = { moduleResolution: ts.ModuleResolutionKind.Bundler, module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ESNext, skipLibCheck: true, noLib: true, types: [] };
const host = ts.createCompilerHost(options), source = host.getSourceFile, exists = host.fileExists;
const file = process.cwd().replace(/\\/g, "/") + "/src/__names.ts";
host.getSourceFile = (path, ...rest) => path === file ? ts.createSourceFile(path, text, ts.ScriptTarget.ESNext, true) : source(path, ...rest);
host.fileExists = path => path === file || exists(path);
const program = ts.createProgram([file], options, host), checker = program.getTypeChecker();
program.getSourceFile(file).statements.forEach((s, i) => { const found = checker.getSymbolAtLocation(s.moduleSpecifier); if (found) out[names[i]] = checker.getExportsOfModule(found).map(e => e.name) });
console.log(JSON.stringify(out));"""


def imported(code: str) -> dict[str, list[str]]:
    """Package path -> the names the code takes from it by name. The site's own files are left to the type checker."""
    found: dict[str, list[str]] = {}
    for names, module in _NAMED.findall(code):
        if package_of(module):
            words = [re.sub(r"^type\s+", "", part.strip()).split(" as ")[0].strip() for part in names.split(",")]
            found.setdefault(module, []).extend(word for word in words if re.fullmatch(r"[\w$]+", word))
    return found


def unknown_names(sandbox, code: str, known: dict[str, list[str]]) -> str:
    """One plain line per imported name that does not exist, with the closest ones that do. `known` keeps what was read."""
    wanted = imported(code)
    if new := [module for module in wanted if module not in known]:
        done = sandbox.exec(["node", "-e", _READ, *new], timeout=30)
        try:
            read = json.loads(done.output.strip().splitlines()[-1]) if done.ok else {}
        except (ValueError, IndexError):
            read = {}
        if isinstance(read, dict):
            known.update({module: read[module] for module in new if read.get(module)})   # not installed yet: check says so
    lines = []
    for module, names in wanted.items():
        for name in dict.fromkeys(names):
            if module in known and name not in known[module]:
                close = difflib.get_close_matches(name, known[module], 5, 0.6)
                lines.append(f"{module} has nothing called {name}. " + (f"Closest names it does have: {', '.join(close)}. " if close else "") +
                             "Import only names that exist; when none of them fits, do without it or draw it yourself.")
    return "\n".join(lines)
