/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// KAN-1652 — a number field hands over a figure, or the text of one just begun («-», «.», «0.»).
// `typeof v === 'number' ? v : ''` empties the field at that moment, so «0.5» became 5;
// `Number(v)` made «-» NaN, and `String(v)` sent it. So an `onChange` keeps the entry as it comes
// (`onChange={setPrice}`), and the form reads its figure with `shared/numberEntry.ts::figureOf`; a
// field that may stay empty takes `useOptionalNumberEntry`, a draft's figure `useDraftFigure`. An inline
// editor, whose draft is text, keeps it with `entryText` and refuses it with the same hook (KAN-1712).
//
// Nor may the field itself drop the point: with a `decimalScale` of 0, or `allowDecimal`, «0.5» is 5 before
// any `onChange` hears of it (KAN-1797). A whole-number field takes the fraction and refuses it: the hook's
// `whole`.
//
// Followed: the function in `onChange` (or `onValueChange`, whose `floatValue` is the figure already read,
// KAN-1722), a function of the same file it names, calls or is made by (`onChange={typePrice('net')}`), and
// those the value is handed on to. The fields are the kit's two, `MileageField` (it hands over the text as
// typed), and every component of the app that hands its own `onChange` on to one of them unchanged
// (`onChange={onChange}`, `onChange={props.onChange}`), found in every file (KAN-1722). A `.ts` file is read
// too: an `onChange` of an object there (a hook's field props) is followed the same way.
//
// The setter handed to a hook that keeps the entry is followed too (`useOptionalNumberEntry(rank, (v) => …)`,
// `useMileageCheck(km, (v) => …)`), and a destructured `{ floatValue }` is reported (KAN-1722).
//
// Not seen (KAN-1722): a function of another file the handler calls; a wrapper that hands `onChange` on
// inside a spread (`{...props}`), renamed (`{ onChange: h }`) or changed (`(v) => onChange(v)`); a wrapper that
// hands over a figure of its own (`DraftChfInput`'s `onFigure`, `useDraftFigure`): what reaches its caller is
// no entry any more; an `onChange` in an object of a `.tsx` file spread onto a field (`{...f}`); a shorthand
// `{ onChange }` in a `.ts` file (the function it names is asked only where a field names it); the text of
// `onValueChange`'s `values.value` read as a figure.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')

const NUMBER_FIELDS = new Set(['NumberInput', 'ChfInput'])
// A field of the app that hands over its entry as typed, though no number field forwards it (KAN-1722).
const ENTRY_FIELDS = new Set(['MileageField'])
const HANDLERS = new Set(['onChange', 'onValueChange'])
// A hook that keeps the entry, and the argument its setter stands at: the setter is handed the entry (KAN-1722).
const ENTRY_HOOKS = new Map([['useOptionalNumberEntry', 1], ['useMileageCheck', 1]])
const READS_THE_FIGURE = new Set(['Number', 'String', 'parseFloat', 'parseInt', 'figureOf', 'asFigure', 'Number.parseFloat', 'Number.parseInt'])

// Keyed by file; the list may only shrink.
const KNOWN: Record<string, string> = {}
// The rule's own helpers, which keep the entry and read the figure beside it on purpose; the hook scan
// (KAN-1722) reaches into them. Keyed by file: the one form each may hold (its code as reported), with why.
// Any other form in the file is reported; a form no longer found fails below. The list may only shrink.
const ENTRY_HELPERS: Record<string, { form: string; why: string }> = {
  'shared/useDraftFigure.ts': {
    form: 'figureOf(next)',
    why: 'keeps the entry (`setEntry(next)`) and hands its caller the figure, a beginning held back',
  },
}
const allowedInHelper = (file: string, found: string) => found.endsWith(`: ${ENTRY_HELPERS[file]?.form}`)

function productionSources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : productionSources(path)
    return /\.tsx?$/.test(name) && !name.includes('.test.') && !name.endsWith('.d.ts') ? [path] : []
  })
}

const parse = (source: string, kind: ts.ScriptKind) => ts.createSourceFile(kind === ts.ScriptKind.TS ? 'x.ts' : 'x.tsx', source, ts.ScriptTarget.Latest, true, kind)

const isElement = (node: ts.Node): node is ts.JsxSelfClosingElement | ts.JsxOpeningElement =>
  ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)

/** The components of `source` that hand their own `onChange` on, unchanged, to a field of `fields`
 * (`<NumberInput onChange={onChange} />`, `onChange={props.onChange}`): fields themselves (KAN-1722). */
function forwardingFields(source: string, fields: ReadonlySet<string>): string[] {
  const found: string[] = []
  const visit = (node: ts.Node, component: string | null) => {
    let inside = component
    if (ts.isFunctionDeclaration(node) && node.name && /^[A-Z]/.test(node.name.text)) inside = node.name.text
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && /^[A-Z]/.test(node.name.text) && node.initializer) inside = node.name.text
    if (inside && isElement(node) && fields.has(node.tagName.getText()))
      for (const attribute of node.attributes.properties)
        if (
          ts.isJsxAttribute(attribute) &&
          attribute.name.getText() === 'onChange' &&
          attribute.initializer &&
          ts.isJsxExpression(attribute.initializer) &&
          attribute.initializer.expression &&
          ['onChange', 'props.onChange'].includes(attribute.initializer.expression.getText())
        )
          found.push(inside)
    ts.forEachChild(node, (child) => visit(child, inside))
  }
  visit(parse(source, ts.ScriptKind.TSX), null)
  return found
}

/** Every field that hands over an entry: the kit's, the entry fields, and the app's forwarding wrappers,
 * a wrapper of a wrapper included. */
function entryFields(sources: readonly string[]): Set<string> {
  const fields = new Set([...NUMBER_FIELDS, ...ENTRY_FIELDS])
  for (let size = 0; size !== fields.size; ) {
    size = fields.size
    for (const source of sources) for (const name of forwardingFields(source, fields)) fields.add(name)
  }
  return fields
}

type Fn = ts.ArrowFunction | ts.FunctionExpression | ts.FunctionDeclaration
const isFn = (node: ts.Node): node is Fn => ts.isArrowFunction(node) || ts.isFunctionExpression(node) || ts.isFunctionDeclaration(node)

/** The wrong forms in the `onChange` of every number field of `source`: line and code. */
function wrongForms(source: string, fields: ReadonlySet<string> = NUMBER_FIELDS, kind: ts.ScriptKind = ts.ScriptKind.TSX): string[] {
  const file = parse(source, kind)
  const named = new Map<string, Fn>()
  const handlers: ts.Expression[] = []
  const methods: ts.MethodDeclaration[] = []
  const collect = (node: ts.Node) => {
    if (ts.isFunctionDeclaration(node) && node.name) named.set(node.name.text, node)
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer && isFn(node.initializer))
      named.set(node.name.text, node.initializer)
    // KAN-1722: the setter handed to a hook that keeps the entry.
    if (ts.isCallExpression(node) && ENTRY_HOOKS.has(node.expression.getText())) {
      const setter = node.arguments[ENTRY_HOOKS.get(node.expression.getText())!]
      if (setter) handlers.push(setter)
    }
    // KAN-1722: in a `.ts` file, an object's `onChange` (a hook's field props).
    if (kind === ts.ScriptKind.TS && ts.isPropertyAssignment(node) && node.name.getText() === 'onChange') handlers.push(node.initializer)
    if (kind === ts.ScriptKind.TS && ts.isMethodDeclaration(node) && node.name.getText() === 'onChange' && ts.isObjectLiteralExpression(node.parent))
      methods.push(node)
    if (isElement(node) && fields.has(node.tagName.getText()))
      for (const attribute of node.attributes.properties)
        if (
          ts.isJsxAttribute(attribute) &&
          HANDLERS.has(attribute.name.getText()) &&
          attribute.initializer &&
          ts.isJsxExpression(attribute.initializer) &&
          attribute.initializer.expression
        )
          handlers.push(attribute.initializer.expression)
    ts.forEachChild(node, collect)
  }
  collect(file)
  const constants = new Map<string, ts.Expression>()
  const scales: ts.Expression[] = []
  const dropsThePoint: ts.Node[] = []
  const collectScales = (node: ts.Node) => {
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer) constants.set(node.name.text, node.initializer)
    if ((ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) && NUMBER_FIELDS.has(node.tagName.getText()))
      for (const attribute of node.attributes.properties) {
        if (!ts.isJsxAttribute(attribute)) continue
        if (attribute.name.getText() === 'allowDecimal') dropsThePoint.push(attribute)
        if (attribute.name.getText() !== 'decimalScale' || !attribute.initializer || !ts.isJsxExpression(attribute.initializer)) continue
        if (attribute.initializer.expression) scales.push(attribute.initializer.expression)
      }
    ts.forEachChild(node, collectScales)
  }
  collectScales(file)
  /** Whether the scale can be a written 0: in a branch, after `??`, or in a constant of this file. */
  const canBeZero = (node: ts.Expression, seen: ReadonlySet<string> = new Set()): boolean => {
    if (ts.isNumericLiteral(node)) return Number(node.text) === 0
    if (ts.isParenthesizedExpression(node)) return canBeZero(node.expression, seen)
    if (ts.isConditionalExpression(node)) return canBeZero(node.whenTrue, seen) || canBeZero(node.whenFalse, seen)
    if (ts.isBinaryExpression(node) && [ts.SyntaxKind.QuestionQuestionToken, ts.SyntaxKind.BarBarToken, ts.SyntaxKind.AmpersandAmpersandToken].includes(node.operatorToken.kind))
      return canBeZero(node.left, seen) || canBeZero(node.right, seen)
    const constant = ts.isIdentifier(node) && !seen.has(node.text) ? constants.get(node.text) : undefined
    return constant !== undefined && canBeZero(constant, new Set([...seen, (node as ts.Identifier).text]))
  }

  const found = new Set<string>()
  const report = (node: ts.Node) =>
    found.add(`${file.getLineAndCharacterOfPosition(node.getStart()).line + 1}: ${node.getText().replace(/\s+/g, ' ')}`)
  dropsThePoint.forEach(report)
  scales.filter((scale) => canBeZero(scale)).forEach(report)
  const seen = new Set<string>()

  const inspect = (fn: Fn | ts.MethodDeclaration, index: number) => {
    const key = `${fn.pos}:${index}`
    const parameter = fn.parameters[index]
    // `({ floatValue }) => …`: the figure, read while it is typed (KAN-1722).
    if (parameter && ts.isObjectBindingPattern(parameter.name))
      for (const element of parameter.name.elements)
        if ((element.propertyName ?? element.name).getText() === 'floatValue') report(element)
    if (seen.has(key) || !parameter || !ts.isIdentifier(parameter.name) || !fn.body) return
    seen.add(key)
    const value = parameter.name.text
    const isValue = (node: ts.Node) => ts.isIdentifier(node) && node.text === value
    const walk = (node: ts.Node) => {
      if (ts.isConditionalExpression(node) && ts.isBinaryExpression(node.condition)) {
        const sides = [node.condition.left, node.condition.right]
        if (sides.some((side) => ts.isTypeOfExpression(side) && isValue(side.expression))) report(node)
      }
      if (ts.isPrefixUnaryExpression(node) && node.operator === ts.SyntaxKind.PlusToken && isValue(node.operand)) report(node)
      // `onValueChange={(values) => set(values.floatValue)}`: the figure, read while it is typed (KAN-1722).
      if (ts.isPropertyAccessExpression(node) && isValue(node.expression) && node.name.text === 'floatValue') report(node)
      if (ts.isCallExpression(node)) {
        const at = node.arguments.findIndex(isValue)
        const callee = node.expression.getText()
        if (at >= 0 && READS_THE_FIGURE.has(callee)) report(node)
        else if (at >= 0 && named.has(callee)) inspect(named.get(callee)!, at)
      }
      ts.forEachChild(node, walk)
    }
    walk(fn.body)
  }

  for (const method of methods) inspect(method, 0)
  for (const handler of handlers) {
    if (isFn(handler)) inspect(handler, 0)
    else if (ts.isIdentifier(handler) && named.has(handler.text)) inspect(named.get(handler.text)!, 0)
    else if (ts.isCallExpression(handler) && named.has(handler.expression.getText())) {
      // `typePrice('net')`: the handler is the function it returns.
      const inner = (node: ts.Node) => {
        if (isFn(node)) inspect(node, 0)
        else ts.forEachChild(node, inner)
      }
      const maker = named.get(handler.expression.getText())!
      if (maker.body) inner(maker.body)
    }
  }
  return [...found]
}

describe('a number field keeps what is typed (KAN-1652)', () => {
  const files = productionSources(APP_ROOT).map((path) => ({ path, text: readFileSync(path, 'utf8') }))
  const fields = entryFields(files.filter(({ path }) => path.endsWith('.tsx')).map(({ text }) => text))
  const found = files.map(
    ({ path, text }) => [relative(APP_ROOT, path), wrongForms(text, fields, path.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS)] as const,
  )
  const offences = found
    .map(([file, forms]) => [file, forms.filter((form) => !allowedInHelper(file, form))] as const)
    .filter(([, forms]) => forms.length > 0)

  it('each helper still holds the one form it is listed for (KAN-1722)', () => {
    // Exactly once: a second place with the same code would pass the filter unseen.
    const times = Object.keys(ENTRY_HELPERS).map(
      (file) => found.filter(([f]) => f === file).flatMap(([, forms]) => forms).filter((form) => allowedInHelper(file, form)).length,
    )
    expect(times).toEqual(Object.keys(ENTRY_HELPERS).map(() => 1))
  })

  it('reads the .ts files and knows the wrappers (KAN-1722)', () => {
    expect(files.filter(({ path }) => path.endsWith('.ts')).length).toBeGreaterThan(100)
    expect([...fields]).toEqual(expect.arrayContaining(['NumberInput', 'ChfInput', 'MileageField']))
  })

  it('no `onChange` reads the figure at once, and no field drops the point: it is lost while it is typed', () => {
    expect(offences.filter(([file]) => !(file in KNOWN)).map(([file, found]) => `${file}: ${found.join(' | ')}`)).toEqual([])
  })

  it('every known exception still stands', () => {
    const standing = new Set(offences.map(([file]) => file))
    expect(Object.keys(KNOWN).filter((file) => !standing.has(file))).toEqual([])
  })

  it('sees the wrong forms, however they are written', () => {
    const field = (onChange: string, before = '') => wrongForms(`${before}\nexport const X = () => <ChfInput label="x" onChange={${onChange}} />`)
    expect(field("(v) => setPrice(typeof v === 'number' ? v : '')")).toHaveLength(1)
    expect(field("(v) => setPrice(v === '' ? '' : Number(v))")).toHaveLength(1)
    expect(field('(v) => setPrice(String(v))')).toHaveLength(1)
    expect(field('(v) => setPrice(figureOf(v))')).toHaveLength(1)
    expect(field('(v) => setPrice(+v)')).toHaveLength(1)
    expect(field("typePrice('net')", "const typePrice = (entered) => (v) => { setTyped({ amount: typeof v === 'number' ? v : '', entered }) }")).toHaveLength(1)
    expect(field('take', 'function take(v) { setPrice(Number(v)) }')).toHaveLength(1)
    expect(field('(v) => setPrice(asAmount(v))', "function asAmount(value) { return typeof value === 'number' ? value : '' }")).toHaveLength(1)
    // The field drops the point itself.
    const scaled = (attributes: string, before = '') => wrongForms(`${before}\nexport const X = () => <NumberInput label="x" onChange={setCount} ${attributes} />`)
    expect(scaled('decimalScale={0}')).toHaveLength(1)
    expect(scaled('decimalScale={unit?.takesDecimals ? 3 : 0}')).toHaveLength(1)
    expect(scaled('decimalScale={scale}', 'const scale = takesDecimals ? 3 : 0')).toHaveLength(1)
    expect(scaled('decimalScale={unit?.decimals ?? 0}')).toHaveLength(1)
    expect(scaled('allowDecimal={decimals > 0}')).toHaveLength(1)
    expect(scaled('decimalScale={declaration.decimals > 0 ? declaration.decimals : undefined}')).toEqual([])
    expect(scaled('decimalScale={3}')).toEqual([])
    // The entry as it comes; another value beside it may be read as it likes.
    expect(field('setPrice')).toEqual([])
    expect(field('(v) => { setPrice(v); setCount(Number(count)) }')).toEqual([])
    expect(field("typePrice('net')", 'const typePrice = (entered) => (amount) => setTyped({ amount, entered })')).toEqual([])
  })

  it('sees a wrapper, a .ts file and onValueChange (KAN-1722)', () => {
    // A wrapper of the app that hands its `onChange` on to a number field, and its caller's wrong form.
    const wrapper = 'export function AmountField({ onChange, ...props }) { return <ChfInput {...props} onChange={onChange} /> }'
    const wrapped = 'export function Deep(props) { return <AmountField label="x" onChange={props.onChange} /> }'
    const fields = entryFields([wrapper, wrapped])
    expect([...fields]).toEqual(expect.arrayContaining(['AmountField', 'Deep', 'MileageField']))
    const caller = (tag: string) => `export const X = () => <${tag} label="x" onChange={(v) => set(Number(v))} />`
    expect(wrongForms(caller('AmountField'), fields)).toHaveLength(1)
    expect(wrongForms(caller('Deep'), fields)).toHaveLength(1)
    expect(wrongForms(caller('MileageField'), fields)).toHaveLength(1)
    expect(wrongForms(caller('AmountField'))).toEqual([]) // without the wrappers it went unseen
    // A wrapper that changes what it hands on is no entry field: its own handler is asked instead.
    expect(entryFields(['export function F({ onChange }) { return <ChfInput onChange={(v) => onChange(figureOf(v))} /> }'])).not.toContain('F')
    // A .ts file: a hook's field props.
    const hook = (props: string) => wrongForms(`export function useX(set) { return { field: () => (${props}) } }`, NUMBER_FIELDS, ts.ScriptKind.TS)
    expect(hook('{ onChange: (v: number | string) => set(Number(v)) }')).toHaveLength(1)
    expect(hook('{ onChange(v) { set(String(v)) } }')).toHaveLength(1)
    expect(hook('{ onChange: (v: number | string) => set(v) }')).toEqual([])
    // onValueChange hands over the figure already read.
    expect(wrongForms('export const X = () => <NumberInput label="x" onValueChange={(values) => set(values.floatValue)} />')).toHaveLength(1)
    expect(wrongForms('export const X = () => <NumberInput label="x" onValueChange={(values) => set(values.value)} />')).toEqual([])
    expect(wrongForms('export const X = () => <NumberInput label="x" onValueChange={({ floatValue }) => set(floatValue)} />')).toHaveLength(1)
    // The setter handed to a hook that keeps the entry.
    expect(wrongForms('export function X() { const rankInput = useOptionalNumberEntry(rank, (v) => setRank(Number(v)), { whole: true }) }')).toHaveLength(1)
    expect(wrongForms('export function X() { const check = useMileageCheck(km, (v) => setKm(Number(v)), last) }')).toHaveLength(1)
    expect(wrongForms('export function X() { const rankInput = useOptionalNumberEntry(rank, setRank, { whole: true }) }')).toEqual([])
  })
})
