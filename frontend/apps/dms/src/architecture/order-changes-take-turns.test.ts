/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// KAN-1689 — a page of a workshop order has one version, and its changes take turns
// (`modules/aftersales/orderTurns.ts`). A control that sends the order's version beside them has the user's own
// next press refused as «in der Zwischenzeit geändert». So each file of the module that sends `If-Match` sends it
// in a turn (`takeTurn`, or `write` of the order's billing), or says here why it needs none.
//
// Each request is asked on its own (KAN-1722): an `'If-Match'` header stands inside the change handed to
// `takeTurn` or `write`, or inside a function of the same file that such a change names or calls (`send`,
// `choose`), however deep. A second request added beside the turn is reported, also in a file that has one.
// A function a turn names counts as in the turn only while every use of it is in a turn too: one also
// called directly is a request beside the turn (KAN-1722).
// Not seen: a request whose header is built in another file, and a function of another file a turn calls
// (its own file is asked about its own headers); a header written as a computed key (`['If-Match']`) or only
// in double quotes (the file is not read); a name shadowed inside a turn counts the outer function as
// reached. Reported though in a turn: a headers object built outside the turn and used inside it.

const MODULE = join(dirname(fileURLToPath(import.meta.url)), '..', 'modules', 'aftersales')

const OUTSIDE_THE_TURNS: Record<string, string> = {
  'components/ServiceOrderCreateDialog.tsx': 'the order was only just created: no page of it is open',
  'components/order-detail/PositionsTab.tsx': 'hands its requests to the two dialogs of OrderDialogs.tsx, which take the turn',
  'pages/ServiceOrderDetailPage.tsx': 'hands its one request to JobNameDialog, which takes the turn',
  'pages/WorkshopJobPage.tsx': "the technician's phone is a page of its own and holds its own buttons (KAN-1690)",
}

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : sources(path)
    return /\.tsx?$/.test(name) && !name.includes('.test.') ? [path] : []
  })
}

const TURNS = new Set(['takeTurn', 'write'])

type Fn = ts.ArrowFunction | ts.FunctionExpression | ts.FunctionDeclaration
const isFn = (node: ts.Node): node is Fn => ts.isArrowFunction(node) || ts.isFunctionExpression(node) || ts.isFunctionDeclaration(node)

/** The name a call is made by: `takeTurn` for `turns.takeTurn(…)` and `billing\n.write(…)`. */
const calledName = (call: ts.CallExpression): string =>
  ts.isPropertyAccessExpression(call.expression) ? call.expression.name.text : call.expression.getText()

/** The function a declaration names: `const send = async () => …`, `function choose(…)`. */
function nameOf(fn: Fn): string | null {
  if (ts.isFunctionDeclaration(fn)) return fn.name?.text ?? null
  const parent = fn.parent
  return ts.isVariableDeclaration(parent) && ts.isIdentifier(parent.name) ? parent.name.text : null
}

/** Line and code of every `'If-Match'` header of `source` that no turn sends (KAN-1722). */
function headersOutsideTheTurns(source: string): string[] {
  const file = ts.createSourceFile('x.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const headers: ts.Node[] = []
  const turns: ts.Node[] = []
  const named = new Map<string, Fn>()
  const collect = (node: ts.Node) => {
    if (ts.isPropertyAssignment(node) && ts.isStringLiteral(node.name) && node.name.text === 'If-Match') headers.push(node)
    if (ts.isCallExpression(node) && TURNS.has(calledName(node))) turns.push(...node.arguments)
    if (isFn(node)) {
      const name = nameOf(node)
      if (name) named.set(name, node)
    }
    ts.forEachChild(node, collect)
  }
  collect(file)
  // Every node inside a turn, and inside each function a turn names or calls, transitively.
  const inTurn = new Set<ts.Node>()
  const reached = new Set<string>()
  const mark = (node: ts.Node) => {
    inTurn.add(node)
    if (ts.isIdentifier(node) && named.has(node.text) && !reached.has(node.text)) {
      reached.add(node.text)
      mark(named.get(node.text)!)
    }
    ts.forEachChild(node, mark)
  }
  turns.forEach(mark)
  // A function a turn reaches that is also used outside every turn sends beside the turn there: its
  // headers count as outside (KAN-1722).
  const usedBeside = new Set<Fn>()
  const uses = (node: ts.Node) => {
    if (ts.isIdentifier(node) && reached.has(node.text) && !inTurn.has(node)) {
      const fn = named.get(node.text)!
      const declares = ts.isVariableDeclaration(node.parent) ? node.parent.name === node : fn.name === node
      if (!declares && !(fn.pos <= node.pos && node.end <= fn.end)) usedBeside.add(fn)
    }
    ts.forEachChild(node, uses)
  }
  uses(file)
  // And every function of the file such a function names or calls, however deep: its headers go beside the turn too.
  const spread = (fn: Fn) => {
    const visit = (node: ts.Node) => {
      if (ts.isIdentifier(node) && named.has(node.text)) {
        const next = named.get(node.text)!
        if (!usedBeside.has(next)) {
          usedBeside.add(next)
          spread(next)
        }
      }
      ts.forEachChild(node, visit)
    }
    if (fn.body) visit(fn.body)
  }
  ;[...usedBeside].forEach(spread)
  const insideOne = (node: ts.Node) => [...usedBeside].some((fn) => fn.pos <= node.pos && node.end <= fn.end)
  return headers
    .filter((header) => !inTurn.has(header) || insideOne(header))
    .map((header) => `${file.getLineAndCharacterOfPosition(header.getStart()).line + 1}: ${header.getText()}`)
}

const sending = sources(MODULE)
  .map((path) => ({ file: relative(MODULE, path), text: readFileSync(path, 'utf8') }))
  .filter(({ text }) => text.includes("'If-Match'"))

describe('every change of a workshop order takes its turn (KAN-1689)', () => {
  it('reads files that send the version', () => {
    expect(sending.length).toBeGreaterThan(15)
  })

  it('sends the version in a turn, or is listed with its reason', () => {
    const beside = sending.filter(({ text }) => headersOutsideTheTurns(text).length > 0).map(({ file }) => file)
    expect(beside.sort()).toEqual(Object.keys(OUTSIDE_THE_TURNS).sort())
  })

  it('asks each request, not the file (KAN-1722)', () => {
    const turn = "await turns.takeTurn('a', async () => { await api.post(path, body, { 'If-Match': String(order.version) }) })"
    expect(headersOutsideTheTurns(turn)).toEqual([])
    // A second request beside the turn, in a file that has one.
    expect(headersOutsideTheTurns(`${turn}\nawait api.patch(path, body, { 'If-Match': String(order.version) })`)).toHaveLength(1)
    // Through a function of the file the turn names or calls, however deep.
    expect(headersOutsideTheTurns("const send = async () => { await api.post(p, b, { 'If-Match': v }) }\nawait turns.takeTurn('a', send)")).toEqual([])
    expect(
      headersOutsideTheTurns(
        "function put(v) { return api.put(p, b, { 'If-Match': String(v) }) }\nconst choose = (v) => put(v)\nvoid billing\n  .write('times', (version) => choose(version))",
      ),
    ).toEqual([])
    // A function a turn names, also called beside it.
    expect(
      headersOutsideTheTurns("const send = async () => { await api.post(p, b, { 'If-Match': v }) }\nawait turns.takeTurn('a', send)\nconst again = () => send()"),
    ).toHaveLength(1)
    // …also when its header is one or two calls deeper.
    expect(
      headersOutsideTheTurns(
        "function put(v) { return api.put(p, b, { 'If-Match': String(v) }) }\nconst mid = (v) => put(v)\nconst choose = (v) => mid(v)\nvoid billing.write('times', (version) => choose(version))\nconst again = () => mid(1)",
      ),
    ).toHaveLength(1)
    // A function no turn reaches.
    expect(headersOutsideTheTurns("const send = async () => { await api.post(p, b, { 'If-Match': v }) }\nawait send()")).toHaveLength(1)
  })
})
