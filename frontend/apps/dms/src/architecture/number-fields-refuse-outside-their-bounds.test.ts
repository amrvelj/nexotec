/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { basename, dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// KAN-1714 — a figure outside a number field's bounds stays as typed and is refused at the field. Mantine's
// own NumberInput moves it to the bound as the field is left, without a word: «0.5» months became 1. So
// every number field is the kit's (`NumberInput`, `ChfInput`), which refuses by itself, and a form that
// holds one with bounds asks before it sends: `FormDialog`, `Wizard`, `SectionCard` and an `InlineEditField`
// do, any other calls the kit's `focusRefusedEntry` first.

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')
const KIT_ROOT = join(APP_ROOT, '../../../packages/ui-kit/src')

/** Where Mantine's own may be named: the kit's field built on it, and the theme that dresses it. */
const MANTINES_OWN = ['components/NumberInput.tsx', 'theme.ts']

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

const importsMantinesOwn = (source: string) =>
  [...source.matchAll(/import\s+(?:type\s+)?\{([^}]*)\}\s+from\s+['"]@mantine\/core['"]/g)].some((found) => /\bNumberInput\b/.test(found[1]))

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
  const kit = production(KIT_ROOT)

  it("every number field is the kit's: Mantine's own changes the figure without a word", () => {
    const offenders = [
      ...app.filter((path) => importsMantinesOwn(readFileSync(path, 'utf8'))).map((path) => relative(APP_ROOT, path)),
      ...kit.filter((path) => importsMantinesOwn(readFileSync(path, 'utf8'))).map((path) => relative(KIT_ROOT, path)),
    ]
    expect(offenders.sort()).toEqual(MANTINES_OWN)
  })

  const bounded = app.filter((path) => hasBounds(readFileSync(path, 'utf8'))).map((path) => relative(APP_ROOT, path))

  it('a form that holds one with bounds asks before it sends', () => {
    expect(bounded.length).toBeGreaterThan(15) // an empty walk would pass vacuously
    const silent = bounded.filter((path) => !ASKS_BEFORE_IT_SENDS.test(readFileSync(join(APP_ROOT, path), 'utf8')))
    expect(silent.filter((path) => !(path in SENT_BY))).toEqual([])
    // No entry outlives its reason.
    expect(Object.keys(SENT_BY).filter((path) => !silent.includes(path))).toEqual([])
  })

  it('the file named as the sender draws the fields and asks', () => {
    for (const [path, sender] of Object.entries(SENT_BY)) {
      const source = readFileSync(join(APP_ROOT, sender), 'utf8')
      expect(source, `${sender} draws ${path}`).toMatch(new RegExp(`<${basename(path, '.tsx')}\\b`))
      expect(source, `${sender} asks before it sends`).toMatch(ASKS_BEFORE_IT_SENDS)
    }
  })

  it('sees the fields however they are written', () => {
    expect(importsMantinesOwn("import {\n  Group,\n  NumberInput,\n} from '@mantine/core'")).toBe(true)
    expect(importsMantinesOwn("import { NumberInput } from '@nexotec/ui-kit'\nimport { NumberInputProps } from '@mantine/core'")).toBe(false)
    expect(hasBounds('const x = <NumberInput {...field()} max={3} />')).toBe(true)
    expect(hasBounds('const x = chfInlineEditor({ min: 0 })')).toBe(true)
    expect(hasBounds('const x = <><DateField min={today} /><ChfInput label="x" /></>')).toBe(false)
  })
})
