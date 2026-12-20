// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { ValuationRead } from '../../../api/types'
import { ValuationsListPage } from './ValuationsListPage'
import { expectRowMenuLinks } from '../../../test/rowMenuLink'

// KAN-928 (ADR-061: the row menu is the single definition) — the valuations
// grid's row menu carries the detail's «Kontakt zuordnen» and runs the same
// call, so a walk-in's valuation found in the list gets its contact there.
//
// jsdom has no layout, so the virtualizer is replaced by "render every row"
// (as in ValuationsListPage.createOffer.render.test.tsx).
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

const VALUATION = {
  id: 'val-1', valuationNumber: 'B-000001', status: 'valid', source: 'manual', hasSignedContract: false,
  contactId: null, contactLabel: null, vehicleId: null, vehicleMake: 'VW', vehicleModel: 'Golf', vehicleTrim: null,
  vehicleVin: 'WVWZZZ1KZAW569001', finalOffer: '12000.00', deductions: [], version: 2, validFrom: '2026-10-01',
  validUntil: '2026-12-31', createdAt: '2026-10-01T00:00:00Z', updatedAt: '2026-10-01T00:00:00Z',
} as unknown as ValuationRead

const CONTACT = { id: 'c-1', contactNumber: 'K-000042', firstName: 'Didier', lastName: 'Perrin', companyName: null }

function install(valuation: Partial<ValuationRead> = {}) {
  return installFakeBackend([
    {
      method: 'GET',
      match: /^\/valuations$/,
      handler: () => ({ items: [{ ...VALUATION, ...valuation }], nextCursor: null, total: 1, totalIsEstimate: false }),
    },
    { method: 'GET', match: /^\/contacts$/, handler: () => ({ items: [CONTACT], nextCursor: null, total: 1, totalIsEstimate: false }) },
    { method: 'POST', match: /^\/valuations\/val-1\/contact$/, handler: () => ({ ...VALUATION, contactId: 'c-1', contactLabel: 'Didier Perrin', version: 3 }) },
  ])
}

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/valuations" element={<ValuationsListPage />} />
    </Routes>,
    { route: '/valuations' },
  )
}

async function openRowMenu(user: ReturnType<typeof userEvent.setup>) {
  const [menuButton] = await screen.findAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
  await user.click(menuButton)
}

const attachItem = () => ({ name: new RegExp(i18n.t('valuationDetail.actions.attachContact')) })

describe('ValuationsListPage — «Kontakt zuordnen» in the row menu (KAN-928)', () => {
  it('attaches the picked contact to the row’s valuation', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderPage()

    await openRowMenu(user)
    await user.click(await screen.findByRole('menuitem', attachItem()))
    await user.type(await screen.findByPlaceholderText(i18n.t('valuationDetail.attachContactDialog.search')), 'Perrin')
    await user.click(await screen.findByRole('option', { name: /Didier Perrin/ }))

    await waitFor(() => expect(backend.callsTo(/\/valuations\/val-1\/contact$/, 'POST')).toHaveLength(1))
    const [call] = backend.callsTo(/\/valuations\/val-1\/contact$/, 'POST')
    expect(call.headers.get('If-Match')).toBe('2')
    expect(call.body).toEqual({ contactId: 'c-1' })
  })

  it('is disabled with its reason while an open contract carries the valuation (KAN-928 PR-1c)', async () => {
    const user = userEvent.setup()
    const backend = install({ hasPendingContract: true } as Partial<ValuationRead>)
    renderPage()

    await openRowMenu(user)
    const item = await screen.findByRole('menuitem', attachItem())
    expect(item).toBeDisabled()
    expect(item).toHaveTextContent(i18n.t('valuationDetail.actions.attachContactOpenContract'))
    expect(backend.callsTo(/\/valuations\/val-1\/contact$/, 'POST')).toHaveLength(0)
  })

  it('is not offered on a valuation that names a contact', async () => {
    const user = userEvent.setup()
    install({ contactId: 'c-9', contactLabel: 'Anna Keller' } as Partial<ValuationRead>)
    renderPage()

    await openRowMenu(user)
    await screen.findByRole('menuitem', { name: new RegExp(i18n.t('valuationDetail.actions.markUsed')) })
    expect(screen.queryByRole('menuitem', attachItem())).toBeNull()
  })
})

describe('ValuationsListPage — the row menu (FR-UI-05, KAN-947)', () => {
  it('holds «Öffnen» and the detail\'s «Kontakt öffnen», «Fahrzeug öffnen», then «In neuem Tab öffnen» and «Link kopieren»', async () => {
    const user = userEvent.setup()
    install({ contactId: 'c-9', contactLabel: 'Anna Keller', vehicleId: 'v-1' } as Partial<ValuationRead>)
    renderPage()
    const [menuButton] = await screen.findAllByRole('button', { name: i18n.t('common.rowActionsLabel') })
    const navigate = ['valuationsList.rowActions.open', 'valuationDetail.actions.openContact', 'valuationDetail.actions.openVehicle']
    await expectRowMenuLinks(user, menuButton, navigate.map((key) => i18n.t(key)), '/valuations/val-1')
  })
})
