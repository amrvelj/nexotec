/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { basename, dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// KAN-1714 — a figure outside a number field's bounds stays as typed and is refused at the field. The kit's
// `NumberInput` and `ChfInput` do so by themselves, and every number field is one of them
// (`number-inputs-are-the-kits.test.ts`). A form that holds one with bounds asks before it sends:
// `FormDialog`, `Wizard`, `SectionCard` and an `InlineEditField` do, any other calls the kit's
// `focusRefusedEntry` first.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')

const NUMBER_FIELDS = new Set(['NumberInput', 'ChfInput'])
const ASKS_BEFORE_IT_SENDS = /<(FormDialog|Wizard|SectionCard|InlineEditField)\b|\bfocusRefusedEntry\(/

/** A file that holds the fields of a form another file sends: that file. */
const SENT_BY: Record<string, string> = {
  'modules/admin/components/serviceCatalogue/PackageArticleFields.tsx': 'modules/admin/components/serviceCatalogue/ServicePackageDialog.tsx',
  'modules/aftersales/components/order-detail/ArticleLineFields.tsx': 'modules/aftersales/components/order-detail/PositionDialog.tsx',
  'modules/stock/components/stock-detail/PurchaseTechnicalPart.tsx': 'modules/stock/components/stock-detail/CarPurchaseInPlace.tsx',
  'modules/vehicle/components/configurator/ColourWheelsTab.tsx': 'modules/vehicle/components/configurator/ConfiguratorOverlay.tsx',
}

function production(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' || name === 'node_modules' ? [] : production(path)
    return /\.tsx?$/.test(name) && !name.includes('.test.') ? [path] : []
  })
}

/** Whether the file draws a number field with `min` or `max`, `chfInlineEditor({ min })` included. */
function hasBounds(source: string): boolean {
  const file = ts.createSourceFile('x.tsx', source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)
  let found = false
  const isBound = (name: string | undefined) => name === 'min' || name === 'max'
  const walk = (node: ts.Node) => {
    if ((ts.isJsxSelfClosingElement(node) || ts.isJsxOpeningElement(node)) && NUMBER_FIELDS.has(node.tagName.getText()))
      found ||= node.attributes.properties.some((attribute) => ts.isJsxAttribute(attribute) && isBound(attribute.name.getText()))
    if (ts.isCallExpression(node) && node.expression.getText() === 'chfInlineEditor')
      found ||= node.arguments.some((argument) => ts.isObjectLiteralExpression(argument) && argument.properties.some((property) => isBound(property.name?.getText())))
    ts.forEachChild(node, walk)
  }
  walk(file)
  return found
}

describe('a number field refuses a figure outside its bounds (KAN-1714)', () => {
  const app = production(APP_ROOT)
  const bounded = app.filter((path) => hasBounds(readFileSync(path, 'utf8'))).map((path) => relative(APP_ROOT, path))

  it('a form that holds one with bounds asks before it sends', () => {
    expect(bounded.length).toBeGreaterThan(15) // an empty walk would pass vacuously
    const silent = bounded.filter((path) => !ASKS_BEFORE_IT_SENDS.test(readFileSync(join(APP_ROOT, path), 'utf8')))
    expect(silent.filter((path) => !(path in SENT_BY))).toEqual([])
    // No entry outlives its reason.
    expect(Object.keys(SENT_BY).filter((path) => !silent.includes(path))).toEqual([])
  })

  it('the file named as the sender takes the fields in and asks', () => {
    for (const [path, sender] of Object.entries(SENT_BY)) {
      const source = readFileSync(join(APP_ROOT, sender), 'utf8')
      expect(source, `${sender} takes in ${path}`).toMatch(new RegExp(`from '[^']*/${basename(path, '.tsx')}'`))
      expect(source, `${sender} asks before it sends`).toMatch(ASKS_BEFORE_IT_SENDS)
    }
  })

  it('sees the fields however they are written', () => {
    expect(hasBounds('const x = <NumberInput {...field()} max={3} />')).toBe(true)
    expect(hasBounds('const x = chfInlineEditor({ min: 0 })')).toBe(true)
    expect(hasBounds('const x = <><DateField min={today} /><ChfInput label="x" /></>')).toBe(false)
  })
})
