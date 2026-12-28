// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { PublishingImageRead, PublishingProfileRead } from '../../../api/types'
import { PublishingPage } from './PublishingPage'

// KAN-1655: saving moves no focus on «Veröffentlichung». A browser takes the focus off a control that becomes
// disabled, so none may be disabled while its own change is being saved; it ignores a second press instead.
// (jsdom leaves the focus where it was: the disabled attribute is what these tests watch.)

const override = { locationId: 'loc-1' }
const image = (id: string, position: number, isPrimary: boolean) =>
  ({ id, locationId: 'loc-1', kind: 'team', position, isPrimary }) as PublishingImageRead
const profile = (overrides: Partial<PublishingProfileRead> = {}) =>
  ({
    dealershipId: 'dealership-1',
    tradeName: 'Garage Muster',
    websiteDomain: null,
    isPublished: false,
    socialProfiles: {},
    agbUrl: null,
    agbDocument: null,
    locationOverrides: [],
    leadRouting: [{ locationId: 'loc-1', locationName: 'Zürich Nord', createsTask: false }],
    images: [image('img-1', 0, true), image('img-2', 1, false)],
    version: 4,
    ...overrides,
  }) as PublishingProfileRead

/** Opens the page; `write` answers with `after` once `release` is called. */
async function open(method: string, write: RegExp, after: PublishingProfileRead) {
  let release = () => {}
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  const backend = installFakeBackend([
    {
      method,
      match: write,
      handler: async () => {
        await held
        return after
      },
    },
    { method: 'GET', match: /\/dealerships\/dealership-1\/publishing-profile$/, handler: () => profile() },
    { method: 'GET', match: /\/publishing-profile\/validation$/, handler: () => ({ channel: 'website', ready: true, missing: [] }) },
    { method: 'GET', match: /\/public-stock$/, handler: () => ({ dealershipId: 'dealership-1', total: 0, items: [] }) },
  ])
  const user = userEvent.setup()
  renderWithProviders(<PublishingPage />, { route: '/administration/sales/publishing' })
  await screen.findByRole('heading', { name: 'Öffentlicher Auftritt' })
  return { user, backend, release, sent: () => backend.callsTo(write, method) }
}

async function chooseLocation(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByRole('textbox', { name: 'Angaben für' }))
  await user.click(await screen.findByRole('option', { name: 'Zürich Nord' }))
}

const { createObjectURL } = URL
beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:fake')
})
afterEach(() => {
  URL.createObjectURL = createObjectURL
})

/** Pressed once, twice while the first is on its way, and answered: the focus is on it all the time. */
async function staysFocused(page: Awaited<ReturnType<typeof open>>, control: HTMLElement) {
  await page.user.click(control)
  await waitFor(() => expect(page.sent()).toHaveLength(1))
  expect(control).toBeEnabled()
  expect(control).toHaveFocus()

  await page.user.click(control)
  page.release()
  return async (answered: () => void) => {
    await waitFor(answered)
    expect(page.sent()).toHaveLength(1)
    expect(control).toBeEnabled()
    expect(control).toHaveFocus()
  }
}

describe('«Veröffentlichung» — saving moves no focus (KAN-1655)', () => {
  it('the switch «Eigene Angaben» shows what was pressed and keeps the focus', async () => {
    const page = await open('POST', /\/publishing-profile\/locations\/loc-1$/, profile({ version: 5, locationOverrides: [override as never] }))
    await chooseLocation(page.user)
    const toggle = screen.getByRole('switch', { name: 'Eigene Angaben für diesen Standort' })
    const answered = await staysFocused(page, toggle)
    expect(toggle).toBeChecked()
    await answered(() => expect(screen.getByRole('heading', { name: 'Öffentlicher Auftritt' })).toBeInTheDocument())
    expect(toggle).toBeChecked()
  })

  it("a section's «Speichern» keeps the focus", async () => {
    const page = await open('PATCH', /\/publishing-profile$/, profile({ version: 5, websiteDomain: 'garage-muster.ch' }))
    const section = within(screen.getByRole('region', { name: 'Öffentlicher Auftritt' }))
    await page.user.type(section.getByRole('textbox', { name: (n) => n.startsWith('Domain der Website') }), 'garage-muster.ch')
    const answered = await staysFocused(page, section.getByRole('button', { name: 'Speichern' }))
    await answered(() => expect(section.getByText(i18n.t('business.saved'))).toBeInTheDocument())
  })

  it.each([
    ['the terms', 'PUT', /\/publishing-profile\/agb$/, 'AGB', 'application/pdf'],
    ['a photo', 'POST', /\/locations\/loc-1\/images\/team$/, 'Team', 'image/png'],
  ])('«Hochladen» of %s keeps the focus', async (_what, method, path, group, type) => {
    const page = await open(method, path, profile({ version: 5 }))
    if (group === 'Team') await chooseLocation(page.user)
    const field = await screen.findByRole('group', { name: (n) => n.startsWith(group) })
    fireEvent.change(field.querySelector('input[type=file]')!, { target: { files: [new File(['x'], 'x', { type })] } })
    const answered = await staysFocused(page, within(field).getByRole('button', { name: 'Hochladen' }))
    await answered(() => expect(within(field).queryByText('x')).not.toBeInTheDocument())
  })

  it('the arrow that brought a photo to the front keeps the focus, and sends nothing there', async () => {
    const page = await open('PUT', /\/locations\/loc-1\/images\/team\/order$/, profile({ version: 5, images: [image('img-2', 0, false), image('img-1', 1, true)] }))
    await chooseLocation(page.user)
    const team = within(await screen.findByRole('group', { name: 'Team' }))
    const forward = () => team.getAllByRole('button', { name: i18n.t('publishing.imagery.moveUp') })
    const pressed = forward()[1]
    await page.user.click(pressed)
    page.release()
    await waitFor(() => expect(forward()[0]).toBe(pressed))
    expect(pressed).toBeEnabled()
    expect(pressed).toHaveFocus()
    expect(pressed).toHaveAttribute('aria-disabled', 'true')
    await page.user.click(pressed)
    expect(page.sent()).toHaveLength(1)
  })

  it('the star that made a photo the first one keeps the focus', async () => {
    const page = await open('POST', /\/images\/img-2\/primary$/, profile({ version: 5, images: [image('img-1', 0, false), image('img-2', 1, true)] }))
    await chooseLocation(page.user)
    const team = within(await screen.findByRole('group', { name: 'Team' }))
    const star = team.getAllByRole('button', { name: i18n.t('publishing.imagery.makePrimary') })[1]
    await page.user.click(star)
    page.release()
    await waitFor(() => expect(star).toHaveAttribute('aria-disabled', 'true'))
    expect(star).toBeEnabled()
    expect(star).toHaveFocus()
  })
})
