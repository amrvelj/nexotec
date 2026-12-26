// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeHandler } from '../../../test/fakeBackend'
import type { SalesOfferRead } from '../../../api/types'
import { OfferWorkspacePage } from './OfferWorkspacePage'

// KAN-351 — since KAN-331 the trade-in refuses a VIN that is still malformed
// after normalising (422, loc [body, vin]). The form said only "save failed";
// it now names the VIN rule at the VIN input, in the user's language.

const OFFER = {
  id: 'o1', offerNumber: 'ANG-2026-0001', status: 'draft', contactId: null, contactLabel: null,
  vehicleSource: null, stockItemId: null, vehicleLabel: null, tradeInVehicleId: null, tradeInConfigurationId: null,
  tradeInLabel: null, tradeInVin: null, tradeInValuationId: null, tradeInValue: null, containers: [], version: 4,
} as unknown as SalesOfferRead

const VIN_REFUSED = status(422, {
  error: {
    code: 'unprocessable_entity',
    message: 'Request validation failed.',
    details: { errors: [{ loc: ['body', 'vin'], msg: 'Value error, invalid VIN', type: 'value_error' }] },
  },
})

function install(answer: FakeHandler) {
  return installFakeBackend([
    { method: 'GET', match: /^\/sales\/offers\/o1$/, handler: () => OFFER },
    { method: 'GET', match: /^\/sales\/offers\/o1\/line-items$/, handler: () => ({ items: [] }) },
    { method: 'GET', match: /^\/integrations\/capabilities\//, handler: () => ({ capabilityCode: 'x', granted: false }) },
    { method: 'POST', match: /^\/sales\/offers\/o1\/trade-in$/, handler: answer },
  ])
}

async function saveTradeIn(vin: string) {
  const user = userEvent.setup()
  renderWithProviders(
    <Routes>
      <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
    </Routes>,
    { route: '/sales/offers/o1' },
  )
  await user.click(await screen.findByRole('button', { name: i18n.t('offerWorkspace.tradeIn.add') }))
  await user.type(screen.getByLabelText(i18n.t('offerWorkspace.tradeIn.vinLabel')), vin)
  await user.type(screen.getByLabelText(i18n.t('offerWorkspace.tradeIn.labelLabel')), 'VW Golf')
  await user.click(screen.getByRole('button', { name: i18n.t('common.save') }))
  return user
}

beforeEach(async () => {
  await i18n.changeLanguage('fr')
})
afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('OfferWorkspace — a refused trade-in VIN is named at the VIN input (KAN-351)', () => {
  it('a 422 on vin shows the translated VIN rule, not the generic save error', async () => {
    // KAN-746: since the trade-in takes a chassis number, the body refuses
    // only a value of neither shape — punctuation, say.
    install(() => VIN_REFUSED)
    const user = await saveTradeIn('WVWZZZ1KZAW33133-')

    const vinInput = screen.getByLabelText<HTMLInputElement>(i18n.t('offerWorkspace.tradeIn.vinLabel'))
    expect(await screen.findByText(i18n.t('common.invalidVin'))).toBeInTheDocument()
    expect(vinInput).toHaveAttribute('aria-invalid', 'true')
    expect(vinInput.value).toBe('WVWZZZ1KZAW33133-')
    expect(screen.queryByText(i18n.t('offerWorkspace.tradeIn.saveError'))).toBeNull()
    expect(screen.queryByText('Request validation failed.')).toBeNull()

    // Correcting the VIN clears the message.
    await user.type(vinInput, '{Backspace}')
    await waitFor(() => expect(screen.queryByText(i18n.t('common.invalidVin'))).toBeNull())
  })

  it('any other failure keeps the generic save error', async () => {
    install(() => status(503, { error: { code: 'unavailable', message: 'Service unavailable', details: null } }))
    await saveTradeIn('WVWZZZ1KZAW331338')

    expect(await screen.findByText(i18n.t('offerWorkspace.tradeIn.saveError'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('common.invalidVin'))).toBeNull()
  })
})

describe('OfferWorkspace — a value of chassis-number shape refused without a configuration (KAN-746)', () => {
  // The server's answer for an O typed for a 0 — as for an oldtimer's number
  // when the deal has no configuration carrying it.
  const CHASSIS_REFUSED = status(422, {
    error: {
      code: 'unprocessable_entity',
      message: 'A car with a chassis number instead of a VIN is taken in trade with its configuration.',
      details: { field: 'vin', reason: 'trade_in_chassis_number_requires_configuration' },
    },
  })

  it.each([
    ['a mistyped VIN', 'WVWZZZ1KZAO331338'],
    ['an oldtimer chassis number', '1130101234567'],
  ])('%s: the VIN input says «no valid VIN» first, then the way in for an oldtimer', async (_label, typed) => {
    install(() => CHASSIS_REFUSED)
    await saveTradeIn(typed)

    const vinInput = screen.getByLabelText<HTMLInputElement>(i18n.t('offerWorkspace.tradeIn.vinLabel'))
    expect(await screen.findByText(i18n.t('offerWorkspace.tradeIn.vinOrChassisNeedsConfiguration'))).toBeInTheDocument()
    expect(vinInput).toHaveAttribute('aria-invalid', 'true')
    expect(vinInput.value).toBe(typed)
    expect(screen.queryByText(i18n.t('offerWorkspace.tradeIn.saveError'))).toBeNull()
    expect(screen.queryByText(/taken in trade with its configuration/)).toBeNull()
  })

  it('another refusal with a reason is said in the UI language, not the generic save error', async () => {
    install(() =>
      status(422, {
        error: { code: 'unprocessable_entity', message: 'Valuation names no car.', details: { reason: 'trade_in_valuation_names_no_car' } },
      }),
    )
    await saveTradeIn('WVWZZZ1KZAW331338')

    expect(await screen.findByText(i18n.t('apiRefusal.reasons.trade_in_valuation_names_no_car'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('offerWorkspace.tradeIn.saveError'))).toBeNull()
  })
})

describe('OfferWorkspace — the trade-in sends no contactId (KAN-562)', () => {
  it('the POST body names the car only; the deprecated contactId is not sent', async () => {
    let body: unknown
    install((req) => {
      body = req.body
      return { ...OFFER, tradeInVin: 'WVWZZZ1KZAO331338', tradeInLabel: 'VW Golf', version: 5 }
    })
    await saveTradeIn('WVWZZZ1KZAO331338')

    await waitFor(() => expect(body).toBeDefined())
    // finalOffer: the seller typed none (KAN-1331).
    expect(body).toEqual({ vin: 'WVWZZZ1KZAO331338', plate: null, canton: null, vehicleLabel: 'VW Golf', finalOffer: null })
    expect(body).not.toHaveProperty('contactId')
  })
})

// KAN-847 — UI/UX Specification (Forms): «Speichern» is never held back; an empty trade-in says
// what is missing beside each field and sends nothing.
describe('OfferWorkspace — an empty trade-in says what is missing (KAN-847)', () => {
  it('saving with no VIN and no description names both and sends nothing', async () => {
    const backend = install(() => OFFER)
    const user = userEvent.setup()
    renderWithProviders(
      <Routes>
        <Route path="/sales/offers/:id" element={<OfferWorkspacePage />} />
      </Routes>,
      { route: '/sales/offers/o1' },
    )
    await user.click(await screen.findByRole('button', { name: i18n.t('offerWorkspace.tradeIn.add') }))
    const save = screen.getByRole('button', { name: i18n.t('common.save') })
    expect(save).toBeEnabled()
    await user.click(save)

    expect(await screen.findByText(i18n.t('offerWorkspace.tradeIn.missing.vin'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('offerWorkspace.tradeIn.missing.label'))).toBeInTheDocument()
    expect(backend.calls.filter((call) => call.method === 'POST')).toHaveLength(0)

    await user.type(screen.getByLabelText(i18n.t('offerWorkspace.tradeIn.labelLabel')), 'VW Golf')
    expect(screen.queryByText(i18n.t('offerWorkspace.tradeIn.missing.label'))).toBeNull()
  })
})
