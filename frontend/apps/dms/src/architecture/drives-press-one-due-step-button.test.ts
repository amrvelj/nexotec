/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import type { DueStep } from '../modules/aftersales/serviceOrderDueStep'

// KAN-1272, KAN-1277 (drives red after KAN-1173): the workshop order header's filled button is the
// step that is due, and a tab keeps its own button of the same name — «Qualitätskontrolle» on
// «Arbeit & Zeit», «Rechnungsbereit» on «Verrechnung», «Gruppe hinzufügen» on «Positionen»,
// «Fahrzeug ist da» on «Annahme». A drive that looks for such a name in the whole page finds two
// buttons once the tab is open, and Playwright's strict mode stops it. KAN-1272 fixed one name and
// the drives stopped at the next one, so this guard covers every name the header's due step can
// carry, not one name.
//
// A drive presses one on purpose: the header's (`e2e-drives/support/orderHeader.ts`, the filled
// button with its text asserted, or a header button by name), the tab's by its test id, or a
// dialog's (a dialog's buttons are scoped to the dialog). Refused: `main.`, `page.` or
// `page.getByRole('main').` followed by `getByRole('button', { name })` where that name would match
// a due step's label — any quoting, with or without `exact`, or a pattern. A count of none
// (`toHaveCount(0)`) asserts absence in the whole page and stays allowed.

const HERE = dirname(fileURLToPath(import.meta.url))
const DRIVES = join(HERE, '..', '..', 'e2e-drives', 'drives')
const PAGE = join(HERE, '..', 'modules', 'aftersales', 'pages', 'ServiceOrderDetailPage.tsx')
const LOCALES = join(HERE, '..', 'i18n', 'locales', 'de')

/** The label each due step's header button carries (ServiceOrderDetailPage's `actions`). A new
 *  step fails to compile here until its label is named. */
const DUE_STEP_LABEL_KEYS: Record<DueStep, string> = {
  addJob: 'serviceOrder.actions.addJob',
  answer: 'serviceOrder.actions.recordAnswer',
  arrival: 'serviceOrder.arrival.title',
  qualityCheck: 'serviceOrder.qualityCheck.title',
  readyForBilling: 'serviceOrderBilling.confirm.button',
  handover: 'serviceOrder.handover.title',
}

/** The German text of an i18n key: its first segment names the namespace file, the rest the path in it. */
function german(key: string): string {
  const [namespace, ...path] = key.split('.')
  let node: unknown = JSON.parse(readFileSync(join(LOCALES, `${namespace}.json`), 'utf8'))
  for (const part of path) node = (node as Record<string, unknown>)[part]
  if (typeof node !== 'string') throw new Error(`no German text for ${key}`)
  return node
}

const LABELS = Object.values(DUE_STEP_LABEL_KEYS).map(german)

// The receiver (`main`, `page`, `page.getByRole('main')`), then `.getByRole('button', { … })`.
const BUTTON_IN_PAGE =
  /(?<![\w.)])(?:main|page|page\.getByRole\(\s*['"`]main['"`]\s*\))\s*\.getByRole\(\s*['"`]button['"`]\s*,\s*\{([^}]*)\}\s*\)/g
const STRING_NAME = /name:\s*(['"`])((?:(?!\1).)*)\1/
const PATTERN_NAME = /name:\s*\/((?:\\.|[^/\\])+)\/([a-z]*)/
const EXACT = /exact:\s*true/

/** Would this `{ name, exact }` find a due step's header button? Playwright matches a string name
 *  as a case-insensitive substring of the button's name unless `exact`. */
function matchesDueStep(options: string): string | null {
  const pattern = PATTERN_NAME.exec(options)
  if (pattern) {
    const name = new RegExp(pattern[1], pattern[2])
    return LABELS.find((label) => name.test(label)) ?? null
  }
  const text = STRING_NAME.exec(options)
  if (!text) return null
  const name = text[2]
  const exact = EXACT.test(options)
  return LABELS.find((label) => (exact ? label === name : label.toLowerCase().includes(name.toLowerCase()))) ?? null
}

/** Each refused locator in a drive's source, as `<label>: <the locator's text>`. */
export function ambiguousPresses(source: string): string[] {
  const found: string[] = []
  for (const match of source.matchAll(BUTTON_IN_PAGE)) {
    const label = matchesDueStep(match[1])
    if (label === null) continue
    const after = source.slice((match.index ?? 0) + match[0].length)
    if (/^\s*\)\s*\.toHaveCount\(\s*0\s*\)/.test(after)) continue
    found.push(`${label}: ${match[0].replace(/\s+/g, ' ')}`)
  }
  return found
}

describe('drives press one due-step button on purpose (KAN-1272, KAN-1277)', () => {
  const files = readdirSync(DRIVES).filter((name) => name.endsWith('.drive.ts'))

  it('finds the drives', () => {
    expect(files.length).toBeGreaterThan(0)
  })

  it('names the labels the order header gives its due steps', () => {
    const page = readFileSync(PAGE, 'utf8')
    for (const key of Object.values(DUE_STEP_LABEL_KEYS)) expect(page).toContain(`label: t('${key}')`)
    expect(LABELS).toEqual(['Gruppe hinzufügen', 'Antwort erfassen', 'Fahrzeug ist da', 'Qualitätskontrolle', 'Rechnungsbereit', 'Fahrzeug übergeben'])
  })

  it('no drive looks for one of them by its name in the whole page', () => {
    const offenders = files.flatMap((name) => ambiguousPresses(readFileSync(join(DRIVES, name), 'utf8')).map((press) => `${name} · ${press}`))
    expect(offenders).toEqual([])
  })

  it('refuses every form of the ambiguous locator, and only that', () => {
    const refused = [
      `main.getByRole('button', { name: 'Qualitätskontrolle' })`,
      `main.getByRole("button", { name: "Rechnungsbereit", exact: true })`,
      'page.getByRole(`button`, { name: `Fahrzeug ist da` })',
      `page.getByRole('main').getByRole('button', { name: 'Gruppe hinzufügen' }).first()`,
      `main.getByRole('button', { name: /^Rechnungs/ })`,
      `main.getByRole('button', { name: 'antwort' })`,
      `main.getByRole('button', { name: 'Fahrzeug' })`,
    ]
    for (const source of refused) expect(ambiguousPresses(source), source).toHaveLength(1)
    const allowed = [
      `orderHeader(main).button('Fahrzeug ist da')`,
      `main.getByTestId('billing-confirm')`,
      `confirm.getByRole('button', { name: 'Rechnungsbereit' })`,
      `arrival.getByRole('button', { name: 'Fahrzeug ist da' })`,
      `main.getByRole('button', { name: 'Rechnungsbereit zurücknehmen' })`,
      `main.getByRole('button', { name: 'Fahrzeug', exact: true })`,
      `main.getByRole('button', { name: 'Übernehmen' })`,
      `expect(main.getByRole('button', { name: 'Fahrzeug übergeben' })).toHaveCount(0)`,
    ]
    for (const source of allowed) expect(ambiguousPresses(source), source).toEqual([])
  })
})
