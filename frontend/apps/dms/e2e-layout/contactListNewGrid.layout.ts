import { expect, type Page } from '@playwright/test'
import { contact, contactAddress, contactPage } from '../src/test/fixtures'
import { serveStaffSession, test } from './fixtures'

// KAN-1206 (UIR-03): the contact list on the new grid in a real browser. jsdom lays nothing out, so
// whether Anto's default set (Nr., Name, Rollen, Sperre, Telefon, Ort, E-Mail; 22.12.2026, «Ort» before
// «E-Mail» since KAN-1237) shows whole at a normal window, and the automatic columns join as the width
// allows, is proved here.
// `KAN1206_SHOTS=<dir>` also writes the ticket's screenshots (exit criterion 3).

const PEOPLE: [string, string, string, string | null, string, string, ('customer' | 'supplier')[], boolean, boolean][] = [
  ['K-000101', 'Petra', 'Zahler-429922', '+41 79 412 33 21', 'petra.zahler@bluewin.ch', 'Zürich', ['customer'], false, false],
  ['K-000102', 'Laura', 'Muster', null, 'laura.muster@gmx.ch', 'Bern', ['customer'], true, false],
  ['K-000103', 'Marco', 'Bernasconi', '+41 76 300 12 45', 'm.bernasconi@sunrise.ch', 'Lugano', ['customer', 'supplier'], false, true],
  ['K-000104', 'Sophie', 'Favre', '+41 78 220 99 10', 'sophie.favre@outlook.com', 'Lausanne', [], false, false],
  ['K-000105', 'Hans-Peter', 'Gerber-Lüthi', '+41 79 555 01 02', 'hp.gerber@garage-gerber.ch', 'Thun', ['supplier'], true, true],
]

const ROWS = PEOPLE.map(([contactNumber, firstName, lastName, phoneMobile, email, locality, roles, blocked, creditBlock], i) =>
  contact({
    id: `c${i}`, contactNumber, firstName, lastName, phoneMobile, phoneLandline: phoneMobile ? null : '+41 31 222 33 44', email,
    roles, blocked, creditBlock, preferredChannel: i === 0 ? 'phone' : 'email', advisorLabel: 'Test Advisor', tags: i === 2 ? ['Flotte'] : [],
    address: contactAddress({ id: `a${i}`, contactId: `c${i}`, addressLocality: locality }),
  }),
)

async function serveContacts(page: Page, writableCapabilities: readonly string[] = []) {
  await serveStaffSession(page, { writableCapabilities })
  await page.route('**/v1/contacts?**', (route) => {
    const params = new URL(route.request().url()).searchParams
    const filters = params.getAll('filter')
    const items = ROWS.filter((r) =>
      filters.every((f) =>
        f === 'roles:is:customer' || f === 'roles:in:customer' ? r.roles?.includes('customer')
          : f === 'blocks:is:true' ? r.blocked || r.creditBlock
            : f === 'lifecycleStatus:is:prospect' ? r.lifecycleStatus === 'prospect'
              : true,
      ) && (!params.get('advisorUserId') || r.advisorLabel !== null),
    )
    return route.fulfill({ json: { ...contactPage(params.get('limit') === '1' ? [] : items), total: items.length } })
  })
}

const AUTOMATIC = ['Typ', 'Sprache', 'Status', 'Betreuer', 'Tags', 'Geändert']
async function headings(page: Page): Promise<string[]> {
  return (await page.getByRole('columnheader').allTextContents()).map((h) => h.trim()).filter(Boolean)
}

/** Every heading and cell whose content does not fit its box (as the stock list's layout test). */
async function cut(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const out: string[] = []
    for (const box of Array.from(document.querySelectorAll<HTMLElement>('[role="columnheader"], [role="cell"]'))) {
      const text = (box.textContent ?? '').trim()
      if (!text) continue
      const inner = Array.from(box.querySelectorAll<HTMLElement>('*')).concat(box)
      let overflows = inner.some((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).overflow !== 'visible')
      if (box.getAttribute('role') === 'columnheader') {
        const edge = box.getBoundingClientRect()
        overflows ||= inner
          .filter((e) => e !== box && getComputedStyle(e).position !== 'absolute' && e.getBoundingClientRect().width > 0)
          .some((e) => {
            const r = e.getBoundingClientRect()
            return r.right > edge.right + 0.5 || r.left < edge.left - 0.5
          })
      }
      if (overflows) out.push(text.slice(0, 40))
    }
    return out
  })
}

async function shot(page: Page, name: string) {
  if (process.env.KAN1206_SHOTS) await page.screenshot({ path: `${process.env.KAN1206_SHOTS}/${name}.png` })
}

test('at a normal window Anto’s default set shows whole, the views as tabs with counts', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveContacts(page)
  await page.goto('/contacts')
  await expect(page.getByText('K-000101')).toBeVisible()
  const shown = await headings(page)
  expect(shown.slice(0, 7)).toEqual(['Kontaktnr.', 'Name', 'Rollen', 'Sperre', 'Telefon', 'Ort', 'E-Mail'])
  await expect(page.getByRole('button', { name: /^Gesperrt, 3/ })).toBeVisible()
  expect(await cut(page)).toEqual([])
  await shot(page, 'kan1206-contact-list-1600')
})

test('at a wide window the automatic columns join, in Anto’s order', async ({ page }) => {
  await page.setViewportSize({ width: 2600, height: 900 })
  await serveContacts(page)
  await page.goto('/contacts')
  await expect(page.getByText('K-000101')).toBeVisible()
  await expect.poll(async () => (await headings(page)).filter((h) => AUTOMATIC.some((a) => h.startsWith(a)))).toEqual(AUTOMATIC)
  expect(await cut(page)).toEqual([])
})

test('a filter on «Rollen» from its heading, and the short form (screenshots)', async ({ page }) => {
  await page.setViewportSize({ width: 1600, height: 900 })
  await serveContacts(page, ['contacts']) // «Neuer Kontakt» is for a role that may create one (KAN-1649)
  await page.goto('/contacts')
  await expect(page.getByText('K-000101')).toBeVisible()
  await page.getByRole('button', { name: 'Filtern, sortieren, ausblenden: Rollen' }).click()
  await page.getByLabel('Kunde', { exact: true }).click()
  await expect(page.getByRole('row').filter({ hasText: 'K-000104' })).toHaveCount(0)
  await shot(page, 'kan1206-contact-list-role-filter-1600')

  await page.keyboard.press('Escape')
  await page.getByRole('button', { name: 'Neuer Kontakt' }).first().click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.waitForTimeout(300)
  await shot(page, 'kan1206-contact-short-form-1600')
})
