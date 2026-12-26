// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import type { SalesContractRead } from '../../../api/types'
import { confirmInDialog } from '../test/confirmContract'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-955 (Anto, 11.12.2026): «Vertrag bestätigen» writes the contract's document when it has none
// or its newest one says something else, so the page shows it at once; and (Anto, 15.12.2026) a car
// it would take into stock without brand or model is refused in the user's language, naming which car
// and where to complete it.

const CONTRACT = {
  id: 'k1', contractNumber: 'C-000002', offerNumber: null, status: 'pending', version: 3,
  contactId: 'cust-1', contactLabel: 'Ursula Vogt', vehicleSource: 'manual', vehicleLabel: 'Audi A4',
  grossPrice: '32000.00', tradeInValue: null, payable: null, margin: null, financing: null, signedAt: null,
} as unknown as SalesContractRead

const DOCUMENT = {
  id: 'd1', ownerType: 'contract', ownerId: 'k1', version: 1, correspondenceLanguage: 'de',
  renderedAt: '2026-12-25T10:00:00Z', renderedBy: 'u-1', lastDelivery: null,
}

const SIGNED_DOCUMENT = { ...DOCUMENT, id: 'd2', version: 2, renderedAt: '2026-12-26T10:00:00Z' }

function install(
  confirm: () => unknown,
  { before = [], after = [DOCUMENT], readAgain }: { before?: unknown[]; after?: unknown[]; readAgain?: () => unknown } = {},
) {
  let signed = false
  const list = () => ({ items: signed ? after : before, nextCursor: null })
  return installFakeBackend([
    { method: 'GET', match: /^\/sales\/contracts\/k1$/, handler: () => CONTRACT },
    // `readAgain` stands before a read after the signing: what it gives is the answer, the list otherwise.
    { method: 'GET', match: /^\/sales\/contracts\/k1\/documents$/, handler: async () => (signed && (await readAgain?.())) || list() },
    { method: 'GET', match: /^\/sales\/documents\/d[123]\/pdf$/, handler: () => ({}) },
    { method: 'GET', match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    {
      method: 'GET',
      match: /^\/sales\/contracts\/k1\/handover$/,
      handler: () => ({ contractId: 'k1', deliveryDate: null, deliveryTime: null, deliveryTentative: false, version: 0, updatedAt: null }),
    },
    {
      method: 'POST',
      match: /^\/sales\/contracts\/k1\/confirm$/,
      handler: () => {
        signed = true
        return confirm()
      },
    },
  ])
}

async function confirmContract(first?: (user: ReturnType<typeof userEvent.setup>) => Promise<void>) {
  const user = userEvent.setup()
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
  await first?.(user)
  await user.click(await screen.findByRole('button', { name: i18n.t('contractDetail.actions.confirm') }))
  await confirmInDialog(user)
}

const refusedWith = (details: Record<string, unknown>) => () =>
  status(422, { error: { code: 'unprocessable_entity', message: 'The API says it in English.', details } })

afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('de')
})

describe('ContractDetailPage: the document written at the signing (KAN-955)', () => {
  it('shows the document the confirmation wrote, without a reload', async () => {
    const backend = install(() => ({ ...CONTRACT, status: 'confirmed', version: 4, signedAt: '2026-12-25T10:00:00Z' }))
    await confirmContract()

    await waitFor(() => expect(backend.callsTo(/\/k1\/documents$/, 'GET').length).toBeGreaterThan(1))
    expect((await screen.findAllByText(i18n.t('salesDocuments.version', { version: 1 }))).length).toBeGreaterThan(0)
  })

  // The contract changed after its document was printed (its price, or the delivery day the dialog
  // names): the signing printed it again, and «Senden» sends the version that is shown.
  it('turns from the outdated document to the one that says what was signed', async () => {
    const backend = install(() => ({ ...CONTRACT, status: 'confirmed', version: 4, signedAt: '2026-12-26T10:00:00Z' }), {
      before: [DOCUMENT],
      after: [SIGNED_DOCUMENT, DOCUMENT],
    })
    await confirmContract()

    await waitFor(() => expect(backend.callsTo(/\/documents\/d2\/pdf$/, 'GET').length).toBeGreaterThan(0))
    expect(backend.callsTo(/\/documents\/d1\/pdf$/, 'GET').length).toBeGreaterThan(0)
  })

  it('leaves an older version the user opened open', async () => {
    const backend = install(() => ({ ...CONTRACT, status: 'confirmed', version: 4, signedAt: '2026-12-27T10:00:00Z' }), {
      before: [SIGNED_DOCUMENT, DOCUMENT],
      after: [{ ...SIGNED_DOCUMENT, id: 'd3', version: 3 }, SIGNED_DOCUMENT, DOCUMENT],
    })
    await confirmContract(async (user) => {
      await user.click(await screen.findByRole('button', { name: new RegExp(`^${i18n.t('salesDocuments.version', { version: 1 })}`) }))
      await waitFor(() => expect(backend.callsTo(/\/documents\/d1\/pdf$/, 'GET').length).toBeGreaterThan(0))
    })

    expect(await screen.findByText(i18n.t('salesDocuments.version', { version: 3 }))).toBeInTheDocument()
    expect(backend.callsTo(/\/documents\/d3\/pdf$/, 'GET')).toHaveLength(0)
  })

  // Until the list has been read again, version 1 is all the page knows, and the signing may have
  // replaced it: nothing is sent from a list that is not current.
  describe('«Senden» after the signing', () => {
    const SIGNED = () => ({ ...CONTRACT, status: 'confirmed', version: 4, signedAt: '2026-12-26T10:00:00Z' })
    const versions = { before: [DOCUMENT], after: [SIGNED_DOCUMENT, DOCUMENT] }
    const send = () => screen.findByRole('button', { name: i18n.t('salesDocuments.send.action') })
    const sendable = async () => {
      expect(await send()).toBeEnabled()
    }

    it('waits for the list to be read again', async () => {
      let answer = () => {}
      const answered = new Promise<void>((resolve) => (answer = resolve))
      const backend = install(SIGNED, { ...versions, readAgain: () => answered })
      await confirmContract(sendable)

      await waitFor(() => expect(backend.callsTo(/\/k1\/documents$/, 'GET').length).toBeGreaterThan(1))
      expect(await send()).toBeDisabled()

      answer()
      await waitFor(async () => expect(await send()).toBeEnabled())
      expect(backend.callsTo(/\/documents\/d2\/pdf$/, 'GET').length).toBeGreaterThan(0)
    })

    it('stays off when that read fails, says so, and comes back with the list', async () => {
      let failing = true
      const backend = install(SIGNED, {
        ...versions,
        readAgain: () => (failing ? status(500, { error: { code: 'internal', message: 'The API says it in English.' } }) : null),
      })
      await confirmContract(sendable)

      const said = await screen.findByText(i18n.t('salesDocuments.errors.listFailed'))
      expect(await send()).toBeDisabled()

      failing = false
      await userEvent.click(screen.getByRole('button', { name: i18n.t('common.retry') }))
      await waitFor(async () => expect(await send()).toBeEnabled())
      expect(said).not.toBeInTheDocument()
      expect(backend.callsTo(/\/documents\/d2\/pdf$/, 'GET').length).toBeGreaterThan(0)
    })
  })

  it.each([
    ['configuration_needs_brand_and_model', { fields: ['modelGroupName'] }, 'contractDetail.errors.confirmRefused.vehicleNeedsModel'],
    ['trade_in_needs_brand_and_model', { fields: ['modelGroupName'] }, 'apiRefusal.reasons.trade_in_needs_brand_and_model'],
  ])('a confirmation refused with %s names the car and what to complete', async (reason, details, key) => {
    await i18n.changeLanguage('fr')
    install(refusedWith({ reason, ...details }))
    await confirmContract()

    expect(await screen.findByText(i18n.t(key))).toBeInTheDocument()
    expect(screen.queryByText('The API says it in English.')).not.toBeInTheDocument()
  })

  it('a document that cannot be printed names the placeholder nobody can fill (A-RULE-4)', async () => {
    install(
      refusedWith({ reason: 'standard_text_placeholder_unresolved', placeholders: [{ token: 'user.full_name', problem: 'no_value' }] }),
    )
    await confirmContract()

    expect(await screen.findByText(/user\.full_name/)).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('contractDetail.errors.confirmRefused.generic'))).not.toBeInTheDocument()
  })
})
