// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Link, Route, Routes } from 'react-router-dom'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import { contact } from '../../../test/fixtures'
import type { ContactRead, SalesOfferRead } from '../../../api/types'
import { OfferWorkspacePage } from './OfferWorkspacePage'

// KAN-368 (ADR-061) said why a disabled Continue was disabled, on hover. Since ADR-378 (KAN-1208,
// UIR-05 PR 2) «Offerte generieren» sits in the process bar and is never disabled: it is pale
// while something stands in the way, the bar says what in words, and an early press says it
// again as an alert and opens nothing — a do-not-contact buyer, an edit not saved yet, a save
// still in flight.

const offerAt = (version: number, overrides: Partial<SalesOfferRead> = {}): SalesOfferRead => ({
  id: 'o1',
  offerNumber: 'ANG-2026-0327',
  status: 'draft',
  contactId: 'cust-1',
  contactLabel: 'Hans Muster',
  contactLocality: null,
  vehicleSource: 'stock',
  stockItemId: 'st-1',
  vehicleLabel: 'VW Golf 2024',
  manualVehicleCondition: null,
  manualBasePrice: null,
  leasingDownPayment: null,
  leasingTermMonths: null,
  leasingKmPerYear: null,
  basePrice: '30000.00',
  optionsTotal: null,
  listPrice: '30000.00',
  accessoriesTotal: null,
  totalBeforeDiscount: '30000.00',
  discountType: 'amount',
  discountValue: null,
  discountAmount: null,
  grossPrice: '30000.00',
  costBasis: null,
  margin: null,
  vehicleSnapshotFrozenAt: '2026-09-17T00:00:00Z',
  tradeInVehicleId: null,
  tradeInLabel: null,
  tradeInVin: null,
  tradeInValuationId: null,
  tradeInValue: null,
  tradeInPurchasePrice: null,
  payable: null,
  cancelledReason: null,
  copiedFromOfferId: null,
  containers: [
    { id: 'contact', requirement: 'required', status: 'complete' },
    { id: 'vehicle', requirement: 'required', status: 'complete' },
    { id: 'pricing', requirement: 'required', status: 'complete' },
    { id: 'trade_in', requirement: 'optional', status: 'not_started' },
    { id: 'leasing', requirement: 'optional', status: 'not_started' },
  ],
  vehicleCondition: 'new',
  version,
  createdAt: '2026-02-01T00:00:00Z',
  updatedAt: '2026-02-01T00:00:00Z',
  ...overrides,
})

function renderWorkspace() {
  return renderWithProviders(
    <Routes>
      <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
    </Routes>,
    { route: '/sales/offers/o1' },
  )
}

function installBackend(contactOverrides: Partial<ContactRead>, patch: () => unknown = () => offerAt(2)) {
  return installFakeBackend([
    { method: 'PATCH', match: /^\/sales\/offers\/o1$/, handler: patch },
    { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => offerAt(1) },
    { match: /^\/integrations\/capabilities\/packages$/, handler: () => ({ capabilityCode: 'packages', granted: true }) },
    { method: 'GET', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [] }) },
    {
      match: /^\/contacts\/cust-1$/,
      handler: () => contact({ id: 'cust-1', firstName: 'Hans', lastName: 'Muster', ...contactOverrides }),
    },
  ])
}

const MARKER = /MISSING I18N KEY/

const generateButton = () => screen.getByRole('button', { name: i18n.t('offerWorkspace.continue') })

/** Presses the main action early: it must say `words` as an alert and open no review. */
async function pressEarly(words: string) {
  await userEvent.click(generateButton())
  const bar = generateButton().closest('[data-process-bar]') as HTMLElement
  expect(await within(bar).findByRole('alert')).toHaveTextContent(words)
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
}

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('OfferWorkspace — «Offerte generieren» is pale, never disabled, and says why (KAN-368, KAN-1208)', () => {
  it('names a do-not-contact contact, in fr', async () => {
    await i18n.changeLanguage('fr')
    installBackend({ lifecycleStatus: 'do_not_contact' })
    renderWorkspace()

    const words = i18n.t('offerWorkspace.continueDisabled.doNotContact')
    await waitFor(() => expect(generateButton()).toHaveAttribute('data-ready', 'false'))
    expect(generateButton()).toBeEnabled()
    expect(screen.getByText(words)).toBeInTheDocument()
    await pressEarly(words)
    expect(document.body.textContent).not.toMatch(MARKER)
  })

  it('names an unsaved edit, then the save still in flight, in fr', async () => {
    await i18n.changeLanguage('fr')
    let releasePatch: (value: unknown) => void = () => {}
    const backend = installBackend({}, () => new Promise((resolve) => (releasePatch = resolve)))
    renderWorkspace()

    await waitFor(() => expect(generateButton()).toHaveAttribute('data-ready', 'true'))
    const reason = i18n.t('offerWorkspace.continueDisabled.saving')

    // Inside the leasing field's debounce: unsaved.
    fireEvent.change(await screen.findByRole('textbox', { name: i18n.t('offerWorkspace.leasing.termMonths') }), {
      target: { value: '48' },
    })
    expect(generateButton()).toHaveAttribute('data-ready', 'false')
    expect(generateButton()).toBeEnabled()
    await pressEarly(reason)

    // The PATCH is sent and held: a save in flight says the same.
    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')).toHaveLength(1), { timeout: 2000 })
    expect(generateButton()).toHaveAttribute('data-ready', 'false')
    await pressEarly(reason)

    releasePatch(offerAt(2, { leasingTermMonths: 48 }))
    await waitFor(() => expect(generateButton()).toHaveAttribute('data-ready', 'true'))
    expect(screen.queryByText(reason)).not.toBeInTheDocument()
  })
})

describe('OfferWorkspace — the process bar (ADR-378, KAN-1208)', () => {
  it('names a missing part, and an early press takes the focus there', async () => {
    installFakeBackend([
      {
        method: 'GET',
        match: /^\/sales\/offers\/o1$/,
        handler: () =>
          offerAt(1, {
            vehicleSource: null,
            stockItemId: null,
            vehicleLabel: null,
            containers: [
              { id: 'contact', requirement: 'required', status: 'complete' },
              { id: 'vehicle', requirement: 'required', status: 'not_started' },
              { id: 'pricing', requirement: 'required', status: 'not_started' },
            ],
          }),
      },
      { match: /^\/integrations\/capabilities\/packages$/, handler: () => ({ capabilityCode: 'packages', granted: true }) },
      { method: 'GET', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [] }) },
      { match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1', firstName: 'Hans', lastName: 'Muster' }) },
    ])
    renderWorkspace()

    const parts = `${i18n.t('offerContainers.vehicle')}, ${i18n.t('offerContainers.pricing')}`
    await waitFor(() => expect(generateButton()).toHaveAttribute('data-ready', 'false'))
    // Grey «Noch offen» while not ready; «Es fehlt noch», as an alert, once pressed too early.
    // KAN-1260: each part named is a link, so the sentence is read off the bar's element.
    const bar = generateButton().closest('[data-process-bar]') as HTMLElement
    expect(within(bar).getByTestId('offer-open-parts').textContent).toBe(`${i18n.t('offerWorkspace.stillOpen')}: ${parts}`)
    expect(bar.textContent).not.toContain(i18n.t('offerWorkspace.missing'))
    expect(within(bar).queryByRole('alert')).not.toBeInTheDocument()
    await pressEarly(`${i18n.t('offerWorkspace.missing')}: ${parts}`)
    const vehiclePart = document.querySelector('[data-offer-part="vehicle"]') as HTMLElement
    expect(vehiclePart.contains(document.activeElement)).toBe(true)
  })

  it('«Später weitermachen» saves a figure typed just before, then leaves (KAN-288)', async () => {
    const backend = installBackend({})
    renderWithProviders(
      <Routes>
        <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
        <Route path="/sales" element={<div data-testid="sales-list" />} />
      </Routes>,
      { route: '/sales/offers/o1' },
    )

    const discount = await screen.findByRole('textbox', { name: i18n.t('offerWorkspace.pricing.discountValue') })
    fireEvent.change(discount, { target: { value: '1000' } })
    fireEvent.click(screen.getByRole('button', { name: i18n.t('offerWorkspace.continueLater') }))
    // Still here while the figure waits in its debounce; it is sent, then the page leaves.
    expect(screen.queryByTestId('sales-list')).not.toBeInTheDocument()
    expect(await screen.findByTestId('sales-list', {}, { timeout: 3000 })).toBeInTheDocument()
    const patches = backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')
    expect(patches).toHaveLength(1)
    expect(patches[0].body).toMatchObject({ discountValue: '1000' })
  })

  it('«Später weitermachen» does not wait for a figure it will never save: it takes the user there', async () => {
    const backend = installBackend({})
    renderWithProviders(
      <Routes>
        <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
        <Route path="/sales" element={<div data-testid="sales-list" />} />
      </Routes>,
      { route: '/sales/offers/o1' },
    )

    const discount = await screen.findByRole('textbox', { name: i18n.t('offerWorkspace.pricing.discountValue') })
    fireEvent.change(discount, { target: { value: '-500' } })
    const exit = screen.getByRole('button', { name: i18n.t('offerWorkspace.continueLater') })
    // At once, and after the debounce: the page stays, the exit is not left spinning, the field has the focus.
    fireEvent.click(exit)
    expect(discount).toHaveFocus()
    await new Promise((resolve) => setTimeout(resolve, 700))
    fireEvent.click(exit)
    expect(discount).toHaveFocus()
    expect(exit).not.toHaveAttribute('data-loading')
    expect(exit).toBeEnabled()
    // «Offerte generieren» names it too, and goes there.
    await pressEarly(i18n.t('offerWorkspace.continueDisabled.heldFigure'))
    expect(discount).toHaveFocus()
    // Corrected, the figure is saved, and the page does not leave unasked.
    fireEvent.change(discount, { target: { value: '500' } })
    await waitFor(() => expect(backend.callsTo(/^\/sales\/offers\/o1$/, 'PATCH')).toHaveLength(1), { timeout: 2000 })
    await new Promise((resolve) => setTimeout(resolve, 200))
    expect(screen.queryByTestId('sales-list')).not.toBeInTheDocument()
  })

  it('«Später weitermachen» stays on a refused save, and leaves on the next press', async () => {
    installBackend({}, () =>
      status(409, { error: { code: 'conflict', message: 'Version conflict.', details: { reason: 'version_conflict' } } }),
    )
    renderWithProviders(
      <Routes>
        <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
        <Route path="/sales" element={<div data-testid="sales-list" />} />
      </Routes>,
      { route: '/sales/offers/o1' },
    )

    const discount = await screen.findByRole('textbox', { name: i18n.t('offerWorkspace.pricing.discountValue') })
    fireEvent.change(discount, { target: { value: '1000' } })
    const exit = screen.getByRole('button', { name: i18n.t('offerWorkspace.continueLater') })
    fireEvent.click(exit)
    await waitFor(() => expect(exit).toBeEnabled(), { timeout: 3000 })
    expect(screen.queryByTestId('sales-list')).not.toBeInTheDocument()
    fireEvent.click(exit)
    expect(await screen.findByTestId('sales-list')).toBeInTheDocument()
  })

  it('a held leasing figure is the one focused, not another field holding an error', async () => {
    installBackend({})
    renderWorkspace()

    const discount = await screen.findByRole('textbox', { name: i18n.t('offerWorkspace.pricing.discountValue') })
    // Another field above it holds an error of its own (say the trade-in form's missing VIN).
    const otherError = document.createElement('input')
    otherError.setAttribute('aria-invalid', 'true')
    document.querySelector('[data-offer-part="vehicle"]')!.appendChild(otherError)
    const leasing = document.querySelector('[data-offer-part="leasing"]') as HTMLElement
    const downPayment = within(leasing).getAllByRole('textbox')[0]
    fireEvent.change(downPayment, { target: { value: '-1' } })
    await pressEarly(i18n.t('offerWorkspace.continueDisabled.heldFigure'))
    expect(downPayment).toHaveFocus()
    fireEvent.click(screen.getByRole('button', { name: i18n.t('offerWorkspace.continueLater') }))
    expect(downPayment).toHaveFocus()
    // A pricing figure held as well is named first: it comes first on the page.
    fireEvent.change(discount, { target: { value: '-5' } })
    await pressEarly(i18n.t('offerWorkspace.continueDisabled.heldFigure'))
    expect(discount).toHaveFocus()
    otherError.remove()
  })

  it('«Offerte generieren» is the only filled button on the page (ADR-378 (1))', async () => {
    installBackend({})
    renderWorkspace()

    await screen.findByRole('textbox', { name: i18n.t('offerWorkspace.pricing.discountValue') })
    // A Mantine Button without a variant is filled (Mantine's default), and then carries no data-variant.
    const isFilled = (b: HTMLElement) =>
      b.classList.contains('mantine-Button-root') && (b.getAttribute('data-variant') ?? 'filled') === 'filled'
    expect(screen.getAllByRole('button').filter(isFilled)).toEqual([generateButton()])
  })

  it('«Später weitermachen» goes back where the user came from', async () => {
    installBackend({})
    renderWithProviders(
      <Routes>
        <Route path="/contacts/cust-1" element={<Link to="/sales/offers/o1">open the draft</Link>} />
        <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
        <Route path="/sales" element={<div data-testid="sales-list" />} />
      </Routes>,
      { route: '/contacts/cust-1' },
    )

    await userEvent.click(screen.getByRole('link', { name: 'open the draft' }))
    await userEvent.click(await screen.findByRole('button', { name: i18n.t('offerWorkspace.continueLater') }))
    expect(await screen.findByRole('link', { name: 'open the draft' })).toBeInTheDocument()
    expect(screen.queryByTestId('sales-list')).not.toBeInTheDocument()
  })

  it('a do-not-contact buyer does not hide the parts still missing', async () => {
    installFakeBackend([
      {
        method: 'GET',
        match: /^\/sales\/offers\/o1$/,
        handler: () =>
          offerAt(1, {
            containers: [
              { id: 'contact', requirement: 'required', status: 'complete' },
              { id: 'vehicle', requirement: 'required', status: 'complete' },
              { id: 'pricing', requirement: 'required', status: 'in_progress' },
            ],
          }),
      },
      { match: /^\/integrations\/capabilities\/packages$/, handler: () => ({ capabilityCode: 'packages', granted: true }) },
      { method: 'GET', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [] }) },
      { match: /^\/contacts\/cust-1$/, handler: () => contact({ id: 'cust-1', lifecycleStatus: 'do_not_contact' }) },
    ])
    renderWorkspace()

    const dnc = i18n.t('offerWorkspace.continueDisabled.doNotContact')
    // KAN-1260: the open part is a link inside the sentence, so the whole sentence is read off
    // the element holding both halves, in the process bar.
    // (Awaited: until the contact is read the bar names the open part alone.)
    await waitFor(() => {
      const openParts = screen.getByTestId('offer-open-parts')
      expect(openParts.closest('[data-process-bar]')).not.toBeNull()
      expect(openParts.parentElement!.textContent).toBe(`${dnc} ${i18n.t('offerWorkspace.stillOpen')}: ${i18n.t('offerContainers.pricing')}`)
    })
    await pressEarly(`${dnc} ${i18n.t('offerWorkspace.missing')}: ${i18n.t('offerContainers.pricing')}`)
  })

  it('«Später weitermachen» leaves the draft as it is', async () => {
    const backend = installBackend({})
    renderWithProviders(
      <Routes>
        <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
        <Route path="/sales" element={<div data-testid="sales-list" />} />
      </Routes>,
      { route: '/sales/offers/o1' },
    )

    await userEvent.click(await screen.findByRole('button', { name: i18n.t('offerWorkspace.continueLater') }))
    expect(await screen.findByTestId('sales-list')).toBeInTheDocument()
    expect(backend.callsTo(/^\/sales\/offers\/o1/, 'PATCH')).toHaveLength(0)
  })
})
