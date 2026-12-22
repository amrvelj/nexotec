// KAN-1272, KAN-1277: since KAN-1173 the workshop order's header names the step that is due, and a
// tab keeps its own button of the same name: «Gruppe hinzufügen» (Positionen), «Fahrzeug ist da»
// (Annahme), «Qualitätskontrolle» (Arbeit & Zeit), «Rechnungsbereit» (Verrechnung). A drive that
// looks for one of these names in the whole page finds two buttons once that tab is open, and
// Playwright's strict mode stops the drive. So a drive presses one on purpose: the header's,
// through this helper, or the tab's by its test id. `src/architecture/drives-press-one-due-step-button.test.ts`
// refuses the name alone.

import type { Locator } from '@playwright/test'

/** The order header (the kit's DetailHeader): its filled button and the buttons beside it. */
export function orderHeader(main: Locator): { dueStep: Locator; button: (name: string) => Locator } {
  const header = main.locator('[data-record-header]')
  return {
    /** The one filled button: the step that is due (KAN-1173). Assert its text before pressing it. */
    dueStep: header.locator('button[data-variant="filled"]'),
    /** A button of the header by its name: the due step or the outlined alternative. */
    button: (name: string) => header.getByRole('button', { name }),
  }
}
