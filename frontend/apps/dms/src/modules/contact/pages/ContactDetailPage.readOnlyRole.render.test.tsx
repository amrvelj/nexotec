// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_GATED_CAPABILITIES, installFakeBackend, readerSession } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import { formatCurrencyChf } from '../../../shared/format'
import { ContactDetailPage } from './ContactDetailPage'

// KAN-1649 (ADR-104, KAN-430): the contact's fields and points, do-not-contact, the blocks and the
// merge ask `contacts`; linking a vehicle and ending its entry ask `contact_vehicle_links`. Without
// the right the value stays and the control is not there.

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const point = {
  contactId: 'c1', label: null, isPrimary: true, validFrom: '2026-01-01T00:00:00Z', validTo: null, doNotUse: false, doNotUseReason: null,
  consentGranted: false, consentScope: null, consentSource: null, consentTimestamp: null,
}
const carRow = {
  id: 'vp-1', role: 'owner', effectiveFrom: '2024-01-01T00:00:00Z', effectiveTo: null, otherParties: [], stockItem: null,
  vehicle: { id: 'veh-1', vin: 'WVWZZZ1JZXW000001', make: 'Seat', model: 'Leon' },
}

function render(writableCapabilities: string[], { tab, cars = [carRow] }: { tab?: string; cars?: unknown[] } = {}) {
  const none = () => ({ items: [], nextCursor: null })
  installFakeBackend([
    readerSession({}, { writableCapabilities }),
    { match: /^\/contacts\/c1\/phones$/, handler: () => ({ items: [{ ...point, id: 'p1', phoneType: 'mobile', phoneE164: '+41791110000' }] }) },
    { match: /^\/contacts\/c1\/emails$/, handler: () => ({ items: [{ ...point, id: 'e1', emailType: 'personal', emailAddress: 'ursula.vogt@example.ch' }] }) },
    { match: /^\/contacts\/c1\/vehicles$/, handler: () => ({ items: cars, nextCursor: null }) },
    { match: /^\/contacts\/c1\/(external-ids|audit-log)$/, handler: none },
    { match: /^\/sales\/(offers|contracts)$/, handler: none },
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'user-7', label: 'Rey Ortiz' }] }) },
    {
      match: /^\/contacts\/c1$/,
      handler: () =>
        contact({
          id: 'c1', firstName: 'Ursula', lastName: 'Vogt', salutation: 'frau', website: 'https://vogt.example.ch', tags: ['Stammkundin'],
          notes: 'Ruft lieber abends an.', advisorId: 'user-7', advisorLabel: 'Rey Ortiz', newsletter: true, creditLimit: '12500.00',
        }),
    },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/contacts/:id" element={<ContactDetailPage />} />
    </Routes>,
    { route: `/contacts/c1${tab ? `?tab=${tab}` : ''}` },
  )
}

const menuText = (key: string) => i18n.t(`contactRowMenu.${key}`)
const field = (key: string) => screen.getByText(i18n.t(`contactDetail.overview.fields.${key}`)).parentElement!
const inputs = () => ['textbox', 'combobox', 'checkbox', 'spinbutton'].flatMap((role) => screen.queryAllByRole(role))
const editable = () => document.querySelectorAll('[data-inline-editable], [data-inline-edit-pencil]')
async function overflow() {
  await userEvent.setup().click(await screen.findByRole('button', { name: i18n.t('common.moreActions') }))
  return within(await screen.findByRole('menu')).getAllByRole('menuitem').map((item) => item.textContent)
}

afterEach(() => cleanup())

describe('Contact 360 for a role that may not write contacts (KAN-1649)', () => {
  it('has no primary, no alternative, and an overflow that only copies the number', async () => {
    render([])
    expect(await overflow()).toEqual([menuText('copyContactNumber')])
    expect(screen.queryByRole('button', { name: menuText('newOffer') })).toBeNull()
    expect(screen.queryByRole('button', { name: menuText('linkVehicle') })).toBeNull()
  })

  it('shows every value as text: no input, no box, no pencil, no focus stop', async () => {
    render([])
    await screen.findAllByText('+41791110000')
    expect(inputs()).toEqual([])
    expect(editable()).toHaveLength(0)
    // The page's own buttons: none is left inside the overview's cards.
    const cards = document.querySelector('[data-card="contact-points"]')!.parentElement!
    expect(within(cards as HTMLElement).queryAllByRole('button')).toEqual([])

    expect(field('firstName')).toHaveTextContent('Ursula')
    expect(field('salutation')).toHaveTextContent('Frau')
    expect(field('advisor')).toHaveTextContent('Rey Ortiz')
    expect(field('creditLimit')).toHaveTextContent(formatCurrencyChf(12500))
    expect(field('newsletter')).toHaveTextContent(i18n.t('common.yes'))
    expect(field('marketingConsent')).toHaveTextContent(i18n.t('common.no'))
    expect(field('noAdvertising')).toHaveTextContent(i18n.t('common.no'))
    expect(field('roles')).toHaveTextContent(i18n.t('contactEnums.role.customer'))
    expect(field('tags')).toHaveTextContent('Stammkundin')
    expect(field('contactGroups')).toHaveTextContent(i18n.t('common.notSet'))
    expect(field('notes')).toHaveTextContent('Ruft lieber abends an.')
    expect(screen.queryByText(i18n.t('contactDetail.overview.enterAddress'))).toBeNull()
    // What only reads stays: the number and the address to write to are live, the website opens.
    expect(screen.getByRole('link', { name: '+41791110000' })).toHaveAttribute('href', 'tel:+41791110000')
    expect(screen.getByRole('link', { name: 'https://vogt.example.ch' })).toBeInTheDocument()
  })

  it('lists the vehicles and offers no link, with a car and without one', async () => {
    render([], { tab: 'vehicles' })
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: i18n.t('common.rowActionsLabel') }))
    const items = within(await screen.findByRole('menu')).getAllByRole('menuitem').map((item) => item.textContent)
    expect(items[0]).toBe(i18n.t('contactDetail.vehicles.openVehicle'))
    expect(items).not.toContain(i18n.t('contactDetail.vehicles.endEntry'))
    expect(screen.queryByRole('button', { name: i18n.t('contactDetail.vehicles.addAction') })).toBeNull()
    cleanup()

    render([], { tab: 'vehicles', cars: [] })
    await screen.findByText(i18n.t('contactDetail.vehicles.emptyState.title'))
    expect(screen.queryByRole('button', { name: i18n.t('contactDetail.vehicles.addAction') })).toBeNull()
  })
})

describe('Contact 360 with a right (KAN-1649)', () => {
  it('is as before with all of them', async () => {
    render(ALL_GATED_CAPABILITIES)
    await screen.findAllByText('+41791110000')
    expect(editable().length).toBeGreaterThan(20)
    expect(screen.getAllByRole('checkbox').length).toBeGreaterThan(5)
    expect(screen.getByRole('button', { name: new RegExp(i18n.t('contactDetail.contactPoints.addPhone')) })).toBeInTheDocument()
    expect(await overflow()).toEqual(expect.arrayContaining([menuText('linkVehicle'), menuText('setDoNotContact'), menuText('setCreditBlock'), menuText('setBlock'), menuText('mergeInto')]))
  })

  it('`contacts` alone writes the contact, and links no vehicle', async () => {
    render(['contacts'])
    await screen.findAllByText('+41791110000')
    expect(editable().length).toBeGreaterThan(20)
    const items = await overflow()
    expect(items).toContain(menuText('setDoNotContact'))
    expect(items).not.toContain(menuText('linkVehicle'))
  })

  it('`contact_vehicle_links` alone links a vehicle, and writes nothing else', async () => {
    render(['contact_vehicle_links'], { tab: 'vehicles' })
    expect(await screen.findByRole('button', { name: i18n.t('contactDetail.vehicles.addAction') })).toBeInTheDocument()
    expect(await overflow()).toEqual([menuText('linkVehicle'), menuText('copyContactNumber')])
    cleanup()

    render(['contact_vehicle_links'])
    await screen.findAllByText('+41791110000')
    expect(inputs()).toEqual([])
    expect(editable()).toHaveLength(0)
  })
})
