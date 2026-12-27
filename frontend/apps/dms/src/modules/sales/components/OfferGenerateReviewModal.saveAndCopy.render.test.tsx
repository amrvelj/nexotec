// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, unansweredFakeRequests } from '../../../test/fakeBackend'
import type { SalesOfferRead } from '../../../api/types'
import { QueryClient } from '@tanstack/react-query'
import { OfferGenerateReviewModal } from './OfferGenerateReviewModal'

// KAN-1564 (PRD Sales FR-S-23): «Bestätigen und kopieren» beside «Bestätigen» saves the reviewed
// offer and opens a new draft copied from it. A copy refused after the save leaves the offer saved,
// says so, and offers the copy again (under the same key) or the way to the saved offer.

const OFFER = { id: 'o1', offerNumber: 'O-000001', status: 'draft', version: 5, costBasis: null, margin: null, discountAmount: null } as unknown as SalesOfferRead
const SAVED = { ...OFFER, status: 'open', version: 6 } as unknown as SalesOfferRead
const COPY = { ...OFFER, id: 'o2', offerNumber: 'O-000002', version: 1 } as unknown as SalesOfferRead

function install({ failFirstCopy = false } = {}) {
  let copies = 0
  return installFakeBackend([
    { method: 'POST', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ __status: 201, body: { id: 'd1', version: 1, correspondenceLanguage: 'de' } }) },
    { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: () => ({}) },
    { method: 'POST', match: /^\/sales\/offers\/o1\/finalize$/, handler: () => SAVED },
    {
      method: 'POST',
      match: /^\/sales\/offers\/o1\/copy$/,
      handler: () => {
        copies += 1
        if (failFirstCopy && copies === 1) return status(503, { error: { code: 'unavailable', message: 'Service unavailable', details: null } })
        return { __status: 201, body: COPY }
      },
    },
  ])
}

const saveAndCopy = () => screen.findByRole('button', { name: i18n.t('offerWorkspace.generate.confirmAndCopy') })

afterEach(async () => {
  await waitFor(() => expect(unansweredFakeRequests()).toEqual([]))
  await act(() => new Promise((resolve) => setTimeout(resolve, 0)))
  cleanup()
})

describe('OfferGenerateReviewModal — «Bestätigen und kopieren» (KAN-1564)', () => {
  it('confirms the reviewed version, then copies it and hands the copy on', async () => {
    const user = userEvent.setup()
    const onCopied = vi.fn()
    const onFinalized = vi.fn()
    const backend = install()
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={onFinalized} onCopied={onCopied} />)

    await user.click(await saveAndCopy())

    await waitFor(() => expect(onCopied).toHaveBeenCalledWith(COPY))
    expect(onFinalized).not.toHaveBeenCalled()
    const [finalize] = backend.callsTo(/\/finalize$/, 'POST')
    expect(finalize.headers.get('If-Match')).toBe('5')
    expect(backend.callsTo(/\/copy$/, 'POST')).toHaveLength(1)
  })

  it('a copy refused after the save says the offer is saved; «Erneut kopieren» keeps its key', async () => {
    const user = userEvent.setup()
    const onCopied = vi.fn()
    const backend = install({ failFirstCopy: true })
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} onCopied={onCopied} />)

    await user.click(await saveAndCopy())
    expect(await screen.findByText(i18n.t('offerWorkspace.generate.copyError'))).toBeInTheDocument()
    // Saved once: neither confirm button is offered again.
    expect(screen.queryByRole('button', { name: i18n.t('offerWorkspace.generate.confirm') })).toBeNull()
    await user.click(screen.getByRole('button', { name: i18n.t('offerWorkspace.generate.copyAgain') }))

    await waitFor(() => expect(onCopied).toHaveBeenCalledWith(COPY))
    expect(backend.callsTo(/\/finalize$/, 'POST')).toHaveLength(1)
    const [first, retry] = backend.callsTo(/\/copy$/, 'POST')
    expect(first.headers.get('Idempotency-Key')).toBeTruthy()
    expect(retry.headers.get('Idempotency-Key')).toBe(first.headers.get('Idempotency-Key'))
  })

  it('a refused copy has already put the saved offer on the page behind', async () => {
    const user = userEvent.setup()
    install({ failFirstCopy: true })
    // A cache that keeps what no screen observes, as the workspace behind the dialog does.
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    renderWithProviders(
      <OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} onCopied={() => {}} />,
      { queryClient },
    )

    await user.click(await saveAndCopy())
    expect(await screen.findByText(i18n.t('offerWorkspace.generate.copyError'))).toBeInTheDocument()

    expect(queryClient.getQueryData(['sales-offer', 'o1'])).toEqual(SAVED)
  })

  it('«Zur Offerte» after a refused copy goes to the saved offer', async () => {
    const user = userEvent.setup()
    const onFinalized = vi.fn()
    install({ failFirstCopy: true })
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={onFinalized} onCopied={() => {}} />)

    await user.click(await saveAndCopy())
    await user.click(await screen.findByRole('button', { name: i18n.t('offerWorkspace.generate.toSavedOffer') }))

    expect(onFinalized).toHaveBeenCalledWith(SAVED)
  })

  it('is not offered where the caller cannot open a copy', async () => {
    install()
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} />)

    expect(await screen.findByRole('button', { name: i18n.t('offerWorkspace.generate.confirm') })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: i18n.t('offerWorkspace.generate.confirmAndCopy') })).toBeNull()
  })
})
