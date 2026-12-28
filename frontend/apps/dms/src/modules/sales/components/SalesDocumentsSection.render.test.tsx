// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, readerSession, status } from '../../../test/fakeBackend'
import { SalesDocumentsSection } from './SalesDocumentsSection'

// KAN-266 — "Dokument erzeugen" carries an Idempotency-Key, and every
// generate that succeeds renews it: each click is a new version, a retry of
// a lost one is not.

function install() {
  let versions = 0
  return installFakeBackend([
    { method: 'GET', match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    {
      method: 'POST',
      match: /^\/sales\/contracts\/k1\/documents$/,
      handler: () => {
        versions += 1
        return { __status: 201, body: { id: `d${versions}`, version: versions, correspondenceLanguage: 'de' } }
      },
    },
    { method: 'GET', match: /^\/sales\/documents\/d\d+\/pdf$/, handler: () => ({}) },
  ])
}

afterEach(() => cleanup())

describe('SalesDocumentsSection — one Idempotency-Key per generate (KAN-266)', () => {
  it('two generates in a row are two submissions, each under its own key', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(<SalesDocumentsSection ownerType="contract" ownerId="k1" />)

    const generate = await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') })
    await user.click(generate)
    await waitFor(() => expect(backend.callsTo(/\/documents$/, 'POST')).toHaveLength(1))
    await waitFor(() => expect(generate).toBeEnabled())
    await user.click(generate)
    await waitFor(() => expect(backend.callsTo(/\/documents$/, 'POST')).toHaveLength(2))

    const [first, second] = backend.callsTo(/\/documents$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    expect(first).toBeTruthy()
    expect(second).toBeTruthy()
    expect(second).not.toBe(first)
  })
})

describe('SalesDocumentsSection — a refused contract document says why (KAN-67)', () => {
  it.each([
    ['missing_vehicle', 'salesDocuments.errors.missingVehicle'],
    ['missing_price', 'salesDocuments.errors.missingPrice'],
  ])('a %s 409 renders the localised reason, and no document', async (reason, key) => {
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      {
        method: 'POST',
        match: /^\/sales\/contracts\/k1\/documents$/,
        handler: () => status(409, { error: { code: 'conflict', message: 'Contract C-000001 has no …', details: { reason } } }),
      },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="contract" ownerId="k1" />)

    await user.click(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') }))

    expect(await screen.findByText(i18n.t(key))).toBeInTheDocument()
    // KAN-322 — the dismissable alert names its close button.
    expect(screen.getByRole('button', { name: i18n.t('common.dismiss') })).toBeInTheDocument()
    expect(screen.getByText(i18n.t('salesDocuments.empty'))).toBeInTheDocument()
  })
})

// KAN-273 — fixed in code by KAN-67 (generate's catch); pinned here.
describe('SalesDocumentsSection — a failed generate says so and keeps its key (KAN-273)', () => {
  it('a dropped generate shows the translated message, and the retry reuses the key', async () => {
    const user = userEvent.setup()
    let attempts = 0
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      {
        method: 'POST',
        match: /^\/sales\/offers\/o1\/documents$/,
        handler: () => {
          attempts += 1
          if (attempts === 1) throw new TypeError('Failed to fetch')
          return status(201, { id: 'd1', version: 1, correspondenceLanguage: 'de' })
        },
      },
      { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: () => ({}) },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="offer" ownerId="o1" />)

    const generate = await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') })
    await user.click(generate)
    expect(await screen.findByText(i18n.t('common.noAnswer.write'))).toBeInTheDocument()
    await waitFor(() => expect(generate).toBeEnabled())

    await user.click(generate)
    await waitFor(() => expect(backend.callsTo(/\/documents$/, 'POST')).toHaveLength(2))
    await waitFor(() => expect(screen.queryByText(i18n.t('common.noAnswer.write'))).toBeNull())

    const [failedKey, retryKey] = backend.callsTo(/\/documents$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))
    expect(failedKey).toBeTruthy()
    expect(retryKey).toBe(failedKey)
  })
})

// KAN-495 (Anto, 2026-10-29) — an offer with a live contract prints no new
// document: «Dokument erzeugen» is disabled before the click and says why;
// a contract made after the page loaded is refused in the same words.
describe('SalesDocumentsSection — an offer with a live contract generates no document (KAN-495)', () => {
  it('disables «Dokument erzeugen» and names the contract', async () => {
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="offer" ownerId="o1" liveContractNumber="V-000003" />)

    expect(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') })).toBeDisabled()
    expect(screen.getByText(i18n.t('salesDocuments.liveContract', { contractNumber: 'V-000003' }))).toBeInTheDocument()
    expect(backend.callsTo(/\/documents$/, 'POST')).toHaveLength(0)
  })

  it('an offer without a live contract keeps the action', async () => {
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="offer" ownerId="o1" liveContractNumber={null} />)

    expect(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') })).toBeEnabled()
  })

  it('a 409 offer_has_contract says the same sentence, not the API text', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      {
        method: 'POST',
        match: /^\/sales\/offers\/o1\/documents$/,
        handler: () =>
          status(409, {
            error: {
              code: 'conflict',
              message: 'Offer O-000001 has contract V-000004 — edit the contract.',
              details: { reason: 'offer_has_contract', contractNumber: 'V-000004' },
            },
          }),
      },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="offer" ownerId="o1" />)

    await user.click(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') }))

    expect(await screen.findByText(i18n.t('salesDocuments.liveContract', { contractNumber: 'V-000004' }))).toBeInTheDocument()
    expect(screen.queryByText(/edit the contract/)).not.toBeInTheDocument()
  })
})

describe('SalesDocumentsSection — a cancelled offer generates no document (KAN-1034)', () => {
  it('disables «Dokument erzeugen» and says why, before any click', async () => {
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="offer" ownerId="o1" offerCancelled />)

    expect(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') })).toBeDisabled()
    expect(screen.getByText(i18n.t('salesDocuments.offerCancelled'))).toBeInTheDocument()
    expect(backend.callsTo(/\/documents$/, 'POST')).toHaveLength(0)
  })

  it('a contract document is never blocked by the flag', async () => {
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="contract" ownerId="k1" offerCancelled />)

    expect(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') })).toBeEnabled()
  })

  it('a 409 offer_cancelled (cancelled after the page loaded) says the same sentence, not the API text', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      {
        method: 'POST',
        match: /^\/sales\/offers\/o1\/documents$/,
        handler: () =>
          status(409, {
            error: {
              code: 'conflict',
              message: 'Offer O-000001 is cancelled; no document can be generated from it.',
              details: { reason: 'offer_cancelled', offerNumber: 'O-000001' },
            },
          }),
      },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="offer" ownerId="o1" />)

    await user.click(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') }))

    expect(await screen.findByText(i18n.t('salesDocuments.offerCancelled'))).toBeInTheDocument()
    expect(screen.queryByText(/no document can be generated/)).not.toBeInTheDocument()
  })

  it('KAN-1047: a cancelled contract disables «Dokument erzeugen» with its reason and keeps the earlier versions', async () => {
    const backend = installFakeBackend([
      {
        method: 'GET',
        match: /^\/sales\/contracts\/k1\/documents$/,
        handler: () => ({
          items: [{ id: 'd1', ownerType: 'contract', ownerId: 'k1', version: 1, correspondenceLanguage: 'de', renderedAt: '2026-12-01T10:00:00Z', renderedBy: null, deliveries: [] }],
          nextCursor: null,
        }),
      },
      { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: () => new Blob(['%PDF'], { type: 'application/pdf' }) },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="contract" ownerId="k1" contractCancelled />)

    expect(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') })).toBeDisabled()
    expect(screen.getByText(i18n.t('salesDocuments.contractCancelled'))).toBeInTheDocument()
    // Its row in the list; the preview beside it carries the same name.
    expect(await screen.findByRole('button', { name: new RegExp(i18n.t('salesDocuments.documentNumber', { n: 1 })) })).toBeInTheDocument()
    expect(backend.callsTo(/\/documents$/, 'POST')).toHaveLength(0)
  })

  it('KAN-1047: an offer document is never blocked by the contract flag', async () => {
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="offer" ownerId="o1" contractCancelled />)

    expect(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') })).toBeEnabled()
  })

  it('KAN-1047: a 409 contract_cancelled (cancelled after the page loaded) says the same sentence, not the API text', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      {
        method: 'POST',
        match: /^\/sales\/contracts\/k1\/documents$/,
        handler: () =>
          status(409, {
            error: {
              code: 'conflict',
              message: 'Contract C-000001 is cancelled; no document can be generated from it.',
              details: { reason: 'contract_cancelled', contractNumber: 'C-000001' },
            },
          }),
      },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="contract" ownerId="k1" />)

    await user.click(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') }))

    expect(await screen.findByText(i18n.t('salesDocuments.contractCancelled'))).toBeInTheDocument()
    expect(screen.queryByText(/no document can be generated/)).not.toBeInTheDocument()
  })
})

// KAN-1329 — the print refuses on a legal text for the same reasons as the signing. KAN-955 — a
// contract with such a text is created without its document, and this is where the user learns
// which text it is (A-RULE-4).
describe('SalesDocumentsSection — a contract text that cannot print (KAN-1329)', () => {
  it.each([
    [409, { reason: 'contract_text_missing', slot: 'title_retention' }, {}],
    [409, { reason: 'contract_text_unavailable', slot: 'warranty', code: 'w.12' }, {}],
    [
      422,
      { reason: 'standard_text_placeholder_unresolved', placeholders: [{ token: 'vehicle.make_model', problem: 'unresolved' }] },
      { placeholders: '{{vehicle.make_model}}' },
    ],
    [
      422,
      { reason: 'standard_text_placeholder_unresolved', placeholders: [{ token: 'user.full_name', problem: 'no_value' }] },
      { placeholders: '{{user.full_name}}' },
    ],
  ])('a %s %o says its reason, not the generic sentence', async (code, details, params) => {
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      {
        method: 'POST',
        match: /^\/sales\/contracts\/k1\/documents$/,
        handler: () => status(code, { error: { code: 'conflict', message: 'english', details } }),
      },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="contract" ownerId="k1" />)

    await user.click(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') }))

    expect(await screen.findByText(i18n.t(`apiRefusal.reasons.${details.reason}`, params))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('salesDocuments.errors.generic'))).not.toBeInTheDocument()
  })

  it('disables «Dokument erzeugen» with the reason once the page knows it, on a contract only', async () => {
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/(contracts\/k1|offers\/o1)\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType="contract" ownerId="k1" contractTextsBlocked />)
    expect(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') })).toBeDisabled()
    expect(screen.getByText(i18n.t('contractDetail.terms.confirmBlocked'))).toBeInTheDocument()
    cleanup()

    renderWithProviders(<SalesDocumentsSection ownerType="offer" ownerId="o1" contractTextsBlocked />)
    expect(await screen.findByRole('button', { name: i18n.t('salesDocuments.generate') })).toBeEnabled()
  })
})

// KAN-1841 (Anto, 28.12.2026) — «Senden» asks the deal's own right beside the send dialog's.
describe('SalesDocumentsSection — who may send (KAN-1841)', () => {
  const show = async (ownerType: 'offer' | 'contract', writableCapabilities: string[]) => {
    installFakeBackend([
      readerSession({}, { writableCapabilities }),
      {
        method: 'GET',
        match: /^\/sales\/(offers|contracts)\/x1\/documents$/,
        handler: () => ({ items: [{ id: 'd1', version: 1, correspondenceLanguage: 'de', renderedAt: '2026-12-28T08:00:00Z', lastDelivery: null }], nextCursor: null }),
      },
      { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: () => ({}) },
    ])
    renderWithProviders(<SalesDocumentsSection ownerType={ownerType} ownerId="x1" />)
    await screen.findByRole('button', { name: new RegExp(i18n.t('salesDocuments.documentNumber', { n: 1 })) })
  }
  const send = () => screen.queryByRole('button', { name: i18n.t('salesDocuments.send.action') })

  it.each([
    ['offer', ['contact_send_dialog', 'sales_offers']],
    ['contract', ['contact_send_dialog', 'sales_contracts']],
  ] as const)('offers it on the %s to who may write the deal', async (ownerType, writable) => {
    await show(ownerType, [...writable])
    await waitFor(() => expect(send()).not.toBeNull())
  })

  it.each([
    ['offer', ['contact_send_dialog', 'sales_contracts']],
    ['contract', ['contact_send_dialog', 'sales_offers']],
    ['contract', ['contact_send_dialog', 'parts']],
    ['contract', ['sales_contracts']],
  ] as const)('does not offer it on the %s to who holds only %j', async (ownerType, writable) => {
    await show(ownerType, [...writable])
    expect(send()).toBeNull()
  })
})
