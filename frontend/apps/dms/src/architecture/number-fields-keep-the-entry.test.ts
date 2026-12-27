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
// field that may stay empty takes `useOptionalNumberEntry`, a draft's figure `useDraftFigure`.
//
// Followed: the function in `onChange`, a function of the same file it names, calls or is made by
// (`onChange={typePrice('net')}`), and those the value is handed on to. Not followed: another file.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')

const NUMBER_FIELDS = new Set(['NumberInput', 'ChfInput'])
const READS_THE_FIGURE = new Set(['Number', 'String', 'parseFloat', 'parseInt', 'figureOf', 'asFigure', 'Number.parseFloat', 'Number.parseInt'])

// Keyed by file; the list may only shrink.
const KNOWN: Record<string, string> = {
  'modules/admin/components/business/SecuritySection.tsx':
    'another change is under way in this file (KAN-910); the entry is kept, but its save reads it with `Number()`: to read it with `figureOf`',
  'modules/admin/components/publishing/ProfileSections.tsx': 'another change is under way in this file (KAN-910); its five figures are to take `useDraftFigure`',
  'modules/admin/components/settings/SettingCell.tsx':
    "an inline editor's draft is text: `String` keeps the entry as typed, «-» included, and the server judges what is saved",
}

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

  const found = new Set<string>()
  const report = (node: ts.Node) =>
    found.add(`${file.getLineAndCharacterOfPosition(node.getStart()).line + 1}: ${node.getText().replace(/\s+/g, ' ')}`)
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

  it('no `onChange` reads the figure at once: it is lost while it is typed', () => {
    expect(offences.filter(([file]) => !(file in KNOWN)).map(([file, found]) => `${file}: ${found.join(' | ')}`)).toEqual([])
  })

  it('every known exception still stands', () => {
    const security = readFileSync(join(APP_ROOT, 'modules/admin/components/business/SecuritySection.tsx'), 'utf8')
    const standing = new Set(offences.map(([file]) => file))
    // Its fields keep the entry; its save is what reads it with `Number()`.
    if (/\borNull\b[^\n]*\bNumber\(v\)/.test(security)) standing.add('modules/admin/components/business/SecuritySection.tsx')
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
    // The entry as it comes; another value beside it may be read as it likes.
    expect(field('setPrice')).toEqual([])
    expect(field('(v) => { setPrice(v); setCount(Number(count)) }')).toEqual([])
    expect(field("typePrice('net')", 'const typePrice = (entered) => (amount) => setTyped({ amount, entered })')).toEqual([])
  })
})
