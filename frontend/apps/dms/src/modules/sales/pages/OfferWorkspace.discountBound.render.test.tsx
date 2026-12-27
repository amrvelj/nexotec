// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRoute } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import type { SalesOfferRead } from '../../../api/types'
import { OfferWorkspacePage } from './OfferWorkspacePage'

// KAN-1328 — the discount field took 500 % and CHF 50'500 off a car of CHF 27'900, and the offer
// could be generated at CHF 0.00 with a margin of −CHF 21'850 nobody was told about. A discount is
// at most 100 %, or the price of car and accessories; a larger one stays in the field with the
// reason, and nothing is sent.

const offerAt = (version: number, overrides: Partial<SalesOfferRead> = {}) =>
  ({
    id: 'o1',
    offerNumber: 'O-000029',
    status: 'draft',
    contactId: 'cust-1',
    contactLabel: 'Hans Muster',
    vehicleSource: 'stock',
    stockItemId: 'st-1',
    vehicleLabel: 'VW Golf 2024',
    basePrice: '27900.00',
    listPrice: '27900.00',
    accessoriesTotal: '1200.00',
    totalBeforeDiscount: '29100.00',
    discountType: 'amount',
    discountValue: null,
    discountAmount: '0.00',
    grossPrice: '29100.00',
    costBasis: '21850.00',
    margin: '7250.00',
    vehicleSnapshotFrozenAt: '2026-09-17T00:00:00Z',
    containers: [
      { id: 'contact', requirement: 'required', status: 'complete' },
      { id: 'vehicle', requirement: 'required', status: 'complete' },
      { id: 'pricing', requirement: 'required', status: 'complete' },
      { id: 'trade_in', requirement: 'optional', status: 'not_started' },
    ],
    vehicleCondition: 'new',
    version,
    createdAt: '2026-02-01T00:00:00Z',
    updatedAt: '2026-02-01T00:00:00Z',
    ...overrides,
  }) as unknown as SalesOfferRead

/** `answer` is what the server makes of a PATCH beside the fields sent. */
function backendFor(start: SalesOfferRead, answer: Partial<SalesOfferRead> = {}, first: FakeRoute[] = []) {
  let current = start
  return installFakeBackend([
    ...first,
    {
      method: 'PATCH',
      match: /^\/sales\/offers\/o1$/,
      handler: (req) => {
        current = { ...current, ...(req.body as object), ...answer, version: current.version + 1 }
        return current
      },
    },
    { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => current },
    { match: /^\/integrations\/capabilities\/packages$/, handler: () => ({ capabilityCode: 'packages', granted: true }) },
    { method: 'GET', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [] }) },
    { match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1', firstName: 'Hans', lastName: 'Muster' }) },
  ])
}

function renderWorkspace() {
  return renderWithProviders(
    <Routes>
      <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
    </Routes>,
    { route: '/sales/offers/o1' },
  )
}

const pause = () => new Promise((resolve) => setTimeout(resolve, 800))
const patches = (backend: ReturnType<typeof backendFor>) => backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')
const discountField = () => screen.findByRole('textbox', { name: i18n.t('offerWorkspace.pricing.discountValue') })
const atMost = (max: string) => i18n.t('common.notAbove', { limit: max })
const pickType = async (user: ReturnType<typeof userEvent.setup>, key: string) => {
  await user.click(screen.getByRole('textbox', { name: i18n.t('offerWorkspace.pricing.discountType') }))
  await user.click(await screen.findByRole('option', { name: i18n.t(key) }))
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('OfferWorkspace — a discount above the price is never sent (KAN-1328)', () => {
  it.each([
    ['amount', '50500', "CHF 29'100.00"],
    ['percent', '500', '100 %'],
  ] as const)('%s: %s stays in the field with the most it may be, and holds the offer back', async (discountType, typed, max) => {
    const backend = backendFor(offerAt(1, { discountType }))
    renderWorkspace()

    const field = await discountField()
    fireEvent.change(field, { target: { value: typed } })
    await pause()

    expect(patches(backend)).toHaveLength(0)
    expect(field).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText(atMost(max))).toBeInTheDocument()
    expect(screen.getByRole('button', { name: i18n.t('offerWorkspace.continue') })).toHaveAttribute('data-ready', 'false')
    expect(screen.getByText(i18n.t('offerWorkspace.continueDisabled.heldFigure'))).toBeInTheDocument()

    // Corrected to exactly the price or 100 %, it is saved.
    fireEvent.change(field, { target: { value: discountType === 'amount' ? '29100' : '100' } })
    await waitFor(() => expect(patches(backend)).toHaveLength(1), { timeout: 2000 })
    expect(patches(backend)[0].body).toEqual({ discountType, discountValue: discountType === 'amount' ? '29100' : '100' })
    expect(screen.queryByText(atMost(max))).not.toBeInTheDocument()
  })

  it('«0.» reads 0 in the percent discount once the field is left, and is saved as 0 (KAN-1714)', async () => {
    const user = userEvent.setup()
    const backend = backendFor(offerAt(1, { discountType: 'percent', discountValue: '10.00' }))
    renderWorkspace()

    const field = await discountField()
    await user.clear(field)
    await user.type(field, '0.')
    expect(field).toHaveValue('0. %')
    await user.tab()
    expect(field).toHaveValue('0 %')
    await waitFor(() => expect(patches(backend).at(-1)?.body).toEqual({ discountType: 'percent', discountValue: '0' }), { timeout: 2000 })
    await pause()
    expect(field).toHaveValue('0 %')
    expect(field).not.toHaveAttribute('aria-invalid', 'true')
  })

  it('an amount turned into a percentage it does not fit is held, and goes out with the figure that fits', async () => {
    const user = userEvent.setup()
    const backend = backendFor(offerAt(1, { discountValue: '500.00', discountAmount: '500.00' }))
    renderWorkspace()

    const field = await discountField()
    await pickType(user, 'offerWorkspace.pricing.discountPercent')
    expect(await screen.findByText(atMost('100 %'))).toBeInTheDocument()
    await pause()
    expect(patches(backend)).toHaveLength(0)
    expect(screen.getByRole('button', { name: i18n.t('offerWorkspace.continue') })).toHaveAttribute('data-ready', 'false')

    fireEvent.change(await discountField(), { target: { value: '10' } })
    await waitFor(() => expect(patches(backend)).toHaveLength(1), { timeout: 2000 })
    await pause()
    expect(patches(backend).map((p) => p.body)).toEqual([{ discountType: 'percent', discountValue: '10' }])
    expect(field).toBeDefined()
  })

  it('a held type picked back to the saved one sends nothing', async () => {
    const user = userEvent.setup()
    const backend = backendFor(offerAt(1, { discountValue: '500.00', discountAmount: '500.00' }))
    renderWorkspace()

    await discountField()
    await pickType(user, 'offerWorkspace.pricing.discountPercent')
    await screen.findByText(atMost('100 %'))
    await pickType(user, 'offerWorkspace.pricing.discountAmount')
    await waitFor(() => expect(screen.queryByText(atMost('100 %'))).not.toBeInTheDocument())
    await pause()

    expect(patches(backend)).toHaveLength(0)
    expect(screen.getByRole('button', { name: i18n.t('offerWorkspace.continue') })).toHaveAttribute('data-ready', 'true')
  })

  it('a type the saved figure fits is saved once, at once', async () => {
    const user = userEvent.setup()
    const backend = backendFor(offerAt(1, { discountType: 'percent', discountValue: '10.00' }))
    renderWorkspace()

    await discountField()
    await pickType(user, 'offerWorkspace.pricing.discountAmount')
    await waitFor(() => expect(patches(backend)).toHaveLength(1))
    await pause()
    expect(patches(backend).map((p) => p.body)).toEqual([{ discountType: 'amount', discountValue: '10' }])
  })

  it.each([
    ['a car without a price', { totalBeforeDiscount: '0.00', grossPrice: '0.00' }],
    ['a car not described yet: no price at all', { vehicleLabel: null, vehicleSnapshotFrozenAt: null, basePrice: null, listPrice: null, totalBeforeDiscount: null, discountAmount: null, grossPrice: null }],
  ])('a discount typed before its price is held, and saved once the price takes it in (%s)', async (_case, noPrice) => {
    const backend = backendFor(
      offerAt(1, { vehicleSource: 'manual', stockItemId: null, manualBasePrice: null, margin: null, costBasis: null, ...noPrice }),
      { totalBeforeDiscount: '30000.00' },
    )
    renderWorkspace()

    fireEvent.change(await discountField(), { target: { value: '500' } })
    expect(await screen.findByText(atMost('CHF 0.00'))).toBeInTheDocument()
    await pause()
    expect(patches(backend)).toHaveLength(0)

    fireEvent.change(screen.getByRole('textbox', { name: i18n.t('offerWorkspace.pricing.manualBasePrice') }), { target: { value: '30000' } })
    await waitFor(() => expect(patches(backend)).toHaveLength(2), { timeout: 3000 })
    expect(patches(backend).map((p) => p.body)).toEqual([
      { manualBasePrice: '30000' },
      { discountType: 'amount', discountValue: '500' },
    ])
    expect(screen.queryByText(atMost('CHF 0.00'))).not.toBeInTheDocument()
  })

  it('without a car there is no discount to type: the card says to choose one first', async () => {
    backendFor(offerAt(1, { vehicleSource: null, stockItemId: null, vehicleLabel: null, vehicleSnapshotFrozenAt: null, basePrice: null, listPrice: null, totalBeforeDiscount: null, discountAmount: null, grossPrice: null, margin: null, costBasis: null }))
    renderWorkspace()

    expect(await screen.findByText(i18n.t('offerWorkspace.pricing.emptyHint'))).toBeInTheDocument()
    expect(screen.queryByRole('textbox', { name: i18n.t('offerWorkspace.pricing.discountValue') })).not.toBeInTheDocument()
  })

  it('a saved discount the price has fallen below is marked and holds nothing back', async () => {
    backendFor(offerAt(1, { discountValue: '50500.00', discountAmount: '29100.00', grossPrice: '0.00', margin: '-21850.00' }))
    renderWorkspace()

    expect(await discountField()).toHaveAttribute('aria-invalid', 'true')
    expect(screen.getByText(atMost("CHF 29'100.00"))).toBeInTheDocument()
    expect(screen.getByRole('button', { name: i18n.t('offerWorkspace.continue') })).toHaveAttribute('data-ready', 'true')
  })

  it('a refusal by the server — the price fell meanwhile — is said in French, with the most it may be', async () => {
    await i18n.changeLanguage('fr')
    backendFor(offerAt(1), {}, [
      {
        method: 'PATCH',
        match: /^\/sales\/offers\/o1$/,
        handler: () =>
          status(422, {
            error: {
              code: 'unprocessable_entity',
              message: 'The discount is larger than the price it is taken off.',
              details: { reason: 'discount_exceeds_price', field: 'discountValue', discountType: 'amount', maximum: '18000.00' },
            },
          }),
      },
    ])
    renderWorkspace()

    fireEvent.change(await discountField(), { target: { value: '20000' } })
    expect(
      await screen.findByText(i18n.t('apiRefusal.reasons.discount_exceeds_price', { maximum: "CHF 18'000.00" }), {}, { timeout: 2000 }),
    ).toHaveTextContent(/^La remise dépasse/)
  })
})

describe('OfferWorkspace — what the discount is taken off (KAN-1328)', () => {
  it.each(['de', 'fr', 'it', 'en'])('is said over its two fields (%s)', async (language) => {
    await i18n.changeLanguage(language)
    backendFor(offerAt(1))
    renderWorkspace()

    const group = await screen.findByRole('group', { name: i18n.t('offerWorkspace.pricing.discountScope') })
    expect(within(group).getByRole('textbox', { name: i18n.t('offerWorkspace.pricing.discountType') })).toBeInTheDocument()
    expect(within(group).getByRole('textbox', { name: i18n.t('offerWorkspace.pricing.discountValue') })).toBeInTheDocument()
  })
})

describe('OfferWorkspace — a negative margin is said, never a block (KAN-1328)', () => {
  it('names the discount that turned it negative, without the figure, and the offer stays ready', async () => {
    backendFor(offerAt(1, { discountValue: '10000.00', discountAmount: '10000.00', grossPrice: '19100.00', margin: '-2750.00' }))
    renderWorkspace()

    const notice = await screen.findByTestId('negative-margin')
    expect(notice).toHaveTextContent(i18n.t('offerWorkspace.pricing.marginNegativeByDiscount'))
    // Cost and margin stay behind the closed disclosure (a customer may be reading along).
    expect(notice).not.toHaveTextContent(/\d/)
    expect(screen.getByRole('button', { name: i18n.t('offerWorkspace.continue') })).toHaveAttribute('data-ready', 'true')
  })

  it('names no discount when the car already sells below its cost', async () => {
    backendFor(offerAt(1, { discountValue: '100.00', discountAmount: '100.00', margin: '-2750.00' }))
    renderWorkspace()
    expect(await screen.findByTestId('negative-margin')).toHaveTextContent(i18n.t('offerWorkspace.pricing.marginNegative'))
  })

  it.each([['0.00'], ['7250.00'], [null]])('margin %s: no notice', async (margin) => {
    backendFor(offerAt(1, { margin }))
    renderWorkspace()
    await discountField()
    expect(screen.queryByTestId('negative-margin')).not.toBeInTheDocument()
  })
})
