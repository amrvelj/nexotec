// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import { configurationRead } from '../../vehicle/test/configuratorFixtures'
import { ValuationCreateDialog } from './ValuationCreateDialog'
import { ProviderQuoteCard } from './ProviderQuoteCard'
import { formatCurrencyChf } from '../../../shared/format'
import type { ProviderQuoteRead } from '../../../api/types'

// KAN-552 — «Bewertung von auto-i-dat holen»: the advisor's click asks the
// provider (never the dialog's opening), the stored quote's trade-in price
// becomes «Wert auto-i-dat» with purchase and sale beside it, and the
// valuation is created on the quote. Without the `bewertung` option the
// button is not there; a refusal says «nicht im Vertrag».

const configuration = configurationRead({
  mode: 'record',
  vin: 'ZARFAMBN5L7552001',
  firstRegistrationDate: '2020-03-02',
  mileageKm: 41000,
})

function quoteRead(overrides: Partial<ProviderQuoteRead> = {}): ProviderQuoteRead {
  return {
    id: 'quote-1',
    configurationId: 'cfg-1',
    fzKey: 'FZ100001',
    modelYear: 2020,
    firstRegistration: '2020-03-02',
    mileage: 41000,
    exchangePrice: '18400.00',
    purchasePrice: '17100.00',
    salePrice: '21700.00',
    vehicleExchangePrice: '18100.00',
    optionsExchangePrice: '300.00',
    kilometreCorrectionExchange: '-350.00',
    kilometreExpected: 45000,
    exchangeRangeFrom: '17500.00',
    exchangeRangeTo: '19300.00',
    providerManual: false,
    screenMessages: [{ de: 'Testhinweis', fr: 'Note de test', it: 'Nota di prova', en: 'Test note' }],
    residualTableState: 'present',
    residualTable: [
      { durationMonths: 12, kmPerYear: 10000, totalPercent: '64.4', totalPrice: '18700.00' },
      { durationMonths: 24, kmPerYear: 10000, totalPercent: '58.1', totalPrice: '16800.00' },
      { durationMonths: 12, kmPerYear: 20000, totalPercent: '62.7', totalPrice: '18200.00' },
      { durationMonths: 24, kmPerYear: 20000, totalPercent: '55.6', totalPrice: '16100.00' },
    ],
    providerRequestRef: 'ref-1',
    fetchedAt: '2026-11-09T07:00:00Z',
    ...overrides,
  }
}

function install({ granted = true, quote = (): unknown => ({ __status: 201, body: quoteRead() }) } = {}) {
  return installFakeBackend([
    { method: 'GET', match: /^\/integrations\/capabilities\/valuation$/, handler: () => ({ capabilityCode: 'valuation', granted }) },
    { method: 'POST', match: /^\/valuations\/provider-quotes$/, handler: () => quote() },
    { method: 'POST', match: /^\/valuations$/, handler: () => ({ __status: 201, body: { id: 'val-1' } }) },
  ])
}

async function openDialog() {
  renderWithProviders(<ValuationCreateDialog opened onClose={() => {}} onCreated={() => {}} configuration={configuration} />)
  return screen.findByRole('dialog', { name: i18n.t('valuationCreate.title') })
}

async function submitWithOffer(user: ReturnType<typeof userEvent.setup>, dialog: HTMLElement) {
  const offer = within(dialog).getByLabelText(i18n.t('valuationCreate.finalOffer'), { exact: false })
  await user.type(offer, '17000')
  await user.click(within(dialog).getByRole('button', { name: i18n.t('valuationCreate.submit') }))
}

afterEach(() => cleanup())

describe('ValuationCreateDialog — the auto-i-dat valuation (KAN-552)', () => {
  it('asks the provider only on the click, shows the three prices and creates the valuation on the quote', async () => {
    const user = userEvent.setup()
    const backend = install()
    const dialog = await openDialog()
    const button = await within(dialog).findByRole('button', { name: i18n.t('valuationCreate.quote.fetch') })
    expect(backend.callsTo(/^\/valuations\/provider-quotes$/, 'POST')).toHaveLength(0)

    await user.click(button)

    const card = await within(dialog).findByTestId('provider-quote')
    expect(within(card).getByText(i18n.t('valuationQuote.exchange'))).toBeInTheDocument()
    expect(within(card).getByText(formatCurrencyChf(18400))).toBeInTheDocument()
    expect(within(card).getByText(formatCurrencyChf(17100))).toBeInTheDocument()
    expect(within(card).getByText(formatCurrencyChf(21700))).toBeInTheDocument()
    expect(within(card).getByText('Testhinweis')).toBeInTheDocument()
    expect(within(card).getByRole('table', { name: i18n.t('valuationQuote.residualTitle') })).toBeInTheDocument()
    const [request] = backend.callsTo(/^\/valuations\/provider-quotes$/, 'POST')
    expect(request.body).toEqual({ configurationId: 'cfg-1', firstRegistration: '2020-03-02', mileage: 41000 })
    expect(within(dialog).getByText(i18n.t('valuationSource.auto_i_dat'))).toBeInTheDocument()

    await submitWithOffer(user, dialog)

    await waitFor(() => expect(backend.callsTo(/^\/valuations$/, 'POST')).toHaveLength(1))
    const body = backend.callsTo(/^\/valuations$/, 'POST')[0].body as Record<string, unknown>
    expect(body.providerQuoteId).toBe('quote-1')
    expect(body.providerValue).toBe('18400')
    expect(body).not.toHaveProperty('source')
  })

  it('has no button without the bewertung option', async () => {
    install({ granted: false })
    const dialog = await openDialog()
    expect(await within(dialog).findByText(i18n.t('valuationCreate.noProviderCapability'))).toBeInTheDocument()
    expect(within(dialog).queryByRole('button', { name: i18n.t('valuationCreate.quote.fetch') })).toBeNull()
  })

  it('has no button for a car without a catalogue variant', async () => {
    install()
    renderWithProviders(
      <ValuationCreateDialog
        opened
        onClose={() => {}}
        onCreated={() => {}}
        configuration={{ ...configuration, source: 'manual', catalogueVariantId: null }}
      />,
    )
    const dialog = await screen.findByRole('dialog', { name: i18n.t('valuationCreate.title') })
    await waitFor(() => expect(within(dialog).queryByTestId('provider-quote-section')).toBeNull())
  })

  it('says «nicht im Vertrag» when nothing was sent, «vom Anbieter abgelehnt» on its 403 (KAN-933), «derzeit nicht verfügbar» on an outage', async () => {
    const user = userEvent.setup()
    let answer: [number, string] = [409, 'not_entitled']
    install({
      quote: () => status(answer[0], { error: { code: 'x', message: 'x', details: { reason: answer[1] } } }),
    })
    const dialog = await openDialog()
    await user.click(await within(dialog).findByRole('button', { name: i18n.t('valuationCreate.quote.fetch') }))
    expect(await within(dialog).findByText(i18n.t('valuationCreate.quote.notInContract'))).toBeInTheDocument()

    answer = [409, 'provider_refused']
    await user.click(within(dialog).getByRole('button', { name: i18n.t('valuationCreate.quote.fetch') }))
    const refused = await within(dialog).findByText(i18n.t('valuationCreate.quote.refused'))
    expect(refused).toHaveTextContent(/^Abfrage vom Anbieter abgelehnt/)
    expect(within(dialog).queryByText(i18n.t('valuationCreate.quote.notInContract'))).toBeNull()

    answer = [422, 'provider_unavailable']
    await user.click(within(dialog).getByRole('button', { name: i18n.t('valuationCreate.quote.fetch') }))
    expect(await within(dialog).findByText(i18n.t('valuationCreate.quote.unavailable'))).toBeInTheDocument()
  })

  it('drops a quote once the mileage changes, and the valuation is then manual', async () => {
    const user = userEvent.setup()
    const backend = install()
    const dialog = await openDialog()
    await user.click(await within(dialog).findByRole('button', { name: i18n.t('valuationCreate.quote.fetch') }))
    await within(dialog).findByTestId('provider-quote')

    const mileage = within(dialog).getByLabelText(i18n.t('valuationCreate.mileage'), { exact: false })
    await user.clear(mileage)
    await user.type(mileage, '52000')

    expect(within(dialog).getByText(i18n.t('valuationCreate.quote.stale'))).toBeInTheDocument()
    expect(within(dialog).queryByTestId('provider-quote')).toBeNull()
    await submitWithOffer(user, dialog)
    await waitFor(() => expect(backend.callsTo(/^\/valuations$/, 'POST')).toHaveLength(1))
    const body = backend.callsTo(/^\/valuations$/, 'POST')[0].body as Record<string, unknown>
    expect(body.providerQuoteId).toBeNull()
    // the stale quote's figure is not sent as the advisor's own
    expect(body.providerValue).toBeNull()
  })
})

// KAN-847 — UI/UX Specification (Forms): a button is disabled only while its request is in
// flight. The quote and a deduction say what is missing on their own click and send nothing.
describe('ValuationCreateDialog — the quote and a deduction say what is missing (KAN-847)', () => {
  it('fetching a quote with the mileage cleared names it and asks the provider nothing', async () => {
    const user = userEvent.setup()
    const backend = install()
    const dialog = await openDialog()
    const button = await within(dialog).findByRole('button', { name: i18n.t('valuationCreate.quote.fetch') })
    await user.clear(within(dialog).getByLabelText(i18n.t('valuationCreate.mileage')))

    expect(button).toBeEnabled()
    await user.click(button)

    expect(await within(dialog).findByText(i18n.t('valuationCreate.quote.missing.mileage'))).toBeInTheDocument()
    expect(within(dialog).queryByText(i18n.t('valuationCreate.quote.missing.firstRegistration'))).toBeNull()
    expect(backend.callsTo(/^\/valuations\/provider-quotes$/, 'POST')).toHaveLength(0)
  })

  it('fetching a quote with a first registration that cannot be read asks the provider nothing (KAN-1045)', async () => {
    const user = userEvent.setup()
    const backend = install()
    const dialog = await openDialog()
    const button = await within(dialog).findByRole('button', { name: i18n.t('valuationCreate.quote.fetch') })
    const day = within(dialog).getByLabelText(i18n.t('valuationCreate.firstRegistration'))
    expect(day).toHaveValue('02.03.2020')
    await user.clear(day)
    await user.type(day, '31.02.2020')
    await user.click(button)

    expect(within(dialog).getByText(i18n.t('common.dateInput.invalid'))).toBeInTheDocument()
    expect(day).toHaveFocus()
    expect(backend.callsTo(/^\/valuations\/provider-quotes$/, 'POST')).toHaveLength(0)
  })

  it('adding an empty deduction names label and amount and adds nothing', async () => {
    const user = userEvent.setup()
    install()
    const dialog = await openDialog()
    const add = within(dialog).getByRole('button', { name: i18n.t('valuationCreate.addDeduction') })

    expect(add).toBeEnabled()
    await user.click(add)

    expect(await within(dialog).findByText(i18n.t('valuationCreate.deductionMissing.label'))).toBeInTheDocument()
    expect(within(dialog).getByText(i18n.t('valuationCreate.deductionMissing.amount'))).toBeInTheDocument()
    expect(within(dialog).queryByRole('button', { name: i18n.t('common.remove') })).toBeNull()

    await user.type(within(dialog).getByLabelText(i18n.t('valuationCreate.deductionLabel')), 'Reifen')
    await user.type(within(dialog).getByLabelText(i18n.t('valuationCreate.deductionAmount'), { exact: false }), '400')
    await user.click(add)
    expect(await within(dialog).findByText('Reifen')).toBeInTheDocument()
    expect(within(dialog).queryByText(i18n.t('valuationCreate.deductionMissing.label'))).toBeNull()
  })
})

describe('ProviderQuoteCard (KAN-552)', () => {
  it('lays the residual table out as km per year × months, and says why a table is missing', () => {
    installFakeBackend([])
    const { unmount } = renderWithProviders(<ProviderQuoteCard quote={quoteRead()} />)
    const table = screen.getByRole('table', { name: i18n.t('valuationQuote.residualTitle') })
    expect(within(table).getAllByRole('row')).toHaveLength(3) // header + two km bands
    expect(within(table).getByText(i18n.t('valuationQuote.months', { months: 24 }))).toBeInTheDocument()
    unmount()

    renderWithProviders(<ProviderQuoteCard quote={quoteRead({ residualTableState: 'not_in_contract', residualTable: [] })} />)
    expect(screen.getByText(i18n.t('valuationQuote.residualState.not_in_contract'))).toBeInTheDocument()
    expect(screen.queryByRole('table')).toBeNull()
  })
})

// KAN-1090 — the field takes an odometer's seven digits; auto-i-dat's quote is asked up to its own
// bound only. Above it the quote's bound is said at the field before the provider is asked (never
// refused by the server after the click), and the valuation itself still takes the mileage.
describe('ValuationCreateDialog — the quote has its own mileage bound (KAN-1090)', () => {
  async function typeMileage(user: ReturnType<typeof userEvent.setup>, dialog: HTMLElement, text: string) {
    const mileage = within(dialog).getByLabelText(i18n.t('valuationCreate.mileage'), { exact: false })
    await user.clear(mileage)
    await user.type(mileage, text)
  }

  it("above the quote's bound it names the bound at the field, asks nothing, and the valuation still saves", async () => {
    const user = userEvent.setup()
    const backend = install()
    const dialog = await openDialog()
    const button = await within(dialog).findByRole('button', { name: i18n.t('valuationCreate.quote.fetch') })
    await typeMileage(user, dialog, '2500000')

    await user.click(button)

    expect(
      await within(dialog).findByText(i18n.t('valuationCreate.quote.mileageAboveLimit', { limit: "2'000'000 km" })),
    ).toBeInTheDocument()
    expect(backend.callsTo(/^\/valuations\/provider-quotes$/, 'POST')).toHaveLength(0)

    await submitWithOffer(user, dialog)
    await waitFor(() => expect(backend.callsTo(/^\/valuations$/, 'POST')).toHaveLength(1))
    expect((backend.callsTo(/^\/valuations$/, 'POST')[0].body as Record<string, unknown>).mileage).toBe(2500000)
  })

  it('at the bound the quote is asked', async () => {
    const user = userEvent.setup()
    const backend = install({ quote: () => ({ __status: 201, body: quoteRead({ mileage: 2000000 }) }) })
    const dialog = await openDialog()
    const button = await within(dialog).findByRole('button', { name: i18n.t('valuationCreate.quote.fetch') })
    await typeMileage(user, dialog, '2000000')

    await user.click(button)

    await waitFor(() => expect(backend.callsTo(/^\/valuations\/provider-quotes$/, 'POST')).toHaveLength(1))
    expect(within(dialog).queryByText(i18n.t('valuationCreate.quote.mileageAboveLimit', { limit: "2'000'000 km" }))).toBeNull()
  })
})
