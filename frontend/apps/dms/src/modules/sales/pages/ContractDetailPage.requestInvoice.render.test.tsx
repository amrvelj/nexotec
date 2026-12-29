// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRequest } from '../../../test/fakeBackend'
import type { SalesContractRead } from '../../../api/types'
import { formatCurrencyChf } from '../../../shared/format'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-523 — a confirmed contract's primary action is «Rechnung anfordern»,
// which asks for the plate the car leaves with (or «ohne Kontrollschild»,
// Anto 2026-11-01) and, for a plate on another car of the group, asks before
// moving it (as Vehicle 360 does).

const CONFIRMED = {
  id: 'k1',
  contractNumber: 'C-000001',
  offerNumber: 'O-000001',
  status: 'confirmed',
  version: 4,
  contactId: 'cust-1',
  contactLabel: 'Ursula Vogt',
  vehicleSource: 'stock',
  vehicleLabel: 'Seat Leon',
  grossPrice: '32000.00',
  tradeInValue: null,
  payable: null,
  margin: null,
  financing: null,
  isInvoiceable: true,
  isLegacy: false,
} as unknown as SalesContractRead

const HOLDER = {
  plateId: 'p-old', vehicleId: 'v-old', vehicleNumber: 'F-000002', vin: 'ZAR94000007123456',
  validFrom: '2024-03-01', isInterchangeable: false, version: 2,
}

function install(contract: SalesContractRead, onRequest: (req: FakeRequest) => unknown = () => contract) {
  return installFakeBackend([
    { match: /^\/sales\/contracts\/k1$/, handler: () => contract },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    { method: 'POST', match: /^\/sales\/contracts\/k1\/request-invoice$/, handler: onRequest },
  ])
}

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
}

async function openTheDialog(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole('button', { name: i18n.t('contractDetail.actions.requestInvoice') }))
  return screen.findByRole('dialog')
}

// Its label carries the hint's icon.
const NUMBER = { name: new RegExp(`^${i18n.t('vehicleDetail.plates.number')}`) }

async function typeThePlate(user: ReturnType<typeof userEvent.setup>, dialog: HTMLElement) {
  await user.click(within(dialog).getByRole('radio', { name: i18n.t('contractDetail.requestInvoice.withPlate') }))
  await user.click(within(dialog).getByRole('textbox', { name: i18n.t('vehicleDetail.plates.canton') }))
  await user.click(await screen.findByRole('option', { name: 'ZH' }))
  await user.type(within(dialog).getByRole('textbox', NUMBER), '123456')
}

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('ContractDetailPage › the margin (KAN-1067)', () => {
  it.each([
    // Anto, 2026-12-15: a contract signed before its car was bought shows its margin from the purchase on.
    ['«—» while the car is not bought', null, '—'],
    ['the figure once Stock knows what the car cost', '6050.00', formatCurrencyChf(6050)],
  ])('shows %s', async (_name, margin, shown) => {
    install({ ...CONFIRMED, margin } as SalesContractRead)
    renderPage()

    const label = await screen.findByText(i18n.t('contractDetail.stats.margin'))
    expect(label.parentElement).toHaveTextContent(shown)
  })
})

describe('ContractDetailPage › «Rechnung anfordern» with the plate (KAN-523)', () => {
  it('sends the plate with its canton under If-Match and says it is being recorded', async () => {
    const user = userEvent.setup()
    const backend = install(CONFIRMED)
    renderPage()

    const dialog = await openTheDialog(user)
    const submit = within(dialog).getByRole('button', { name: i18n.t('contractDetail.requestInvoice.submit') })
    // KAN-847: a choice is required (a plate, or «ohne Kontrollschild»); the submit says so.
    await user.click(submit)
    expect(await within(dialog).findByText(i18n.t('contractDetail.requestInvoice.missing.choice'))).toBeInTheDocument()
    expect(backend.callsTo(/\/request-invoice$/, 'POST')).toHaveLength(0)
    await typeThePlate(user, dialog)
    await user.click(submit)

    const [post] = backend.callsTo(/\/request-invoice$/, 'POST')
    expect(post!.body).toEqual({ plate: '123456', canton: 'ZH' })
    expect(post!.headers.get('If-Match')).toBe('4')
    expect(post!.headers.get('Idempotency-Key')).toBeTruthy()
    expect(
      await screen.findByText(i18n.t('contractDetail.requestInvoice.requestedWithPlate', { plate: 'ZH 123456' })),
    ).toBeInTheDocument()
  })

  it('«mit Kontrollschild» without canton and number says both and sends nothing (KAN-847)', async () => {
    const user = userEvent.setup()
    const backend = install(CONFIRMED)
    renderPage()

    const dialog = await openTheDialog(user)
    await user.click(within(dialog).getByRole('radio', { name: i18n.t('contractDetail.requestInvoice.withPlate') }))
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.requestInvoice.submit') }))

    expect(await within(dialog).findByText(i18n.t('contractDetail.requestInvoice.missing.canton'))).toBeInTheDocument()
    expect(within(dialog).getByText(i18n.t('contractDetail.requestInvoice.missing.plate'))).toBeInTheDocument()
    expect(within(dialog).queryByText(i18n.t('contractDetail.requestInvoice.missing.choice'))).toBeNull()
    expect(backend.callsTo(/\/request-invoice$/, 'POST')).toHaveLength(0)
  })

  it('«ohne Kontrollschild» sends no plate', async () => {
    const user = userEvent.setup()
    const backend = install(CONFIRMED)
    renderPage()

    const dialog = await openTheDialog(user)
    await user.click(within(dialog).getByRole('radio', { name: i18n.t('contractDetail.requestInvoice.withoutPlate') }))
    expect(within(dialog).queryByRole('textbox', NUMBER)).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.requestInvoice.submit') }))

    const [post] = backend.callsTo(/\/request-invoice$/, 'POST')
    expect(post!.body ?? null).toBeNull()
    expect(await screen.findByText(i18n.t('contractDetail.requestInvoice.requested'))).toBeInTheDocument()
  })

  it('a plate on another car of the group is named, and the confirmed move is sent with its version', async () => {
    const user = userEvent.setup()
    const backend = install(CONFIRMED, (req) =>
      (req.body as { moveFrom?: unknown }).moveFrom
        ? CONFIRMED
        : status(409, {
            error: {
              code: 'conflict',
              message: 'This plate is current on another vehicle; confirm the move or form a Wechselschild.',
              details: { reason: 'plate_current_on_other_vehicle', holders: [HOLDER] },
            },
          }),
    )
    renderPage()

    const dialog = await openTheDialog(user)
    await typeThePlate(user, dialog)
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.requestInvoice.submit') }))

    expect(
      await within(dialog).findByText(
        i18n.t('vehicleDetail.plates.onOtherVehicle', {
          plate: 'ZH 123456', vehicle: 'F-000002', vin: 'ZAR94000007123456', since: '01.03.2024',
        }),
      ),
    ).toBeInTheDocument()
    // No Wechselschild here: a sold car leaves with its own plate.
    expect(within(dialog).queryByRole('button', { name: i18n.t('vehicleDetail.plates.formWechselschild') })).not.toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.requestInvoice.moveSubmit') }))

    await waitFor(() => expect(backend.callsTo(/\/request-invoice$/, 'POST')).toHaveLength(2))
    expect(backend.callsTo(/\/request-invoice$/, 'POST')[1]!.body).toEqual({
      plate: '123456', canton: 'ZH', moveFrom: [{ plateId: 'p-old', version: 2 }],
    })
  })

  it('a refusal is said in the UI language', async () => {
    const user = userEvent.setup()
    install(CONFIRMED, () =>
      status(422, { error: { code: 'unprocessable', message: 'A Kontrollschild is the canton and one to six digits.', details: { reason: 'plate_invalid' } } }),
    )
    renderPage()

    const dialog = await openTheDialog(user)
    await typeThePlate(user, dialog)
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.requestInvoice.submit') }))

    expect(await within(dialog).findByText(i18n.t('apiRefusal.reasons.plate_invalid'))).toBeInTheDocument()
  })

  it('a plate the other car holds only since that day or later says what to do here', async () => {
    const user = userEvent.setup()
    install(CONFIRMED, () =>
      status(409, { error: { code: 'conflict', message: "The other vehicle's assignment starts on or after this one.", details: { reason: 'plate_move_before_start', holders: [HOLDER] } } }),
    )
    renderPage()

    const dialog = await openTheDialog(user)
    await typeThePlate(user, dialog)
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.requestInvoice.submit') }))

    expect(await within(dialog).findByText(i18n.t('contractDetail.plate.moveBeforeStart'))).toBeInTheDocument()
  })

  it('a car not yet purchased cannot be invoiced, and the action says why', async () => {
    install({ ...CONFIRMED, isInvoiceable: false })
    renderPage()

    const button = await screen.findByRole('button', { name: i18n.t('contractDetail.actions.requestInvoice') })
    expect(button).toBeDisabled()
  })

  // KAN-539 (Anto, 2026-11-03, option A): once per contract — after the
  // request the action stays visible, disabled, and names the day.
  it('a contract whose invoice was already requested cannot request it again, and the action says when', async () => {
    const user = userEvent.setup()
    const { calls } = install({ ...CONFIRMED, invoiceRequestedAt: '2026-11-03T09:15:00Z' } as unknown as SalesContractRead)
    renderPage()

    const button = await screen.findByRole('button', { name: i18n.t('contractDetail.actions.requestInvoice') })
    expect(button).toBeDisabled()
    await user.hover(button.parentElement as HTMLElement)
    expect(
      await screen.findByText(i18n.t('contractDetail.actions.requestInvoiceDisabledAlreadyRequested', { date: '03.11.2026' })),
    ).toBeInTheDocument()
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(0)
  })

  // KAN-1176: the header says the invoice is requested, with the day and who asked —
  // from the contract read, so after a reload too; not only in the greyed button's tooltip.
  it('the header says the invoice is requested, when and by whom', async () => {
    install({
      ...CONFIRMED,
      invoiceRequestedAt: '2026-11-03T09:15:00Z',
      invoiceRequestedBy: 'user-7',
      invoiceRequestedByLabel: 'Maria Verkauf',
    } as unknown as SalesContractRead)
    renderPage()

    expect(
      await screen.findByText(
        i18n.t('contractDetail.invoiceRequested.badgeBy', { date: '03.11.2026', name: 'Maria Verkauf' }),
      ),
    ).toBeInTheDocument()
  })

  it('says the requested invoice in every language', async () => {
    const expected = {
      de: 'Rechnung angefordert am 03.11.2026 von Maria Verkauf',
      fr: 'Facture demandée le 03.11.2026 par Maria Verkauf',
      it: 'Fattura richiesta il 03.11.2026 da Maria Verkauf',
      en: 'Invoice requested on 03.11.2026 by Maria Verkauf',
    }
    for (const [lng, text] of Object.entries(expected)) {
      await i18n.loadLanguages(lng)
      expect(i18n.getFixedT(lng)('contractDetail.invoiceRequested.badgeBy', { date: '03.11.2026', name: 'Maria Verkauf' })).toBe(text)
    }
  })

  it('a contract requested before the requester was kept shows the day alone', async () => {
    install({ ...CONFIRMED, invoiceRequestedAt: '2026-11-03T09:15:00Z' } as unknown as SalesContractRead)
    renderPage()

    expect(await screen.findByText(i18n.t('contractDetail.invoiceRequested.badge', { date: '03.11.2026' }))).toBeInTheDocument()
  })

  it('a contract whose invoice is not requested says nothing of it', async () => {
    install(CONFIRMED)
    renderPage()

    await screen.findByRole('button', { name: i18n.t('contractDetail.actions.requestInvoice') })
    expect(screen.queryByText(/Rechnung angefordert/)).not.toBeInTheDocument()
  })

  it('a second request refused by the server is said in the UI language with its day', async () => {
    const user = userEvent.setup()
    install(CONFIRMED, () =>
      status(409, {
        error: {
          code: 'conflict',
          message: 'Invoicing of contract C-000001 was already requested on 2026-11-03T09:15:00+00:00.',
          details: { reason: 'invoice_already_requested', invoiceRequestedAt: '2026-11-03T09:15:00+00:00' },
        },
      }),
    )
    renderPage()
    const dialog = await openTheDialog(user)
    await user.click(within(dialog).getByRole('radio', { name: i18n.t('contractDetail.requestInvoice.withoutPlate') }))
    await user.click(within(dialog).getByRole('button', { name: i18n.t('contractDetail.requestInvoice.submit') }))

    expect(
      await within(dialog).findByText(i18n.t('apiRefusal.reasons.invoice_already_requested', { date: '03.11.2026' })),
    ).toBeInTheDocument()
  })

  it('a pending contract keeps «Vertrag bestätigen» as its primary action', async () => {
    install({ ...CONFIRMED, status: 'pending' } as unknown as SalesContractRead)
    renderPage()

    expect(await screen.findByRole('button', { name: i18n.t('contractDetail.actions.confirm') })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('contractDetail.actions.requestInvoice') })).not.toBeInTheDocument()
  })
})
