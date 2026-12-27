// The Gate's React safety scan (plan component 7). Read by gate.py, never by a model. It finds code that compiles
// but breaks or is unsafe when it runs. The list of patterns follows the idea of Cloudflare VibeSDK's
// preDeploySafetyGate.ts (MIT); the code is our own and walks TypeScript's syntax tree, so comments and strings never match.
// Usage: node safety_scan.mjs <node_modules folder>   stdin: {"files": {path: source}}   stdout: [{file, line, rule}]
import { createRequire } from "node:module"
import { readFileSync } from "node:fs"

const ts = createRequire(process.argv[2] + "/")("typescript")
const input = JSON.parse(readFileSync(0, "utf-8"))
const found = []

const isFunction = (n) => ts.isFunctionDeclaration(n) || ts.isArrowFunction(n) || ts.isFunctionExpression(n)
const isHookCall = (n) => ts.isCallExpression(n) && ts.isIdentifier(n.expression) && /^use[A-Z]/.test(n.expression.text)
const componentName = (fn) => {
  if (ts.isFunctionDeclaration(fn) && fn.name) return fn.name.text
  if (fn.parent && ts.isVariableDeclaration(fn.parent) && ts.isIdentifier(fn.parent.name)) return fn.parent.name.text
  return ""
}
const isComponent = (fn) => isFunction(fn) && /^([A-Z]|use[A-Z])/.test(componentName(fn))

function scan(path, source) {
  const kind = /\.[jt]sx$/.test(path) ? ts.ScriptKind.TSX : ts.ScriptKind.TS
  const file = ts.createSourceFile(path, source, ts.ScriptTarget.Latest, true, kind)
  const add = (node, rule) =>
    found.push({ file: path, line: file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1, rule })

  // The state setters each component declares: const [value, setValue] = useState(...)
  const settersOf = (fn) => {
    const names = new Set()
    const walk = (n) => {
      if (n !== fn && isFunction(n)) return
      if (ts.isVariableDeclaration(n) && ts.isArrayBindingPattern(n.name) && n.initializer && isHookCall(n.initializer)
          && ["useState", "useReducer"].includes(n.initializer.expression.text)) {
        const second = n.name.elements[1]
        if (second && ts.isBindingElement(second) && ts.isIdentifier(second.name)) names.add(second.name.text)
      }
      ts.forEachChild(n, walk)
    }
    if (fn.body) walk(fn.body)
    return names
  }
  const callsSetter = (node, setters) => {
    let hit = false
    const walk = (n) => {
      if (ts.isCallExpression(n) && ts.isIdentifier(n.expression) && setters.has(n.expression.text)) hit = true
      if (!hit) ts.forEachChild(n, walk)
    }
    walk(node)
    return hit
  }

  function component(fn) {
    const setters = settersOf(fn)
    // Walk the render body only: nested functions (handlers, effects) run later, not during render.
    const walk = (n, conditional) => {
      if (n !== fn && isFunction(n)) return
      if (ts.isCallExpression(n) && ts.isIdentifier(n.expression) && setters.has(n.expression.text))
        add(n, `${n.expression.text}() is called while the component renders, which re-renders forever: call it in an event handler or in useEffect`)
      if (isHookCall(n) && conditional)
        add(n, `${n.expression.text} is called inside a condition or loop: hooks must run in the same order on every render`)
      if (isHookCall(n) && ["useEffect", "useLayoutEffect"].includes(n.expression.text) && n.arguments.length === 1
          && callsSetter(n.arguments[0], setters))
        add(n, `${n.expression.text} sets state but has no dependency list, so it runs after every render and loops: add a second argument such as []`)
      const inside = conditional || ts.isIfStatement(n) || ts.isConditionalExpression(n) || ts.isForStatement(n)
        || ts.isForOfStatement(n) || ts.isForInStatement(n) || ts.isWhileStatement(n) || ts.isSwitchStatement(n)
      ts.forEachChild(n, (c) => walk(c, inside))
    }
    if (fn.body) walk(fn.body, false)
  }

  const visit = (n) => {
    if (isComponent(n)) component(n)
    if (ts.isJsxAttribute(n) && n.name.getText(file) === "dangerouslySetInnerHTML")
      add(n, "dangerouslySetInnerHTML puts raw HTML on the page: render the content as JSX instead")
    if ((ts.isJsxOpeningElement(n) || ts.isJsxSelfClosingElement(n)) && n.tagName.getText(file) === "script")
      add(n, "a <script> tag in JSX: import the code as a module instead")
    if (ts.isCallExpression(n) && ts.isIdentifier(n.expression) && n.expression.text === "eval")
      add(n, "eval() runs text as code: remove it")
    if (ts.isNewExpression(n) && ts.isIdentifier(n.expression) && n.expression.text === "Function")
      add(n, "new Function() runs text as code: remove it")
    ts.forEachChild(n, visit)
  }
  visit(file)
}

for (const [path, source] of Object.entries(input.files)) scan(path, source)
process.stdout.write(JSON.stringify(found))
