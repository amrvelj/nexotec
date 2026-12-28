// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, unansweredFakeRequests } from '../../../test/fakeBackend'
import type { SalesOfferRead } from '../../../api/types'
import { QueryClient } from '@tanstack/react-query'
import { REQUEST_LIMIT_MS } from '../../../api/requestLimits'
import { OfferGenerateReviewModal } from './OfferGenerateReviewModal'

// KAN-1564 (PRD Sales FR-S-23): «Bestätigen und kopieren» beside «Bestätigen» saves the reviewed
// offer and opens a new draft copied from it. A copy refused after the save leaves the offer saved,
// says so, and offers the copy again (under the same key) or the way to the saved offer.

const OFFER = { id: 'o1', offerNumber: null, status: 'draft', version: 5, costBasis: null, margin: null, discountAmount: null } as unknown as SalesOfferRead
const SAVED = { ...OFFER, offerNumber: 'O-000001', status: 'open', version: 6 } as unknown as SalesOfferRead
const COPY = { ...OFFER, id: 'o2', version: 1 } as unknown as SalesOfferRead

let answerTheCopy = () => {}

function install({ failFirstCopy = false, copyNeverAnswers = false, finalizeTakesMs = 0 } = {}) {
  let copies = 0
  return installFakeBackend([
    { method: 'POST', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ __status: 201, body: { id: 'd1', version: 1, correspondenceLanguage: 'de' } }) },
    { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: () => ({}) },
    { method: 'POST', match: /^\/sales\/offers\/o1\/finalize$/, handler: () => (finalizeTakesMs ? new Promise((resolve) => setTimeout(() => resolve(SAVED), finalizeTakesMs)) : SAVED) },
    {
      method: 'POST',
      match: /^\/sales\/offers\/o1\/copy$/,
      handler: () => {
        copies += 1
        if (copyNeverAnswers) return new Promise((resolve) => (answerTheCopy = () => resolve(status(503, { error: { code: 'unavailable', message: 'late', details: null } }))))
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

  it('closing the dialog after a refused copy leaves to the saved offer, as «Zur Offerte» does', async () => {
    const user = userEvent.setup()
    const onFinalized = vi.fn()
    const onClose = vi.fn()
    install({ failFirstCopy: true })
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={onClose} onFinalized={onFinalized} onCopied={() => {}} />)

    await user.click(await saveAndCopy())
    expect(await screen.findByText(i18n.t('offerWorkspace.generate.copyError'))).toBeInTheDocument()
    await user.keyboard('{Escape}')

    await waitFor(() => expect(onFinalized).toHaveBeenCalledWith(SAVED))
    expect(onClose).not.toHaveBeenCalled()
  })

  it('a copy made puts the saved offer into the page\'s cache as the dialog leaves', async () => {
    const user = userEvent.setup()
    // A cache that keeps what no screen observes, as the page behind the dialog does.
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } })
    install()
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} onCopied={() => {}} />, { queryClient })

    await user.click(await saveAndCopy())

    await waitFor(() => expect(queryClient.getQueryData(['sales-offer', 'o1'])).toEqual(SAVED))
  })

  // The dialog's 30 s (ADR-466) start with the finalize, the client's limit on the copy (KAN-1719) only
  // with the copy: a finalize of 10 s lets the dialog go 10 s before the copy is refused.
  it('a dialog let go while its copy goes unanswered leaves to the saved offer', async () => {
    const onFinalized = vi.fn()
    const onClose = vi.fn()
    install({ copyNeverAnswers: true, finalizeTakesMs: 10_000 })
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={onClose} onFinalized={onFinalized} onCopied={() => {}} />)
      await user.click(await saveAndCopy())
      // ADR-466: the dialog lets go after 30 seconds without an answer.
      await act(() => vi.advanceTimersByTimeAsync(REQUEST_LIMIT_MS))
      // The copy is still asked for: no refusal yet, only the saved offer to leave to.
      expect(screen.queryByText(i18n.t('offerWorkspace.generate.copyError'))).toBeNull()
      expect(unansweredFakeRequests().some((request) => request.includes('/copy'))).toBe(true)
      await user.keyboard('{Escape}')

      await waitFor(() => expect(onFinalized).toHaveBeenCalledWith(SAVED))
      expect(onClose).not.toHaveBeenCalled()
    } finally {
      answerTheCopy()
      vi.useRealTimers()
    }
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
