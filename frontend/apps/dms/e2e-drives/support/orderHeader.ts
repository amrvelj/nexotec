// KAN-1272, KAN-1277: since KAN-1173 the workshop order's header names the step that is due, and a
// section keeps its own button of the same name: «Gruppe hinzufügen» (Positionen), «Fahrzeug ist da»
// (Annahme). A drive that looks for one of these names in the whole page finds two buttons once that
// section is open, and Playwright's strict mode stops the drive. So a drive presses one on purpose: the header's,
// through this helper, or the section's by its test id. `src/architecture/drives-press-one-due-step-button.test.ts`
// refuses the name alone.

import { expect, type Locator } from '@playwright/test'

/** The order header (the kit's DetailHeader): its filled button, the buttons beside it, its badges. */
export function orderHeader(main: Locator): { dueStep: Locator; button: (name: string) => Locator; badge: (name: string) => Locator } {
  const header = main.locator('[data-record-header]')
  return {
    /** The one filled button: the step that is due (KAN-1173). Assert its text before pressing it. */
    dueStep: header.locator('button[data-variant="filled"]'),
    /** A button of the header by its name: the due step or the outlined alternative. */
    button: (name: string) => header.getByRole('button', { name }),
    /** A badge under the title. The progress line below the header carries the same words (KAN-1266). */
    badge: (name: string) => header.getByText(name, { exact: true }).locator('xpath=self::*[not(ancestor::button)]'),
  }
}

/** KAN-1266: the sections of the order page, the former tabs. */
type OrderSectionName = 'Positionen' | 'Teile' | 'Übersicht' | 'Planung' | 'Annahme' | 'Arbeit & Zeit'

/** Opens a section of the order page where it is folded, and gives it. The positions and the section
 * of the next step are open anyway; a section folds again once the next step moves on. */
export async function openSection(main: Locator, name: OrderSectionName): Promise<Locator> {
  const section = main.getByRole('region', { name, exact: true })
  await expect(section).toBeVisible()
  const folded = section.getByRole('button', { name, exact: true, expanded: false })
  if ((await folded.count()) > 0) await folded.click()
  await expect(folded).toHaveCount(0)
  return section
}

export interface ClosingPage {
  /** A badge beside the customer and the order's number: the order's state, then the workshop's. */
  badge: (name: string) => Locator
  /** One of the page's numbered cards: «Zeit zu verrechnen», «Qualitätskontrolle», «Rechnung an». */
  card: (name: 'Zeit zu verrechnen' | 'Qualitätskontrolle' | 'Rechnung an') => Locator
  /** The process bar: its words, and the one filled button of the page. */
  bar: Locator
  mainButton: Locator
}

/** KAN-1266: «Abschluss», the order's own page for the time to bill, the quality check and
 * «Rechnungsbereit», then the handover. Opened as the step that is due. */
export async function openClosing(main: Locator): Promise<ClosingPage> {
  const { dueStep } = orderHeader(main)
  await expect(dueStep).toHaveText('Abschluss')
  await dueStep.click()
  return closingPage(main)
}

/** The same page from «⋯», before «Abschluss» is the step that is due. */
export async function openClosingEarly(main: Locator): Promise<ClosingPage> {
  await main.locator('[data-record-header]').getByRole('button', { name: 'Weitere Aktionen' }).click()
  await main.page().getByRole('menuitem', { name: 'Abschluss' }).click()
  return closingPage(main)
}

export async function closingPage(main: Locator): Promise<ClosingPage> {
  await expect(main.getByTestId('order-closing')).toBeVisible()
  const bar = main.locator('[data-process-bar]')
  return {
    badge: (name) => main.getByTestId('closing-header').getByText(name, { exact: true }),
    card: (name) => main.getByRole('region', { name, exact: true }),
    bar,
    mainButton: bar.locator('button[data-variant="filled"]'),
  }
}

/** One press on «Bestanden» and the check is saved. */
export async function passCheck(closing: ClosingPage): Promise<void> {
  const check = closing.card('Qualitätskontrolle')
  await check.getByRole('button', { name: 'Bestanden', exact: true }).click()
  await check.getByRole('button', { name: 'Kontrolle speichern' }).click()
  await expect(closing.badge('Kontrolliert')).toBeVisible()
}

/** Back on the order's page, by the page's link beside its title. */
export async function backToOrder(main: Locator): Promise<void> {
  await main.getByTestId('closing-header').getByRole('button', { name: 'Zurück zum Auftrag' }).click()
  await expect(main.getByRole('region', { name: 'Positionen', exact: true })).toBeVisible()
}
