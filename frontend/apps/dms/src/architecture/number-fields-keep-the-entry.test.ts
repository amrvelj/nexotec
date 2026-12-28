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
// Followed: the function in `onChange`, a function of the same file it names, calls or is made by
// (`onChange={typePrice('net')}`), and those the value is handed on to. Not followed: another file.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')

const NUMBER_FIELDS = new Set(['NumberInput', 'ChfInput'])
const READS_THE_FIGURE = new Set(['Number', 'String', 'parseFloat', 'parseInt', 'figureOf', 'asFigure', 'Number.parseFloat', 'Number.parseInt'])

// Keyed by file; the list may only shrink.
const KNOWN: Record<string, string> = {}

function productionTsx(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : productionTsx(path)
    return name.endsWith('.tsx') && !name.includes('.test.') ? [path] : []
  })
}

type Fn = ts.ArrowFunction | ts.FunctionExpression | ts.FunctionDeclaration
const isFn = (node: ts.Node): node is Fn => ts.isArrowFunction(node) || ts.isFunctionExpression(node) || ts.isFunctionDeclaration(node)

/** The wrong forms in the `onChange` of every number field of `source`: line and code. */
function wrongForms(source: string): string[] {
  const file = ts.createSourceFile('x.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  const named = new Map<string, Fn>()
  const handlers: ts.Expression[] = []
  const collect = (node: ts.Node) => {
    if (ts.isFunctionDeclaration(node) && node.name) named.set(node.name.text, node)
    if (ts.isVariableDeclaration(node) && ts.isIdentifier(node.name) && node.initializer && isFn(node.initializer))
      named.set(node.name.text, node.initializer)
    if ((ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) && NUMBER_FIELDS.has(node.tagName.getText()))
      for (const attribute of node.attributes.properties)
        if (
          ts.isJsxAttribute(attribute) &&
          attribute.name.getText() === 'onChange' &&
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

  const inspect = (fn: Fn, index: number) => {
    const key = `${fn.pos}:${index}`
    const parameter = fn.parameters[index]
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
  const files = productionTsx(APP_ROOT)
  const offences = files.map((path) => [relative(APP_ROOT, path), wrongForms(readFileSync(path, 'utf8'))] as const).filter(([, found]) => found.length > 0)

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
})
