/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative } from 'node:path'
import { fileURLToPath } from 'node:url'
import ts from 'typescript'

// KAN-1208 (UIR-05, exit criterion 3; ADR-378) — in a process, a guide of several parts that ends in
// one act, the actions sit in the kit's process bar (`StickyActionFooter`): the way out at the left,
// what is missing in words, «Weiter», the main action at the far right, the only filled button. A
// list or record page keeps its main action at the top right (ADR-061), a dialog its own footer.
//
// What this holds:
// 1. The process pages are named here, and they are exactly the files that render the kit's bar
//    (itself, or through the kit's `Wizard` with `process`):
//    a new process registers itself, and a listed page cannot drop its bar.
// 2. Each renders the bar imported from the kit, never a local copy.
// 3. Inside a process page, no `<Button>` of its own is filled: each names a `variant` that is not
//    «filled» (a Mantine Button without one is filled); the bar draws the main action itself. A
//    variant the scan cannot read is refused, so a new shape fails loudly.
// 4. Nowhere in the app is something positioned `sticky` by hand: the bar at the bottom of a
//    process is the kit's, and a second one beside it is the defect UIR-05 removed.
// Rule 3 reads only the page's own file; a part it renders (a container, a tab) is held by that
// page's render test («the only filled button», e.g. OfferWorkspace.continueReason,
// ConfiguratorOverlay.processBar).

const APP_ROOT = join(dirname(fileURLToPath(import.meta.url)), '..')

/** Every process on the bar, with what it is (exit criterion 2: one module per pull request). A page
 * that hosts one of them inline (the valuation's create page hosts the configurator) is not listed:
 * the hosted configurator's files are scanned, the hosting page's own file is not. A guide of steps
 * draws the bar through the kit's `Wizard` with `process`. */
const PROCESS_PAGES: Record<string, string> = {
  'modules/sales/pages/OfferWorkspacePage.tsx': 'building an offer, ending in «Offerte generieren» (UIR-05 PR 2)',
  'modules/vehicle/components/configurator/ConfiguratorOverlay.tsx': 'configuring a car, ending in its save (UIR-05 PR 3)',
  'modules/vehicle/components/configurator/ConfiguratorFindPhase.tsx':
    "the configurator's first step, finding the car: its way out only, no act of its own (UIR-05 PR 3)",
  'modules/stock/components/intake/StockIntakeFindPhase.tsx':
    "the stock take-in's first step, the search: its way out only, no act of its own (KAN-1263)",
  'modules/stock/components/intake/StockIntakeFactsStep.tsx':
    "the stock take-in's second step, «Angaben fürs Lager», ending in «Ins Lager aufnehmen» (KAN-1263)",
  'modules/admin/pages/OnboardingPage.tsx': 'staff onboard a Betrieb in five steps, ending in «Betrieb aufnehmen» (UIR-05 PR 5)',
  'modules/stock/components/stock-detail/CarPurchaseInPlace.tsx':
    "the car page's «Einkauf erfassen», its parts in place of the tabs, ending in «Einkauf buchen» (KAN-1265 PR 10)",
  'modules/aftersales/pages/ServiceOrderClosingPage.tsx':
    'the workshop order\'s «Abschluss»: time, quality check, ending in «Rechnungsbereit» (KAN-1266)',
}

function productionTsx(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'test' ? [] : productionTsx(path)
    return name.endsWith('.tsx') && !name.includes('.test.') ? [path] : []
  })
}

const files = productionTsx(APP_ROOT)
const sourceOf = (file: string) => ts.createSourceFile(file, readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX)

function jsxElements(source: ts.SourceFile, tag: string): (ts.JsxOpeningElement | ts.JsxSelfClosingElement)[] {
  const found: (ts.JsxOpeningElement | ts.JsxSelfClosingElement)[] = []
  const visit = (node: ts.Node) => {
    if ((ts.isJsxOpeningElement(node) || ts.isJsxSelfClosingElement(node)) && node.tagName.getText(source) === tag) found.push(node)
    ts.forEachChild(node, visit)
  }
  visit(source)
  return found
}

/** Whether the file imports the kit's bar at all, under any name (an alias would hide its tag). */
function importsTheBarAnyName(source: ts.SourceFile): boolean {
  return source.statements.some(
    (s) =>
      ts.isImportDeclaration(s) &&
      s.importClause?.namedBindings !== undefined &&
      ts.isNamedImports(s.importClause.namedBindings) &&
      s.importClause.namedBindings.elements.some((e) => (e.propertyName ?? e.name).text === 'StickyActionFooter'),
  )
}

/** A guide of steps drawing the bar: the kit's `<Wizard … process={…}>` (its dialog form has none). */
function rendersAProcessWizard(source: ts.SourceFile): boolean {
  return jsxElements(source, 'Wizard').some((w) =>
    w.attributes.properties.some((p) => ts.isJsxAttribute(p) && p.name.getText(source) === 'process'),
  )
}

/** Imports `name` from `@nexotec/ui-kit` under that name. */
function importsFromTheKit(source: ts.SourceFile, name: string): boolean {
  return source.statements.some(
    (s) =>
      ts.isImportDeclaration(s) &&
      ts.isStringLiteral(s.moduleSpecifier) &&
      s.moduleSpecifier.text === '@nexotec/ui-kit' &&
      s.importClause?.namedBindings !== undefined &&
      ts.isNamedImports(s.importClause.namedBindings) &&
      s.importClause.namedBindings.elements.some((e) => e.name.text === name && e.propertyName === undefined),
  )
}

/** Both, where they apply: a process wizard is the kit's `Wizard`, and a bar the page renders or
 * imports itself is the kit's `StickyActionFooter` — each by its own name from `@nexotec/ui-kit`. */
function importsTheKitBar(source: ts.SourceFile): boolean {
  const usesTheBar = jsxElements(source, 'StickyActionFooter').length > 0 || importsTheBarAnyName(source)
  return (
    (!rendersAProcessWizard(source) || importsFromTheKit(source, 'Wizard')) &&
    (!usesTheBar || importsFromTheKit(source, 'StickyActionFooter'))
  )
}

/** Why a `<Button>` is filled, or null when it names a variant that is not «filled». */
function filledBecause(source: ts.SourceFile, button: ts.JsxOpeningElement | ts.JsxSelfClosingElement): string | null {
  const variant = button.attributes.properties.find((p) => ts.isJsxAttribute(p) && p.name.getText(source) === 'variant') as
    | ts.JsxAttribute
    | undefined
  if (button.attributes.properties.some((p) => ts.isJsxSpreadAttribute(p))) return 'a spread the scan cannot read'
  if (!variant) return 'no variant (a Mantine Button is filled by default)'
  const init = variant.initializer
  const literal =
    init && ts.isStringLiteral(init)
      ? init.text
      : init && ts.isJsxExpression(init) && init.expression && ts.isStringLiteral(init.expression)
        ? init.expression.text
        : null
  if (literal === null) return `a variant the scan cannot read (${init?.getText(source) ?? ''})`
  return literal === 'filled' ? 'variant «filled»' : null
}

describe('process pages use the kit\'s process bar (KAN-1208, ADR-378)', () => {
  it('the process pages are exactly the files that render the bar', () => {
    const rendering = files
      .filter((f) => {
        const source = sourceOf(f)
        return jsxElements(source, 'StickyActionFooter').length > 0 || importsTheBarAnyName(source) || rendersAProcessWizard(source)
      })
      .map((f) => relative(APP_ROOT, f))
    expect(rendering.sort(), 'a page rendering the bar is a process: name it in PROCESS_PAGES; a listed page keeps its bar').toEqual(
      Object.keys(PROCESS_PAGES).sort(),
    )
  })

  it('each renders the bar from the kit', () => {
    const local = Object.keys(PROCESS_PAGES).filter((file) => !importsTheKitBar(sourceOf(join(APP_ROOT, file))))
    expect(local, 'import `StickyActionFooter` (and a process `Wizard`) from @nexotec/ui-kit, under its own name').toEqual([])
  })

  it('a process page draws no filled button of its own — the bar draws the main action', () => {
    const filled = Object.keys(PROCESS_PAGES).flatMap((file) => {
      const source = sourceOf(join(APP_ROOT, file))
      return jsxElements(source, 'Button').flatMap((button) => {
        const why = filledBecause(source, button)
        if (why === null) return []
        const { line } = source.getLineAndCharacterOfPosition(button.getStart(source))
        return [`${file}:${line + 1}: ${why}`]
      })
    })
    expect(filled, 'give the button a variant other than «filled»; the process\'s one act is the bar\'s mainAction').toEqual([])
  })

  it('nothing in the app is positioned sticky by hand — the bar at the bottom is the kit\'s', () => {
    const sticky = files.flatMap((file) =>
      readFileSync(file, 'utf8')
        .split('\n')
        .flatMap((text, i) => (/\b(?:position|pos)\s*[:=]\s*\{?\s*['"]sticky['"]/.test(text) ? [`${relative(APP_ROOT, file)}:${i + 1}`] : [])),
    )
    expect(sticky, 'a bar at the bottom of a process is the kit\'s `StickyActionFooter`').toEqual([])
  })
})
