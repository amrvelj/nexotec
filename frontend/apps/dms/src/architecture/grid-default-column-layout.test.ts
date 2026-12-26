/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// KAN-361: DataGrid without a `columnLayout` renders every column and
// ignores `defaultVisible`, so a grid that passed
// `gridPrefs.columnLayout ?? undefined` showed a user with no saved layout
// every column (ADR-060: a documented subset is visible by default; ADR-092:
// DataGrid itself stays layout-agnostic). In a file that renders the Columns
// panel, the panel's `layout` and every DataGrid's `columnLayout` must each be
// an identifier that the TypeScript checker resolves to a `const` whose value
// is `… ?? defaultColumnLayout(…)`, directly or as the body of
// `useMemo(() => …)`. The compiler parses the file, so comments, scopes and
// other kinds of binding (`let`, destructuring, parameters) are seen as they
// are.
//
// KAN-1207 (UIR-04): the column choice moved from the Columns panel into the
// toolbar line's «Ansicht» (`GridToolbar`'s `columns={{ registry, layout, … }}`).
// A file that hands the toolbar a column choice is held to the same rule: its
// `layout` and every DataGrid's `columnLayout` resolve to that fallback.

const SRC_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const SKIP_DIR_NAMES = new Set(['node_modules', 'dist', 'build', '.git'])

function collectFiles(dir: string, out: string[] = []): string[] {
  for (const entry of readdirSync(dir)) {
    if (SKIP_DIR_NAMES.has(entry)) continue
    const full = join(dir, entry)
    if (statSync(full).isDirectory()) collectFiles(full, out)
    else if (/\.tsx$/.test(entry) && !/\.test\.tsx$/.test(entry)) out.push(full)
  }
  return out
}

/** A one-file program: enough for the checker to resolve local bindings. */
function checkerFor(fileName: string, text: string): { file: ts.SourceFile; checker: ts.TypeChecker } {
  const file = ts.createSourceFile(fileName, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const options: ts.CompilerOptions = { noLib: true, noResolve: true, jsx: ts.JsxEmit.Preserve }
  const host = ts.createCompilerHost(options)
  host.getSourceFile = (name) => (name === fileName ? file : undefined)
  host.fileExists = (name) => name === fileName
  host.readFile = (name) => (name === fileName ? text : undefined)
  const program = ts.createProgram({ rootNames: [fileName], options, host })
  return { file, checker: program.getTypeChecker() }
}

function unwrap(node: ts.Expression): ts.Expression {
  let current = node
  while (ts.isParenthesizedExpression(current) || ts.isAsExpression(current) || ts.isSatisfiesExpression(current)) {
    current = current.expression
  }
  return current
}

/** `x ?? defaultColumnLayout(…)`, directly or as the body of `useMemo(() => …)`. */
function isDefaultFallback(initializer: ts.Expression): boolean {
  let value = unwrap(initializer)
  if (ts.isCallExpression(value) && value.expression.getText() === 'useMemo') {
    const factory = value.arguments[0]
    if (!factory || !ts.isArrowFunction(factory) || ts.isBlock(factory.body)) return false
    value = unwrap(factory.body)
  }
  if (!ts.isBinaryExpression(value) || value.operatorToken.kind !== ts.SyntaxKind.QuestionQuestionToken) return false
  const right = unwrap(value.right)
  return ts.isCallExpression(right) && right.expression.getText() === 'defaultColumnLayout'
}

function fallsBackToDefault(expression: ts.Expression, checker: ts.TypeChecker): boolean {
  const value = unwrap(expression)
  if (!ts.isIdentifier(value)) return false
  return declaredAsFallback(checker.getSymbolAtLocation(value)?.valueDeclaration)
}

/** A `const` whose value is `… ?? defaultColumnLayout(…)`. */
function declaredAsFallback(declaration: ts.Declaration | undefined): boolean {
  if (!declaration || !ts.isVariableDeclaration(declaration) || !ts.isIdentifier(declaration.name)) return false
  const isConst = (ts.getCombinedNodeFlags(declaration) & ts.NodeFlags.Const) !== 0
  return isConst && declaration.initializer !== undefined && isDefaultFallback(declaration.initializer)
}

/** A file may render a column choice: the Columns panel, or the toolbar line handed `columns=`. The parse decides; a
 * toolbar without a column choice adds no problem. */
const COLUMN_CHOICE = /<ColumnConfigPanel\b|<GridToolbar\b[\s\S]*?\bcolumns=/

/** `cond ? undefined : x` (either order) is the grid that shows no column choice in one mode — the Stock list's
 * «Kundenansicht» — and `x` in the other: `x` is what the rule judges, `mode` the condition and which side it names.
 * Anything else is itself, with no mode. */
function besideUndefined(expression: ts.Expression): { value: ts.Expression; mode?: string } {
  const value = unwrap(expression)
  if (!ts.isConditionalExpression(value)) return { value }
  const isUndefined = (e: ts.Expression) => ts.isIdentifier(unwrap(e)) && unwrap(e).getText() === 'undefined'
  const condition = unwrap(value.condition).getText()
  if (isUndefined(value.whenTrue)) return { value: unwrap(value.whenFalse), mode: `${condition} ? none` }
  if (isUndefined(value.whenFalse)) return { value: unwrap(value.whenTrue), mode: `${condition} : none` }
  return { value }
}

/** The `layout` property of `GridToolbar`'s `columns={{ … }}` object, as an expression; `unreadable` for a `columns`
 * value the rule cannot see into (a variable, a call): it fails closed. */
function toolbarLayout(node: ts.JsxSelfClosingElement | ts.JsxOpeningElement): {
  found: boolean
  unreadable?: string
  expression?: ts.Expression
  shorthand?: ts.ShorthandPropertyAssignment
} {
  const attribute = node.attributes.properties.find((p): p is ts.JsxAttribute => ts.isJsxAttribute(p) && p.name.getText() === 'columns')
  if (!attribute) return { found: false }
  const raw = attribute.initializer && ts.isJsxExpression(attribute.initializer) ? attribute.initializer.expression : undefined
  const value = raw ? besideUndefined(raw).value : undefined
  if (!value || !ts.isObjectLiteralExpression(value)) return { found: true, unreadable: raw?.getText() ?? '' }
  for (const property of value.properties) {
    if (ts.isPropertyAssignment(property) && property.name.getText() === 'layout') return { found: true, expression: property.initializer }
    if (ts.isShorthandPropertyAssignment(property) && property.name.getText() === 'layout') return { found: true, expression: property.name, shorthand: property }
  }
  return { found: true }
}

/** The file's column choices (a Columns panel, a toolbar handed `columns`) and the rule's problems with them. */
function inspect(text: string, fileName = 'probe.tsx'): { choices: number; out: string[] } {
  if (!COLUMN_CHOICE.test(text)) return { choices: 0, out: [] }
  let choices = 0
  const { file, checker } = checkerFor(fileName, text)
  const wanted: Record<string, string> = { ColumnConfigPanel: 'layout', DataGrid: 'columnLayout' }
  const seen: Record<string, number> = { ColumnConfigPanel: 0, DataGrid: 0 }
  const out: string[] = []

  // The modes in which the file's toolbars hand no column choice (`columns={cond ? undefined : {…}}`).
  const toolbarModes = new Set<string>()
  const collect = (node: ts.Node) => {
    if ((ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) && node.tagName.getText() === 'GridToolbar') {
      const attribute = node.attributes.properties.find((p): p is ts.JsxAttribute => ts.isJsxAttribute(p) && p.name.getText() === 'columns')
      const raw = attribute?.initializer && ts.isJsxExpression(attribute.initializer) ? attribute.initializer.expression : undefined
      const mode = raw ? besideUndefined(raw).mode : undefined
      if (mode) toolbarModes.add(mode)
    }
    ts.forEachChild(node, collect)
  }
  collect(file)

  const visit = (node: ts.Node) => {
    if (ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) {
      const tag = node.tagName.getText()
      if (tag === 'GridToolbar') {
        const { found, unreadable, expression, shorthand } = toolbarLayout(node)
        if (found) choices += 1
        const line = file.getLineAndCharacterOfPosition(node.getStart()).line + 1
        if (unreadable !== undefined) out.push(`${line}: <GridToolbar> columns={${unreadable}} is not an object the rule can read`)
        // `{ layout }` names the variable through the shorthand's value symbol, not the property's.
        const resolves = shorthand
          ? declaredAsFallback(checker.getShorthandAssignmentValueSymbol(shorthand)?.valueDeclaration)
          : expression !== undefined && fallsBackToDefault(expression, checker)
        if (found && unreadable === undefined && !expression) out.push(`${line}: <GridToolbar> columns={{…}} gets no layout`)
        else if (found && expression && !resolves)
          out.push(`${line}: <GridToolbar> columns.layout={${expression.getText()}} does not resolve to a const … ?? defaultColumnLayout(…)`)
      }
      const prop = wanted[tag]
      if (prop) {
        seen[tag] += 1
        if (tag === 'ColumnConfigPanel') choices += 1
        const line = file.getLineAndCharacterOfPosition(node.getStart()).line + 1
        const attribute = node.attributes.properties.find(
          (p): p is ts.JsxAttribute => ts.isJsxAttribute(p) && p.name.getText() === prop
        )
        const expression =
          attribute?.initializer && ts.isJsxExpression(attribute.initializer) ? attribute.initializer.expression : undefined
        if (!attribute) out.push(`${line}: <${tag}> gets no ${prop}`)
        else {
          const judged = expression ? besideUndefined(expression) : undefined
          if (!judged || !fallsBackToDefault(judged.value, checker))
            out.push(`${line}: <${tag}> ${prop}={${expression?.getText() ?? ''}} does not resolve to a const … ?? defaultColumnLayout(…)`)
          // A grid that drops its layout in a mode only where the column choice is dropped in the same mode (Stock's
          // «Kundenansicht»): otherwise the choice shows the default subset while the grid renders every column (KAN-361).
          else if (judged.mode && !(tag === 'DataGrid' && toolbarModes.has(judged.mode)))
            out.push(`${line}: <${tag}> ${prop}={${expression?.getText() ?? ''}} drops the layout in a mode the column choice does not drop it in`)
        }
      }
    }
    ts.forEachChild(node, visit)
  }
  visit(file)
  // A file whose `columns=` is only a DataGrid's own prop has no column choice: not this rule's business.
  if (choices === 0) return { choices, out: [] }
  if (seen.DataGrid === 0) out.push('renders a column choice but no DataGrid')
  return { choices, out }
}

function problems(text: string, fileName = 'probe.tsx'): string[] {
  return inspect(text, fileName).out
}

describe('a grid with a Columns panel shows its default subset to a user with no saved layout (KAN-361)', () => {
  it('every file in apps/dms/src that renders a column choice gives it and DataGrid the defaultColumnLayout fallback', () => {
    const files = collectFiles(SRC_ROOT)
    const withPanel = files.filter((file) => inspect(readFileSync(file, 'utf-8'), file).choices > 0)
    // An empty walk would pass vacuously. KAN-1207 moved every list's column choice into the toolbar line's
    // «Ansicht»: the Stock list, Contacts, Sales, the vehicle register, the parts lists and the Verwaltung lists
    // among them — well over twenty files.
    expect(withPanel.length).toBeGreaterThanOrEqual(20)

    const offenders = withPanel.flatMap((file) =>
      problems(readFileSync(file, 'utf-8'), file).map((problem) => `${file.slice(SRC_ROOT.length + 1)}:${problem}`)
    )
    expect(offenders).toEqual([])
  })

  it('matches the shapes it exists to stop', () => {
    const memo = 'const columnLayout = useMemo(\n  () => gridPrefs.columnLayout ?? defaultColumnLayout(columnRegistry),\n  [x]\n)\n'
    const panel = (layout: string) => `<ColumnConfigPanel registry={r} layout={${layout}} labels={l} />`
    const grid = (layout: string) => `<DataGrid<Row>\n  rows={rows}\n  columnLayout={${layout}}\n  labels={{ a: t('x') }}\n/>`
    const component = (body: string, panelLayout: string, gridLayout: string, name = 'Grid') =>
      `export function ${name}() {\n${body}  return (<>${panel(panelLayout)}${grid(gridLayout)}</>)\n}\n`
    const good = component(memo, 'columnLayout', 'columnLayout')
    expect(problems(good)).toEqual([])
    // Spread over lines, or without useMemo, is still the fallback.
    expect(problems(component('const columnLayout =\n  gridPrefs.columnLayout\n  ?? defaultColumnLayout(r)\n', 'columnLayout', 'columnLayout'))).toEqual([])

    // The KAN-361 defect, inline or split over lines.
    expect(problems(component(memo, 'columnLayout', 'gridPrefs.columnLayout ?? undefined'))).toHaveLength(1)
    expect(problems(component(memo, 'columnLayout', 'gridPrefs.columnLayout\n    ?? undefined'))).toHaveLength(1)
    // A bare saved layout to either side.
    expect(problems(component(memo, 'gridPrefs.columnLayout', 'columnLayout'))).toHaveLength(1)
    expect(problems(component(memo, 'columnLayout', 'gridPrefs.columnLayout'))).toHaveLength(1)
    // A value declared just above a correct fallback, with or without a comment that reads like a continuation.
    const saved = 'const savedLayout = gridPrefs.columnLayout ?? undefined\n'
    expect(problems(component(`${saved}${memo}`, 'columnLayout', 'savedLayout'))).toHaveLength(1)
    expect(problems(component(`${saved.trimEnd()} // the saved layout, if any.\n${memo}`, 'columnLayout', 'savedLayout'))).toHaveLength(1)
    // A saved layout renamed, then given to the fallback and to the grid.
    const renamed = `${saved}const columnLayout = useMemo(() => savedLayout ?? defaultColumnLayout(r), [x])\n`
    expect(problems(component(renamed, 'columnLayout', 'savedLayout'))).toHaveLength(1)
    // A second component reusing the name through other kinds of binding.
    expect(problems(`${good}${component('const columnLayout = gridPrefs.columnLayout ?? undefined\n', 'columnLayout', 'columnLayout', 'Other')}`)).toHaveLength(2)
    expect(problems(`${good}${component('let columnLayout = gridPrefs.columnLayout ?? defaultColumnLayout(r)\n', 'columnLayout', 'columnLayout', 'Other')}`)).toHaveLength(2)
    expect(problems(`${good}${component('const { columnLayout } = gridPrefs\n', 'columnLayout', 'columnLayout', 'Other')}`)).toHaveLength(2)
    expect(problems(`${good}export function Other({ columnLayout }: P) {\n  return (<>${panel('columnLayout')}${grid('columnLayout')}</>)\n}\n`)).toHaveLength(2)
    // An old fallback left in a comment is not a declaration.
    expect(problems(component(`// ${memo.replace(/\n/g, ' ')}\nconst { columnLayout } = gridPrefs\n`, 'columnLayout', 'columnLayout'))).toHaveLength(2)
    // A conditional is not the fallback.
    expect(problems(component('const columnLayout = useMemo(() => (compact ? saved : saved ?? defaultColumnLayout(r)), [x])\n', 'columnLayout', 'columnLayout'))).toHaveLength(2)
    // No layout on the grid at all, or no grid.
    expect(problems(`export function G() {\n${memo}  return (<>${panel('columnLayout')}<DataGrid rows={rows} /></>)\n}\n`)).toHaveLength(1)
    expect(problems(`export function G() {\n${memo}  return ${panel('columnLayout')}\n}\n`)).toHaveLength(1)
    // KAN-1207: the toolbar line's column choice is held to the same rule.
    const toolbar = (layout: string) => `<GridToolbar views={v} columns={{ registry: r, layout: ${layout}, onLayoutChange: f }} labels={l} />`
    const withToolbar = (body: string, toolbarLayoutText: string, gridLayout: string) =>
      `export function G() {\n${body}  return (<>${toolbar(toolbarLayoutText)}${grid(gridLayout)}</>)\n}\n`
    expect(problems(withToolbar(memo, 'columnLayout', 'columnLayout'))).toEqual([])
    expect(problems(withToolbar(memo, 'gridPrefs.columnLayout', 'columnLayout'))).toHaveLength(1)
    expect(problems(withToolbar(memo, 'columnLayout', 'gridPrefs.columnLayout ?? undefined'))).toHaveLength(1)
    expect(problems(withToolbar('const columnLayout = gridPrefs.columnLayout ?? undefined\n', 'columnLayout', 'columnLayout'))).toHaveLength(2)
    // The shorthand `layout` names a const of its own.
    expect(problems(`export function G() {\nconst layout = useMemo(() => p ?? defaultColumnLayout(r), [x])\n  return (<><GridToolbar columns={{ registry: r, layout }} />${grid('layout')}</>)\n}\n`)).toEqual([])
    expect(problems(`export function G() {\n${memo}  return (<><GridToolbar columns={{ registry: r }} />${grid('columnLayout')}</>)\n}\n`)).toHaveLength(1)
    // The Stock list's «Kundenansicht»: no column choice and every column in one mode, the fallback in the other.
    const stock = `export function G() {\n${memo}  return (<><GridToolbar columns={customer ? undefined : { registry: r, layout: columnLayout }} />${grid('customer ? undefined : columnLayout')}</>)\n}\n`
    expect(problems(stock)).toEqual([])
    expect(problems(stock.replace('layout: columnLayout', 'layout: gridPrefs.columnLayout'))).toHaveLength(1)
    expect(problems(stock.replace('customer ? undefined : columnLayout', 'customer ? undefined : gridPrefs.columnLayout'))).toHaveLength(1)
    // A grid dropping its layout in a mode the toolbar does not (the KAN-361 defect in that mode), or in another mode.
    expect(problems(withToolbar(memo, 'columnLayout', 'x ? undefined : columnLayout'))).toHaveLength(1)
    expect(problems(stock.replace('customer ? undefined : columnLayout', 'other ? undefined : columnLayout'))).toHaveLength(1)
    expect(problems(stock.replace('customer ? undefined : columnLayout', 'customer ? columnLayout : undefined'))).toHaveLength(1)
    // A Columns panel never takes the conditional.
    expect(problems(component(memo, 'columnLayout', 'x ? undefined : columnLayout'))).toHaveLength(1)
    // A `columns` the rule cannot see into fails closed.
    expect(problems(`export function G() {\n${memo}  return (<><GridToolbar columns={choice} />${grid('columnLayout')}</>)\n}\n`)).toHaveLength(1)
    expect(problems(`export function G() {\n${memo}  return (<><GridToolbar columns={a ? b : c} />${grid('columnLayout')}</>)\n}\n`)).toHaveLength(1)
    // A toolbar without a column choice is not this rule's business.
    expect(problems('export const G = () => <><GridToolbar views={v} /><DataGrid columnLayout={gridPrefs.columnLayout ?? undefined} /></>')).toEqual([])
    // A file without a Columns panel is not this rule's business.
    expect(problems('export const G = () => <DataGrid columnLayout={gridPrefs.columnLayout ?? undefined} />')).toEqual([])
  })
})
