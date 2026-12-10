// The hard safety scan of model-written code (D-401, Plan A Phase 1). Read by code_scan.py, never by a model.
// Input on stdin: {"files": {path: source}, "allowed": [module, ...], "allowedPrefixes": [module prefix, ...],
//                  "embeds": [url prefix, ...], "data": {"list": [table], "send": [table], "call": [name]}}
// Output on stdout: {path: [{"rule", "line", "text"}]}, empty lists for clean files.
// It walks TypeScript's own syntax tree, so comments, strings and JSX text never cause a match, and `process["env"]`
// is caught as well as `process.env`.
import { createRequire } from "node:module"
import { readFileSync } from "node:fs"

const templateModules = process.argv[2]
const ts = createRequire(templateModules + "/")("typescript")
const input = JSON.parse(readFileSync(0, "utf-8"))
const allowed = new Set(input.allowed)
const allowedPrefixes = input.allowedPrefixes
const embeds = input.embeds
// The data client (D-403): each function may only be called, with a table or call name its plan gave the part.
const DATA_MODULE = "@/lib/site-data"
const DATA_FNS = { listRows: "list", submitRow: "send", callRecipe: "call" }
const DATA_TYPES = new Set(["Row", "Sent"])
const data = input.data || { list: [], send: [], call: [] }

// Globals a part may never name: they reach the server, the network, or run text as code.
const BANNED_GLOBALS = new Set(["process", "globalThis", "eval", "fetch", "XMLHttpRequest", "WebSocket", "EventSource",
  "require", "importScripts", "Function", "Worker", "SharedWorker"])
// Members never reached on anything: document.cookie, x.constructor, navigator.sendBeacon.
const BANNED_MEMBERS = new Set(["cookie", "constructor", "__proto__", "sendBeacon", "serviceWorker"])
const LOCATION_HOLDERS = new Set(["window", "document", "self", "top", "parent"])
// The global objects themselves may only be used as `window.name` (or `typeof window`), so they cannot be passed on,
// aliased or indexed by a computed name to reach something banned.
const WINDOWISH = new Set(["window", "document", "self", "top", "parent", "frames", "navigator"])
const BANNED_TAGS = new Set(["script", "object", "embed", "base", "meta", "link"])

function scan(path, source) {
  const kind = path.endsWith(".tsx") || path.endsWith(".jsx") ? ts.ScriptKind.TSX : ts.ScriptKind.TS
  const file = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true, kind)
  const found = []
  const add = (node, rule) => {
    const line = file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1
    found.push({ rule, line, text: node.getText(file).slice(0, 80) })
  }
  const moduleAllowed = (spec) =>
    allowed.has(spec) || allowedPrefixes.some((p) => spec.startsWith(p)) || (spec.startsWith("./") && !spec.includes(".."))

  const nameOf = (node) => {
    if (ts.isStringLiteralLike(node)) return node.text
    if (ts.isIdentifier(node) || ts.isPrivateIdentifier(node)) return node.text
    return null
  }
  // Is this identifier a use of a variable (not a property name, a key or a JSX attribute name)?
  const isReference = (id) => {
    const p = id.parent
    if (!p) return true
    if (ts.isPropertyAccessExpression(p) && p.name === id) return false
    if ((ts.isPropertyAssignment(p) || ts.isMethodDeclaration(p) || ts.isPropertyDeclaration(p) ||
         ts.isPropertySignature(p) || ts.isGetAccessor(p) || ts.isSetAccessor(p) || ts.isEnumMember(p)) && p.name === id) return false
    if (ts.isJsxAttribute(p) && p.name === id) return false
    if ((ts.isImportSpecifier(p) || ts.isExportSpecifier(p)) && p.propertyName === id) return false
    if (ts.isQualifiedName(p) && p.right === id) return false
    if (ts.isBindingElement(p) && p.propertyName === id) return false
    if (ts.isTypeReferenceNode(p) || ts.isTypeQueryNode(p) || ts.isExpressionWithTypeArguments(p)) return false
    if (ts.isLabeledStatement(p) || ts.isBreakOrContinueStatement(p)) return false
    return true
  }
  // `location` or `window.location` (any holder) as the start of an expression.
  const isLocation = (expr) => {
    while (ts.isParenthesizedExpression(expr)) expr = expr.expression
    if (ts.isIdentifier(expr)) return expr.text === "location"
    if (ts.isPropertyAccessExpression(expr) || ts.isElementAccessExpression(expr)) {
      const name = ts.isPropertyAccessExpression(expr) ? expr.name.text : nameOf(expr.argumentExpression)
      if (name === "location") {
        const holder = expr.expression
        return ts.isIdentifier(holder) && LOCATION_HOLDERS.has(holder.text)
      }
      return isLocation(expr.expression)
    }
    return false
  }
  const embedOk = (url) => embeds.some((p) => url.startsWith(p))

  const visit = (node) => {
    // imports: static, re-exports, dynamic, require
    if ((ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) && node.moduleSpecifier) {
      const spec = nameOf(node.moduleSpecifier)
      if (spec === null || !moduleAllowed(spec)) add(node, `import from '${spec}' is not allowed`)
    }
    if (ts.isImportDeclaration(node) && nameOf(node.moduleSpecifier) === DATA_MODULE && moduleAllowed(DATA_MODULE)) {
      const b = node.importClause && node.importClause.namedBindings
      if (!node.importClause || node.importClause.name || !b || !ts.isNamedImports(b)) {
        add(node, `import only named functions from ${DATA_MODULE}`)
      } else {
        for (const el of b.elements) {
          if (el.propertyName) add(el, `do not rename what ${DATA_MODULE} exports`)
          else if (!(el.name.text in DATA_FNS) && !DATA_TYPES.has(el.name.text)) add(el, `${DATA_MODULE} has no '${el.name.text}'`)
        }
      }
    }
    if (ts.isIdentifier(node) && Object.hasOwn(DATA_FNS, node.text) && isReference(node) && !ts.isImportSpecifier(node.parent)) {
      const call = node.parent
      if (!(ts.isCallExpression(call) && call.expression === node)) {
        add(node, `${node.text} may only be called directly`)
      } else {
        const kind = DATA_FNS[node.text]
        const first = call.arguments[0]
        const name = first && ts.isStringLiteral(first) ? first.text : null
        if (name === null) add(call, `${node.text} needs the table or call name as a plain string`)
        else if (!data[kind].includes(name)) add(call, `${node.text}("${name}") is not a ${kind === "call" ? "call" : "table"} this part may use`)
      }
    }
    if (ts.isImportEqualsDeclaration(node)) add(node, "import = require() is not allowed")
    if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) add(node, "dynamic import() is not allowed")
    if (ts.isImportTypeNode(node)) {
      const arg = node.argument && ts.isLiteralTypeNode(node.argument) ? nameOf(node.argument.literal) : null
      if (arg === null || !moduleAllowed(arg)) add(node, `import type from '${arg}' is not allowed`)
    }
    // banned globals by name, wherever they are used as a value
    if (ts.isIdentifier(node) && BANNED_GLOBALS.has(node.text) && isReference(node)) {
      add(node, `'${node.text}' is not allowed in a part`)
    }
    if (ts.isIdentifier(node) && WINDOWISH.has(node.text) && isReference(node)) {
      const p = node.parent
      const asHolder = ts.isPropertyAccessExpression(p) && p.expression === node
      const typeofTest = ts.isTypeOfExpression(p)
      const declared = (ts.isVariableDeclaration(p) || ts.isParameter(p) || ts.isBindingElement(p)) && p.name === node
      if (declared) add(node, `'${node.text}' may not be used as a name`)
      else if (!asHolder && !typeofTest) add(node, `'${node.text}' may only be used as ${node.text}.<name>`)
    }
    // banned members: x.cookie, x["cookie"], x.constructor, window["fetch"]
    // ...and the banned globals reached through window.x / self["x"]
    const onWindow = (holder) => ts.isIdentifier(holder) && WINDOWISH.has(holder.text)
    if (ts.isPropertyAccessExpression(node) && (BANNED_MEMBERS.has(node.name.text) ||
        (BANNED_GLOBALS.has(node.name.text) && onWindow(node.expression)))) {
      add(node, `'.${node.name.text}' is not allowed in a part`)
    }
    if (ts.isElementAccessExpression(node)) {
      const key = nameOf(node.argumentExpression)
      if (key !== null && (BANNED_MEMBERS.has(key) || ((BANNED_GLOBALS.has(key) || key === "location") && onWindow(node.expression)))) {
        add(node, `'["${key}"]' is not allowed in a part`)
      }
      if (onWindow(node.expression) && key === null) add(node, `a computed property of '${node.expression.text}' is not allowed`)
      const holder = node.expression
    }
    // navigation away by code: location = ..., location.href = ..., location.assign(...), location.replace(...)
    if (ts.isBinaryExpression(node) && node.operatorToken.kind >= ts.SyntaxKind.FirstAssignment &&
        node.operatorToken.kind <= ts.SyntaxKind.LastAssignment && isLocation(node.left)) {
      add(node, "changing the page location by code is not allowed; use a link")
    }
    if (ts.isCallExpression(node) && ts.isPropertyAccessExpression(node.expression) &&
        ["assign", "replace", "reload"].includes(node.expression.name.text) && isLocation(node.expression.expression)) {
      add(node, "changing the page location by code is not allowed; use a link")
    }
    // timers that run a string as code
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) &&
        ["setTimeout", "setInterval"].includes(node.expression.text) && node.arguments[0] &&
        (ts.isStringLiteralLike(node.arguments[0]) || ts.isTemplateExpression(node.arguments[0]))) {
      add(node, `${node.expression.text} with a string runs it as code; pass a function`)
    }
    // JSX: tags and attributes
    if (ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) {
      const tag = node.tagName.getText(file)
      if (BANNED_TAGS.has(tag)) add(node, `<${tag}> is not allowed in a part`)
      if (tag === "iframe") {
        const src = node.attributes.properties.find((a) => ts.isJsxAttribute(a) && a.name.getText(file) === "src")
        let ok = false
        if (src && src.initializer) {
          const init = src.initializer
          if (ts.isStringLiteral(init)) ok = embedOk(init.text)
          else if (ts.isJsxExpression(init) && init.expression) {
            const e = init.expression
            ok = (ts.isStringLiteralLike(e) && embedOk(e.text)) ||
                 (ts.isCallExpression(e) && ts.isIdentifier(e.expression) && e.expression.text === "safeEmbed")
          }
        }
        if (!ok) add(node, "an <iframe> may only show a YouTube, Vimeo or Google Maps embed: give src a fixed embed URL or safeEmbed(url) from @/lib/utils")
      }
      for (const a of node.attributes.properties) {
        if (!ts.isJsxAttribute(a)) continue
        const name = a.name.getText(file)
        if (name === "dangerouslySetInnerHTML") add(a, "dangerouslySetInnerHTML is not allowed in a part")
        if (name === "action" || name === "formAction") add(a, `a form ${name} sends data away; handle onSubmit instead`)
        if (/^(href|src)$/.test(name) && a.initializer) {
          const v = ts.isStringLiteral(a.initializer) ? a.initializer.text
            : (ts.isJsxExpression(a.initializer) && a.initializer.expression && ts.isStringLiteralLike(a.initializer.expression))
              ? a.initializer.expression.text : null
          if (v !== null && /^\s*(javascript|data|vbscript):/i.test(v) && !(name === "src" && /^\s*data:image\//i.test(v))) {
            add(a, `a ${name} that runs code is not allowed`)
          }
        }
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(file)
  return found
}

const out = {}
for (const [path, source] of Object.entries(input.files)) out[path] = scan(path, source)
process.stdout.write(JSON.stringify(out))
