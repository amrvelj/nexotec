import { expect } from '@playwright/test'
import type { PublishingProfileRead } from '../src/api/types'
import { serveStaffSession, test } from './fixtures'

// KAN-1655: a browser takes the focus off a control that becomes disabled, and the next Tab starts at the top of
// the page. jsdom leaves it there, so this is where «saving moves no focus on «Veröffentlichung»» is really seen:
// by keyboard alone, while the save is on its way and after it.

const profile = (overrides: Partial<PublishingProfileRead> = {}) =>
  ({
    dealershipId: 'dealership-1', tradeName: 'Garage Muster', websiteDomain: null, isPublished: false, socialProfiles: {}, agbUrl: null,
    agbDocument: null, locationOverrides: [], images: [], version: 4,
    leadRouting: [{ locationId: 'loc-1', locationName: 'Zürich Nord', leadEmail: null, leadPhone: null, createsTask: false, recipientUserId: null, recipientRole: null }],
    ...overrides,
  }) as PublishingProfileRead

test('«Eigene Angaben» and «Speichern» on «Veröffentlichung» keep the focus while they save and after it', async ({ page }) => {
  await serveStaffSession(page, { writableCapabilities: ['publishing_profile'] })
  await page.route('**/v1/dealerships/*/publishing-profile', (route) => route.fulfill({ json: profile() }))
  await page.route('**/v1/dealerships/*/publishing-profile/validation?**', (route) => route.fulfill({ json: { channel: 'website', ready: true, missing: [] } }))
  let release = () => {}
  const answerOf = (json: unknown) => {
    const held = new Promise<void>((resolve) => (release = resolve))
    return async (route: { fulfill: (answer: { json: unknown }) => Promise<void> }) => {
      await held
      await route.fulfill({ json })
    }
  }
  const own = profile({ version: 5, locationOverrides: [{ locationId: 'loc-1' } as PublishingProfileRead['locationOverrides'][number]] })
  await page.route('**/v1/dealerships/*/publishing-profile/locations/loc-1', answerOf(own))

  await page.goto('/administration/sales/publishing')
  await page.getByRole('textbox', { name: 'Angaben für' }).click()
  await page.getByRole('option', { name: 'Zürich Nord' }).click()
  const toggle = page.getByRole('switch', { name: 'Eigene Angaben für diesen Standort' })
  await toggle.focus()
  await page.keyboard.press('Space')
  await expect(toggle).toBeChecked()
  await expect(toggle).toBeFocused()
  release()
  await expect(page.getByRole('heading', { name: 'Öffentlicher Auftritt' })).toBeVisible()
  await expect(toggle).toBeFocused()

  const saved = profile({ version: 6, leadRouting: [{ ...own.leadRouting[0], leadPhone: '+41 44 123 45 67' }] })
  await page.route('**/v1/dealerships/*/publishing-profile/locations/loc-1/lead-routing', answerOf(saved))
  const section = page.getByRole('region', { name: 'Anfragen' })
  await section.getByRole('textbox', { name: 'Telefon für Anfragen' }).fill('+41 44 123 45 67')
  const save = section.getByRole('button', { name: 'Speichern' })
  await save.focus()
  await page.keyboard.press('Enter')
  await expect(save).toHaveAttribute('aria-disabled', 'true')
  await expect(save).toBeFocused()
  release()
  await expect(section.getByRole('status')).toBeVisible()
  await expect(save).toBeFocused()
})
