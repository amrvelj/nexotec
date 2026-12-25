/// <reference types="node" />
// Node-only file in a browser-typed project — see no-hardcoded-colour.test.ts
// for why this one reference is the right opt-in.
import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import type { DueStep } from '../modules/aftersales/serviceOrderDueStep'

// KAN-1272, KAN-1277 (drives red after KAN-1173): the workshop order header's filled button is the
// step that is due, and a section (KAN-1266, a former tab) keeps its own button of the same name —
// «Qualitätskontrolle» in «Arbeit & Zeit», «Rechnungsbereit» in «Verrechnung», «Gruppe hinzufügen»
// in «Positionen», «Fahrzeug ist da» in «Annahme». A drive that looks for such a name in the whole
// page finds two buttons once the section is open, and Playwright's strict mode stops it. KAN-1272
// fixed one name and the drives stopped at the next one, so this guard covers every name the
// header's due step can carry, not one name.
//
// A drive presses one on purpose: the header's (`e2e-drives/support/orderHeader.ts`, the filled
// button with its text asserted, or a header button by name), the section's by its test id, or a
// dialog's (a dialog's buttons are scoped to the dialog, and a dialog carries the same names, so
// the guard cannot refuse every receiver as KAN-1272's did). Refused: `getByRole('button', { name })`
// on a whole page — `page` or any other window the drives' `test` provides (read from
// `support/drive.ts`), that window's `getByRole('main')` or `locator('main')`, `main`, or a name
// the file gives such a lookup — where the name would match a due step's label: any quoting, with
// or without `exact`, a pattern, spaces as Playwright normalises them. A count of none
// (`toHaveCount(0)`) asserts absence in the whole page and stays allowed.
//
// What it does not see: a name that is no literal (`{ name }`, `new RegExp(…)`), a button found by
// its text (`getByText`, `hasText`), and a whole page reached through a name it cannot follow
// (a window passed on under another name). The review reads those.

const HERE = dirname(fileURLToPath(import.meta.url))
const DRIVES = join(HERE, '..', '..', 'e2e-drives', 'drives')
const SUPPORT = join(HERE, '..', '..', 'e2e-drives', 'support')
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
  carLeaves: 'serviceOrder.carLeaves.action',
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

/** The windows the drives' `test` provides: `page` and each `Page` of its `base.extend<{ … }>`. */
export function windowsOf(driveSupport: string): string[] {
  const declared = /base\.extend<\{([^}]*)\}>/.exec(driveSupport)?.[1] ?? ''
  return ['page', ...[...declared.matchAll(/(\w+)\s*:\s*Page\b/g)].map((m) => m[1])]
}

const WINDOWS = windowsOf(readFileSync(join(SUPPORT, 'drive.ts'), 'utf8'))
const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** A window's main region: `<window>.getByRole('main'…)` or `<window>.locator('main')`. */
function mainOf(windows: string[]): string {
  const window = `(?:${windows.map(escape).join('|')})`
  return `${window}\\s*\\.\\s*(?:getByRole\\(\\s*['"\`]main['"\`][^)]*\\)|locator\\(\\s*['"\`]main['"\`]\\s*\\))`
}

/** Every receiver in this source that is a whole page: the windows, their main region, `main`, and
 *  a name the source gives to one of these (`const desk = colleague.getByRole('main')`). */
function wholePages(source: string, windows: string[]): string {
  const direct = [mainOf(windows), ...windows.map(escape), 'main']
  const named = new RegExp(`(?:const|let)\\s+(\\w+)\\s*=\\s*(?:${direct.join('|')})\\s*(?:[;\\n])`, 'g')
  const aliases = [...source.matchAll(named)].map((m) => m[1])
  return `(?:${[...direct, ...aliases.map(escape)].join('|')})`
}

const STRING_NAME = /name:\s*(['"`])((?:(?!\1).)*)\1/
/** Playwright's accessible names compare with spaces collapsed and trimmed. */
const normalised = (text: string) => text.replace(/\s+/g, ' ').trim()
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
  const name = normalised(text[2])
  const exact = EXACT.test(options)
  return LABELS.find((label) => (exact ? label === name : label.toLowerCase().includes(name.toLowerCase()))) ?? null
}

/** Each refused locator in a drive's source, as `<label>: <the locator's text>`. */
export function ambiguousPresses(source: string, windows: string[] = WINDOWS): string[] {
  const found: string[] = []
  // The receiver, not the tail of a longer name or call, then `.getByRole('button', { … })`.
  const buttonInPage = new RegExp(
    `(?<![\\w.)])${wholePages(source, windows)}\\s*\\.getByRole\\(\\s*['"\`]button['"\`]\\s*,\\s*\\{([^}]*)\\}\\s*\\)`,
    'g',
  )
  for (const match of source.matchAll(buttonInPage)) {
    const label = matchesDueStep(match[1])
    if (label === null) continue
    const after = source.slice((match.index ?? 0) + match[0].length)
    if (/^\s*\)\s*\.toHaveCount\(\s*0\s*\)/.test(after)) continue
    found.push(`${label}: ${match[0].replace(/\s+/g, ' ')}`)
  }
  return found
}

describe('drives press one due-step button on purpose (KAN-1272, KAN-1277)', () => {
  const files = [
    ...readdirSync(DRIVES).filter((name) => name.endsWith('.drive.ts')).map((name) => join(DRIVES, name)),
    ...readdirSync(SUPPORT).filter((name) => name.endsWith('.ts') && !name.endsWith('.test.ts')).map((name) => join(SUPPORT, name)),
  ]

  it('finds the drives and the windows their test provides', () => {
    expect(files.some((file) => file.endsWith('.drive.ts'))).toBe(true)
    expect(WINDOWS).toEqual(['page', 'phone', 'colleague'])
  })

  it('names the labels the order header gives its due steps', () => {
    const page = readFileSync(PAGE, 'utf8')
    for (const key of Object.values(DUE_STEP_LABEL_KEYS)) expect(page).toContain(`label: t('${key}')`)
    expect(LABELS).toEqual(['Gruppe hinzufügen', 'Antwort erfassen', 'Fahrzeug ist da', 'Qualitätskontrolle', 'Rechnungsbereit', 'Fahrzeug übergeben', 'Fahrzeug geht: festhalten'])
  })

  it('no drive looks for one of them by its name in the whole page', () => {
    const offenders = files.flatMap((file) => ambiguousPresses(readFileSync(file, 'utf8')).map((press) => `${file.split('e2e-drives/')[1]} · ${press}`))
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
      `colleague.getByRole('button', { name: 'Qualitätskontrolle' })`,
      `phone.getByRole('button', { name: 'Rechnungsbereit' })`,
      `page.locator('main').getByRole('button', { name: 'Fahrzeug übergeben' })`,
      `colleague.getByRole('main', {}).getByRole('button', { name: 'Antwort erfassen' })`,
      `const desk = colleague.getByRole('main')\nawait desk.getByRole('button', { name: 'Rechnungsbereit' }).click()`,
      `main.getByRole('button', { name: '  Fahrzeug  ist da ', exact: true })`,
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
