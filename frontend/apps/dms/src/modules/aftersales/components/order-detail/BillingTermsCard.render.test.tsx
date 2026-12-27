// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRoute } from '../../../../test/fakeBackend'
import { beginningsLost, keyByKey } from '../../../../test/keyByKey'
import type { BillingRead, ServiceOrderRead } from '../../../../api/types'
import { ServiceOrderDetailPage } from '../../pages/ServiceOrderDetailPage'
import { ORDER_ID, order } from '../../test/serviceOrderFixtures'

// KAN-1266 (Anto, 24.12.2026): the cost ceiling and the payment terms (KAN-816, decision 74) are changed in
// the order's section «Übersicht», beside the invoice recipient; «Abschluss» only shows them.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

const billing = (overrides: Partial<BillingRead> = {}): BillingRead => ({
  orderId: ORDER_ID, version: 3, readyForBilling: false, stops: [], warnings: [], times: [], stepMinutes: 15, totals: null, costCeiling: '500.00',
  paymentTerms: { code: null, days: 30, source: 'dealership_default', locked: false, contactCode: 'net_60', orderCode: null },
  package: null, packageVersions: [], ...overrides,
})

function renderOverview(read: () => BillingRead, extra: FakeRoute[] = [], shown: () => ServiceOrderRead = () => order(), writable: string[] = ALL_GATED_CAPABILITIES) {
  const backend = installFakeBackend([
    ...extra,
    {
      method: 'GET', match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'dealership-1', firstName: 'Sandra', lastName: 'Keller', email: 'sk@example.ch', phone: null,
          role: 'service_advisor', accessRoles: ['aftersales'], isDealerManager: false, employmentStatus: 'active',
          authIdentityId: 'auth-1', status: 'active', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
        memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: writable,
      }),
    },
    { method: 'GET', match: /\/billing$/, handler: read },
    { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: shown },
    { method: 'GET', match: /\/clocks$/, handler: () => [] },
  ])
  const { queryClient } = renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}?tab=overview` },
  )
  return Object.assign(backend, { queryClient })
}
const ceiling = () => screen.findByTestId('billing-cost-ceiling')
const save = () => screen.getByRole('button', { name: t('serviceOrderBilling.terms.save') })

describe('the cost ceiling and the payment terms in «Übersicht» (KAN-1266)', () => {
  it('KAN-1686: saved right after another change of the order: «Speichern» waits for the newest version, and what is typed stays', async () => {
    let version = 3
    let release: (() => void) | undefined
    const backend = renderOverview(
      (() =>
        version === 3 || release ? billing({ version }) : new Promise((resolve) => (release = () => resolve(billing({ version }))))) as () => BillingRead,
      [{ method: 'PATCH', match: /\/billing-terms$/, handler: () => billing({ version: (version = 5), costCeiling: '800.00' }) }],
      () => order({ version }),
    )
    const user = userEvent.setup()
    const field = await ceiling()
    await user.clear(field)
    await user.type(field, '800')
    version = 4
    act(() => void backend.queryClient.setQueryData(['service-order', ORDER_ID], order({ version })))
    await waitFor(() => expect(save()).toBeDisabled())
    // Enter in the field is no way round it.
    await user.type(field, '{Enter}')
    expect(backend.callsTo(/billing-terms$/, 'PATCH')).toHaveLength(0)

    act(() => release?.())
    await waitFor(() => expect(save()).toBeEnabled())
    await user.click(save())
    await waitFor(() => expect(backend.callsTo(/billing-terms$/, 'PATCH')).toHaveLength(1))
    const [call] = backend.callsTo(/billing-terms$/, 'PATCH')
    expect(call.headers.get('If-Match')).toBe('4')
    expect(call.body).toEqual({ costCeiling: '800.00' })
  })

  it('saves what changed, only that, under If-Match, and reads the order again', async () => {
    let version = 3
    const backend = renderOverview(
      () => billing({ version, costCeiling: version === 3 ? '500.00' : '800.00' }),
      [{ method: 'PATCH', match: /\/billing-terms$/, handler: () => billing({ version: (version = 4), costCeiling: '800.00' }) }],
      () => order({ version }),
    )
    const user = userEvent.setup()
    const field = await ceiling()
    expect(field).toHaveValue('CHF 500.00')
    // Nothing changed: nothing is sent.
    await user.click(save())
    expect(backend.callsTo(/billing-terms$/, 'PATCH')).toHaveLength(0)

    await user.clear(field)
    await user.type(field, '800')
    await user.click(save())
    await waitFor(() => expect(backend.callsTo(/billing-terms$/, 'PATCH')).toHaveLength(1))
    const [call] = backend.callsTo(/billing-terms$/, 'PATCH')
    expect(call.body).toEqual({ costCeiling: '800.00' })
    expect(call.headers.get('If-Match')).toBe('3')
    await waitFor(async () => expect(await ceiling()).toHaveValue('CHF 800.00'))
  })

  it('a typed cost ceiling stays when something else on the page moves the order\'s version, and is sent under the new one', async () => {
    let version = 3
    // The new version's billing shows on screen by the recipient's own terms, which moved too.
    const read = () => billing({ version, paymentTerms: { ...billing().paymentTerms, contactCode: version === 3 ? 'net_60' : 'net_30' } })
    const backend = renderOverview(read, [
      { method: 'POST', match: /\/jobs$/, handler: () => order({ version: (version = 4) }) },
      { method: 'PATCH', match: /\/billing-terms$/, handler: () => billing({ version: (version = 5), costCeiling: '1500.00' }) },
    ], () => order({ version }))
    const user = userEvent.setup()
    const field = await ceiling()
    await user.clear(field)
    await user.type(field, '1500')

    await user.click(screen.getByTestId('jobs-add'))
    await user.type(await screen.findByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.jobs.dialog.name')) }), 'Bremsen{Enter}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(await screen.findByText(t('serviceOrderBilling.terms.fromRecipient', { terms: t('serviceOrderBilling.terms.codes.net_30') }))).toBeInTheDocument()
    expect(await ceiling()).toHaveValue("CHF 1'500.00")
    await user.click(save())
    await waitFor(() => expect(backend.callsTo(/billing-terms$/, 'PATCH')).toHaveLength(1))
    const [call] = backend.callsTo(/billing-terms$/, 'PATCH')
    expect(call.body).toEqual({ costCeiling: '1500.00' })
    expect(call.headers.get('If-Match')).toBe('4')
  })

  it('KAN-1652: typed key by key; a lone «-» is refused and leaves the saved ceiling as it is', async () => {
    const backend = renderOverview(() => billing(), [
      { method: 'PATCH', match: /\/billing-terms$/, handler: () => billing({ version: 4, costCeiling: '0.50' }) },
    ])
    const user = userEvent.setup()
    const field = await ceiling()
    expect(await beginningsLost(user, field, { prefix: 'CHF ' })).toEqual([])
    await user.click(save())
    expect(await screen.findByText(t('common.notYetANumber'))).toBeInTheDocument()
    await waitFor(() => expect(field).toHaveValue('-'))
    expect(field).toHaveFocus()
    // Enter in the field is no way round it.
    await user.keyboard('{Enter}')
    expect(backend.callsTo(/billing-terms$/, 'PATCH')).toHaveLength(0)

    await keyByKey(user, field, '0,5')
    await user.click(save())
    await waitFor(() => expect(backend.callsTo(/billing-terms$/, 'PATCH')).toHaveLength(1))
    expect(backend.callsTo(/billing-terms$/, 'PATCH')[0].body).toEqual({ costCeiling: '0.50' })
  })

  it('an order\'s own terms are sent, and a refusal is said in the card', async () => {
    const backend = renderOverview(() => billing(), [
      {
        method: 'PATCH', match: /\/billing-terms$/,
        handler: () => status(409, { error: { code: 'conflict', message: 'x', details: { reason: 'service_order_frozen' } } }),
      },
    ])
    const user = userEvent.setup()
    await user.click(await screen.findByTestId('billing-payment-terms'))
    await user.click(await screen.findByRole('option', { name: t('serviceOrderBilling.terms.codes.net_10') }))
    await user.click(save())
    await waitFor(() => expect(backend.callsTo(/billing-terms$/, 'PATCH')[0]?.body).toEqual({ paymentTerms: 'net_10' }))
    expect(await screen.findByText(t('apiRefusal.reasons.service_order_frozen'))).toBeInTheDocument()
  })

  it('shows the terms locked under a credit block', async () => {
    renderOverview(() => billing({ paymentTerms: { code: 'on_delivery', days: null, source: 'credit_block', locked: true, contactCode: 'net_30', orderCode: null } }))
    expect(await screen.findByText(t('serviceOrderBilling.terms.locked'))).toBeInTheDocument()
    expect(screen.getByTestId('billing-payment-terms')).toBeDisabled()
  })

  it('a role that may not write reads them without «Speichern»', async () => {
    renderOverview(() => billing(), [], () => order(), [])
    expect(await ceiling()).toBeDisabled()
    expect(screen.queryByRole('button', { name: t('serviceOrderBilling.terms.save') })).not.toBeInTheDocument()
  })
})
