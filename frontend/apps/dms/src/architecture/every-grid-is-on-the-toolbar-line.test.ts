/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// KAN-1207 (UIR-04; ADR-377 (1), ADR-396): every list and every grid in a record's tab is on the
// kit's toolbar line — view tabs, search, «Filter», «Ansicht», refresh — drawn first on the grid's own
// card through `DataGrid`'s `toolbar`. The old controls (ActionBar, ViewsAndFilters, FilterBuilder,
// FilterChips, ColumnConfigPanel) left the kit with this ticket; this keeps a grid from coming back
// without the line. Each `<DataGrid>` in the app must pass `toolbar={…}` with a value, and its file
// must draw the line: render `<GridToolbar>` itself, or take it from a hook that does
// (`TOOLBAR_HOOKS`, each checked to render it). A grid that may draw without the line — a `toolbar`
// forwarded from its component's own props, or `undefined` in one branch of a condition — is a
// ruling first, then an entry in `WITHOUT_THE_LINE` by file and component, with that ruling: one
// today, the deal grid Stock's detail draws without the line (KAN-927).
//
// The compiler parses each file, so a comment or a string naming the line does not satisfy it.

const SRC_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const SKIP_DIR_NAMES = new Set(['node_modules', 'dist', 'build', '.git', 'test'])

/** A hook that draws the line for the grids that call it, by name → its file (relative to src). */
const TOOLBAR_HOOKS: Record<string, string> = {
  useBrowserTabGrid: 'modules/contact/components/contact-detail/useBrowserTabGrid.tsx',
}

/** Grids ruled to draw without the toolbar line in some use: `file#Component` (file relative to src) →
 * the ruling and who passes no line. */
const WITHOUT_THE_LINE: Record<string, string> = {
  'modules/contact/components/contact-detail/OffersContractsTab.tsx#DealsGrid':
    "KAN-927: Stock's detail shows a car's offers and contracts without the line or filters; Contact 360's «Offerten & Verträge» passes it (useBrowserTabGrid)",
}

function productionTsx(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    if (SKIP_DIR_NAMES.has(entry)) continue
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) productionTsx(full, out)
    else if (entry.endsWith('.tsx') && !entry.includes('.test.')) out.push(full)
  }
  return out
}

function walk(node: ts.Node, visit: (node: ts.Node) => void): void {
  visit(node)
  ts.forEachChild(node, (child) => walk(child, visit))
}

const jsxTags = (file: ts.SourceFile, name: string): (ts.JsxSelfClosingElement | ts.JsxOpeningElement)[] => {
  const found: (ts.JsxSelfClosingElement | ts.JsxOpeningElement)[] = []
  walk(file, (node) => {
    if ((ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) && node.tagName.getText() === name) found.push(node)
  })
  return found
}

const callsTo = (file: ts.SourceFile, name: string): number => {
  let count = 0
  walk(file, (node) => {
    if (ts.isCallExpression(node) && ts.isIdentifier(node.expression) && node.expression.text === name) count += 1
  })
  return count
}

/** The name of the component a node sits in: a function declaration's, or the variable an arrow or
 * function expression is bound to; with the names its parameters bind (a props object destructured). */
function enclosingComponent(node: ts.Node): { name: string; params: Set<string> } {
  for (let at: ts.Node | undefined = node.parent; at; at = at.parent) {
    if (!(ts.isFunctionDeclaration(at) || ts.isArrowFunction(at) || ts.isFunctionExpression(at))) continue
    const params = new Set<string>()
    const bind = (name: ts.BindingName) => {
      if (ts.isIdentifier(name)) params.add(name.text)
      else for (const element of name.elements) if (!ts.isOmittedExpression(element)) bind(element.name)
    }
    at.parameters.forEach((param) => bind(param.name))
    const name =
      ts.isFunctionDeclaration(at) && at.name
        ? at.name.text
        : ts.isVariableDeclaration(at.parent) && ts.isIdentifier(at.parent.name)
          ? at.parent.name.text
          : '(anonymous)'
    return { name, params }
  }
  return { name: '(module)', params: new Set() }
}

const NOTHING = new Set(['undefined', 'null', 'false'])

/** `toolbar`, `props.toolbar`, `props['toolbar']`, `props?.toolbar` where the root names one of the component's parameters. */
function forwardsAParameter(value: ts.Expression, params: Set<string>): boolean {
  let at: ts.Expression = value
  while (ts.isPropertyAccessExpression(at) || ts.isElementAccessExpression(at) || ts.isNonNullExpression(at)) at = at.expression
  return ts.isIdentifier(at) && params.has(at.text)
}

/** The problems of one file's grids, each under the `file#Component` it is in; empty for a file without
 * a `<DataGrid>`. */
function findings(fileName: string, text: string): { key: string; problem: string }[] {
  const file = ts.createSourceFile(fileName, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const grids = jsxTags(file, 'DataGrid')
  if (grids.length === 0) return []
  const out: { key: string; problem: string }[] = []
  const drawsTheLine = jsxTags(file, 'GridToolbar').length > 0 || Object.keys(TOOLBAR_HOOKS).some((hook) => callsTo(file, hook) > 0)
  if (!drawsTheLine) out.push({ key: fileName, problem: `${fileName} renders a DataGrid but draws no GridToolbar` })
  for (const grid of grids) {
    const line = file.getLineAndCharacterOfPosition(grid.getStart()).line + 1
    const component = enclosingComponent(grid)
    const key = `${fileName}#${component.name}`
    const at = `${fileName}:${line} — <DataGrid> in ${component.name}`
    const toolbar = grid.attributes.properties.find((p): p is ts.JsxAttribute => ts.isJsxAttribute(p) && p.name.getText() === 'toolbar')
    const spread = grid.attributes.properties.some((p) => ts.isJsxSpreadAttribute(p))
    let value = toolbar?.initializer && ts.isJsxExpression(toolbar.initializer) ? toolbar.initializer.expression : undefined
    while (value && ts.isParenthesizedExpression(value)) value = value.expression
    if (!toolbar) out.push({ key, problem: `${at} gets no toolbar${spread ? ' (a spread is not read)' : ''}` })
    else if (!value || NOTHING.has(value.getText())) out.push({ key, problem: `${at}: toolbar={${value?.getText() ?? ''}} draws no line` })
    else if (forwardsAParameter(value, component.params))
      out.push({ key, problem: `${at} forwards toolbar={${value.getText()}} from its props: a caller may draw it without the line` })
    else if (
      (ts.isConditionalExpression(value) && [value.whenTrue, value.whenFalse].some((e) => NOTHING.has(e.getText()))) ||
      (ts.isBinaryExpression(value) &&
        (value.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken ||
          (value.operatorToken.kind === ts.SyntaxKind.QuestionQuestionToken && NOTHING.has(value.right.getText()))))
    )
      out.push({ key, problem: `${at}: toolbar={${value.getText()}} draws no line in one branch` })
  }
  return out
}

/** The problems not ruled in `WITHOUT_THE_LINE`. */
function problems(fileName: string, text: string): string[] {
  return findings(fileName, text)
    .filter((f) => !(f.key in WITHOUT_THE_LINE))
    .map((f) => f.problem)
}

describe('every grid is on the toolbar line (KAN-1207, ADR-377 (1))', () => {
  it('every DataGrid in apps/dms/src is handed the toolbar line', () => {
    const files = productionTsx(SRC_ROOT)
    const withGrid = files.filter((file) => /<DataGrid\b/.test(readFileSync(file, 'utf8')))
    // An empty walk would pass vacuously: every list and record-tab grid is one of these.
    expect(withGrid.length).toBeGreaterThanOrEqual(25)
    const offenders = withGrid.flatMap((file) => problems(relative(SRC_ROOT, file), readFileSync(file, 'utf8')))
    expect(offenders).toEqual([])
  })

  it('each hook that draws the line for its grids renders GridToolbar', () => {
    for (const [hook, path] of Object.entries(TOOLBAR_HOOKS)) {
      const text = readFileSync(join(SRC_ROOT, path), 'utf8')
      const file = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
      expect(text, hook).toContain(`export function ${hook}`)
      expect(jsxTags(file, 'GridToolbar').length, `${hook} renders GridToolbar`).toBeGreaterThan(0)
    }
  })

  it('names no grid that is gone or now always has the line', () => {
    for (const [key, ruling] of Object.entries(WITHOUT_THE_LINE)) {
      expect(ruling.trim(), key).not.toBe('')
      const path = key.split('#')[0]
      expect(findings(path, readFileSync(join(SRC_ROOT, path), 'utf8')).map((f) => f.key), key).toContain(key)
    }
  })

  it('matches the shapes it exists to stop', () => {
    const toolbar = '<GridToolbar views={v} activeViewId={null} onSelectView={f} density={d} onDensityChange={f} onRefresh={f} labels={l} />'
    expect(problems('p.tsx', `const p = <DataGrid rows={r} toolbar={${toolbar}} />`)).toEqual([])
    expect(problems('p.tsx', `const line = ${toolbar}\nconst p = <DataGrid rows={r} toolbar={line} />`)).toEqual([])
    expect(problems('p.tsx', 'const g = useBrowserTabGrid(x)\nconst p = <DataGrid rows={r} toolbar={g.toolbar({ count: 1 })} />')).toEqual([])
    // A grid with no line at all — the list built on the old controls, or on none.
    expect(problems('p.tsx', 'const p = <><ActionBar /><DataGrid rows={r} /></>')).toEqual([
      'p.tsx renders a DataGrid but draws no GridToolbar',
      'p.tsx:1 — <DataGrid> in (module) gets no toolbar',
    ])
    // The line drawn beside the grid, not on its card.
    expect(problems('p.tsx', `const p = <>${toolbar}<DataGrid rows={r} /></>`)).toEqual(['p.tsx:1 — <DataGrid> in (module) gets no toolbar'])
    // A toolbar prop that draws nothing, or a second grid without one.
    expect(problems('p.tsx', `const line = ${toolbar}\nconst p = <DataGrid rows={r} toolbar={undefined} />`)).toEqual([
      'p.tsx:2 — <DataGrid> in (module): toolbar={undefined} draws no line',
    ])
    expect(problems('p.tsx', `const p = <><DataGrid rows={r} toolbar={${toolbar}} /><DataGrid rows={s} /></>`)).toEqual([
      'p.tsx:1 — <DataGrid> in (module) gets no toolbar',
    ])
    expect(problems('p.tsx', 'const p = <DataGrid {...props} />')).toEqual([
      'p.tsx renders a DataGrid but draws no GridToolbar',
      'p.tsx:1 — <DataGrid> in (module) gets no toolbar (a spread is not read)',
    ])
    // A toolbar forwarded from the component's own props: a caller may pass none (the deal grid's shape).
    const forwarded = `const line = ${toolbar}\nfunction Deals({ rows, toolbar }: P) {\n  return <DataGrid rows={rows} toolbar={toolbar} />\n}`
    expect(problems('p.tsx', forwarded)).toEqual([
      'p.tsx:3 — <DataGrid> in Deals forwards toolbar={toolbar} from its props: a caller may draw it without the line',
    ])
    expect(problems('p.tsx', `const line = ${toolbar}\nconst Deals = (props: P) => <DataGrid rows={r} toolbar={props.toolbar} />`)).toEqual([
      'p.tsx:2 — <DataGrid> in Deals forwards toolbar={props.toolbar} from its props: a caller may draw it without the line',
    ])
    expect(problems('p.tsx', `const line = ${toolbar}\nfunction Deals(props: P) {\n  return <DataGrid rows={r} toolbar={props?.toolbar} />\n}`)).toHaveLength(1)
    // A local of the same name is not a prop.
    expect(problems('p.tsx', `function Deals() {\n  const toolbar = ${toolbar}\n  return <DataGrid rows={r} toolbar={toolbar} />\n}`)).toEqual([])
    // The line in one branch only.
    expect(problems('p.tsx', `const p = <DataGrid rows={r} toolbar={wide ? ${toolbar} : undefined} />`)).toEqual([
      `p.tsx:1 — <DataGrid> in (module): toolbar={wide ? ${toolbar} : undefined} draws no line in one branch`,
    ])
    expect(problems('p.tsx', `const p = <DataGrid rows={r} toolbar={wide && ${toolbar}} />`)).toHaveLength(1)
    expect(problems('p.tsx', `const line = ${toolbar}\nconst p = <DataGrid rows={r} toolbar={maybe ?? undefined} />`)).toHaveLength(1)
    // A fallback to a line is a line.
    expect(problems('p.tsx', `const line = ${toolbar}\nconst p = <DataGrid rows={r} toolbar={own ?? line} />`)).toEqual([])
    // The ruled exception is named by file and component, and only that component is excused.
    const ruled = 'modules/contact/components/contact-detail/OffersContractsTab.tsx'
    expect(problems(ruled, forwarded.replace('function Deals', 'function DealsGrid'))).toEqual([])
    expect(problems(ruled, forwarded)).toHaveLength(1)
    // A comment naming the line is not the line.
    expect(problems('p.tsx', '// <GridToolbar />\nconst p = <DataGrid rows={r} toolbar={line} />')).toEqual([
      'p.tsx renders a DataGrid but draws no GridToolbar',
    ])
    // A file without a grid is not this rule's business.
    expect(problems('p.tsx', 'const p = <ActionBar />')).toEqual([])
  })
})
