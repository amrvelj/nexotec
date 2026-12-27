// @vitest-environment jsdom
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, unansweredFakeRequests } from '../../../test/fakeBackend'
import type { SalesOfferRead } from '../../../api/types'
import { OfferGenerateReviewModal } from './OfferGenerateReviewModal'

// KAN-266 — building the offer document and confirming it each carry an
// Idempotency-Key. A retry after a failure keeps its key: the server
// replays the document it built (no second version) or the finalize it ran
// (no version conflict). "Neu erzeugen" and a fresh opening are new
// submissions.
//
// KAN-1331 — «Offerte generieren» is the click: the dialog builds at once, once
// per opening, and shows the review; «Neu erzeugen» builds again directly.

const OFFER = {
  id: 'o1',
  offerNumber: null, // KAN-1695: a draft takes its number when it is confirmed
  status: 'draft',
  version: 5,
  costBasis: null,
  margin: null,
  discountAmount: null,
} as unknown as SalesOfferRead

const unavailable = () => status(503, { error: { code: 'unavailable', message: 'Service unavailable', details: null } })

function install({ failFirstBuild = false, failFirstFinalize = false } = {}) {
  let builds = 0
  let finalizes = 0
  return installFakeBackend([
    {
      method: 'POST',
      match: /^\/sales\/offers\/o1\/documents$/,
      handler: () => {
        builds += 1
        if (failFirstBuild && builds === 1) return unavailable()
        return { __status: 201, body: { id: `d${builds}`, version: builds, correspondenceLanguage: 'de' } }
      },
    },
    { method: 'GET', match: /^\/sales\/documents\/d\d+\/pdf$/, handler: () => ({}) },
    {
      method: 'POST',
      match: /^\/sales\/offers\/o1\/finalize$/,
      handler: () => {
        finalizes += 1
        if (failFirstFinalize && finalizes === 1) return unavailable()
        return { ...OFFER, status: 'open', version: 6 }
      },
    },
  ])
}

const buildKeys = (backend: ReturnType<typeof install>) =>
  backend.callsTo(/\/documents$/, 'POST').map((call) => call.headers.get('Idempotency-Key'))

/** The previewed document names no number yet. */
const previewTitle = () => i18n.t('salesEnums.entityType.offer')
const retryButton = () => screen.findByRole('button', { name: i18n.t('common.retry') })
const confirmButton = () => screen.findByRole('button', { name: i18n.t('offerWorkspace.generate.confirm') })

// KAN-526 — three tests end as soon as their second build has been SENT
// (the key is on the request), with its answer and the PDF read it starts
// still on the way. An answer landing after the file's jsdom was torn down
// made build()'s state update read `window`, and its catch threw again: an
// unhandled rejection, exit 1 with every test green. So each test lets its
// requests settle before it unmounts, and again after (a request sent on
// unmount): it waits until the fake backend holds none unanswered, then one
// task more, in which the client and build()/confirm() finish on the answer's
// promise chain (this file's handlers answer at once, so that task does most
// of the waiting). The shared cleanup then drains React's queued work
// (src/test/setup.ts).
const answered = async () => {
  await waitFor(() => expect(unansweredFakeRequests()).toEqual([]))
  await act(() => new Promise((resolve) => setTimeout(resolve, 0)))
}
afterEach(async () => {
  await answered()
  cleanup()
  await answered()
})

describe('OfferGenerateReviewModal — one Idempotency-Key per submission (KAN-266)', () => {
  it('a build retried after a failure keeps its key', async () => {
    const user = userEvent.setup()
    const backend = install({ failFirstBuild: true })
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} />)

    expect(await screen.findByText(i18n.t('offerWorkspace.generate.buildError'))).toBeInTheDocument()
    await user.click(await retryButton())
    expect(await confirmButton()).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('offerWorkspace.generate.buildError'))).toBeNull()
    await waitFor(() => expect(buildKeys(backend)).toHaveLength(2))

    const [first, retry] = buildKeys(backend)
    expect(first).toBeTruthy()
    expect(retry).toBe(first)
  })

  it('"Neu erzeugen" after a successful build is a new submission, under a new key', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} />)

    await user.click(await screen.findByRole('button', { name: i18n.t('offerWorkspace.generate.regenerate') }))
    await waitFor(() => expect(buildKeys(backend)).toHaveLength(2))

    const [first, second] = buildKeys(backend)
    expect(first).toBeTruthy()
    expect(second).toBeTruthy()
    expect(second).not.toBe(first)
  })

  it('a build after closing and reopening the modal gets a new key, even after a failure', async () => {
    const user = userEvent.setup()
    const backend = install({ failFirstBuild: true })
    function Host() {
      const [opened, setOpened] = useState(true)
      return (
        <>
          <button type="button" onClick={() => setOpened(true)}>reopen</button>
          <OfferGenerateReviewModal opened={opened} offer={OFFER} onClose={() => setOpened(false)} onFinalized={() => {}} />
        </>
      )
    }
    renderWithProviders(<Host />)

    await screen.findByText(i18n.t('offerWorkspace.generate.buildError'))
    await user.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(screen.getByRole('button', { name: 'reopen' }))
    await waitFor(() => expect(buildKeys(backend)).toHaveLength(2))

    const [first, second] = buildKeys(backend)
    expect(first).toBeTruthy()
    expect(second).toBeTruthy()
    expect(second).not.toBe(first)
  })

  it('a confirm retried after a failure keeps its key, beside its If-Match', async () => {
    const user = userEvent.setup()
    const onFinalized = vi.fn()
    const backend = install({ failFirstFinalize: true })
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={onFinalized} />)

    const confirm = await confirmButton()
    await user.click(confirm)
    expect(await screen.findByText(i18n.t('offerWorkspace.generate.finalizeError'))).toBeInTheDocument()
    await user.click(confirm)
    await waitFor(() => expect(onFinalized).toHaveBeenCalled())

    const [first, retry] = backend.callsTo(/\/finalize$/, 'POST')
    expect(first.headers.get('Idempotency-Key')).toBeTruthy()
    expect(retry.headers.get('Idempotency-Key')).toBe(first.headers.get('Idempotency-Key'))
    expect(retry.headers.get('If-Match')).toBe('5')
  })
})

describe('OfferGenerateReviewModal — straight to the review (KAN-1331)', () => {
  it.each([false, true])('builds once per opening, without a click (StrictMode: %s)', async (strictMode) => {
    const backend = install()
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} />, { strictMode })

    expect(screen.getByText(i18n.t('offerWorkspace.generate.building'))).toBeInTheDocument()
    expect(await confirmButton()).toBeInTheDocument()
    expect(await screen.findByTitle(previewTitle())).toBeInTheDocument()
    // The seller-only panel stands beside the document (ADR-063).
    expect(screen.getByText(i18n.t('offerWorkspace.pricing.internalOnly'))).toBeInTheDocument()
    expect(buildKeys(backend)).toHaveLength(1)
    // Reviewed first: nothing is confirmed by itself.
    expect(backend.callsTo(/\/finalize$/, 'POST')).toHaveLength(0)
  })

  // KAN-946: never on the close button, and never lost to the page behind the dialog.
  it('holds the focus in the dialog: on opening, and after «Neu erzeugen» and «Erneut versuchen»', async () => {
    const user = userEvent.setup()
    let builds = 0
    const held: (() => void)[] = []
    installFakeBackend([
      {
        method: 'POST',
        match: /^\/sales\/offers\/o1\/documents$/,
        handler: async () => {
          builds += 1
          await new Promise<void>((resolve) => held.push(resolve))
          return builds === 2 ? unavailable() : { __status: 201, body: { id: `d${builds}`, version: builds, correspondenceLanguage: 'de' } }
        },
      },
      { method: 'GET', match: /^\/sales\/documents\/d\d+\/pdf$/, handler: () => ({}) },
    ])
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} />)
    const focused = () => document.activeElement as HTMLElement
    const isHeld = () => {
      expect(screen.getByText(i18n.t('offerWorkspace.generate.building'))).toBeInTheDocument()
      expect(focused()).not.toBe(document.body)
      expect(focused()).toContainElement(screen.getByText(i18n.t('offerWorkspace.generate.building')))
      expect(focused()).not.toContainElement(screen.getByRole('button', { name: i18n.t('common.overlay.close') }))
    }

    await waitFor(isHeld)
    await waitFor(() => expect(held).toHaveLength(1))
    held[0]()
    await user.click(await screen.findByRole('button', { name: i18n.t('offerWorkspace.generate.regenerate') }))
    isHeld()
    await waitFor(() => expect(held).toHaveLength(2))
    held[1]()
    await user.click(await retryButton())
    isHeld()
    await waitFor(() => expect(held).toHaveLength(3))
    held[2]()
    expect(await confirmButton()).toBeInTheDocument()
  })

  it('holds the focus in the dialog through a refused «Bestätigen»', async () => {
    const user = userEvent.setup()
    install({ failFirstFinalize: true })
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} />)
    await user.click(await confirmButton())
    const said = await screen.findByText(i18n.t('offerWorkspace.generate.finalizeError'))
    // Not on the button, which gave the focus up while it was loading.
    expect(document.activeElement).not.toBe(document.body)
    expect(document.activeElement).toContainElement(said)
  })

  it('names the discount as the document does, not «Betrag»', async () => {
    install()
    const discounted = { ...OFFER, discountAmount: '500.00' } as SalesOfferRead
    renderWithProviders(<OfferGenerateReviewModal opened offer={discounted} onClose={() => {}} onFinalized={() => {}} />)
    expect(await screen.findByText(/^− CHF\s500\.00$/)).toBeInTheDocument()
    // «Rabatt», as the document says, with what it is taken off (KAN-1328).
    expect(screen.getByText('Rabatt auf Fahrzeug und Zubehör')).toBeInTheDocument()
    expect(screen.queryByText('Betrag')).toBeNull()
  })

  it('builds nothing while it is closed', async () => {
    const backend = install()
    renderWithProviders(<OfferGenerateReviewModal opened={false} offer={OFFER} onClose={() => {}} onFinalized={() => {}} />)
    await answered()
    expect(buildKeys(backend)).toHaveLength(0)
  })

  it('a build answered after the dialog was closed does not show in the next opening', async () => {
    let release: (() => void) | undefined
    let builds = 0
    installFakeBackend([
      {
        method: 'POST',
        match: /^\/sales\/offers\/o1\/documents$/,
        handler: async () => {
          builds += 1
          if (builds > 1) return unavailable()
          await new Promise<void>((resolve) => { release = resolve })
          return { __status: 201, body: { id: 'd1', version: 1, correspondenceLanguage: 'de' } }
        },
      },
      { method: 'GET', match: /^\/sales\/documents\/d\d+\/pdf$/, handler: () => ({}) },
    ])
    const dialog = (opened: boolean) => <OfferGenerateReviewModal opened={opened} offer={OFFER} onClose={() => {}} onFinalized={() => {}} />
    function Host() {
      const [opened, setOpened] = useState(true)
      return (
        <>
          <button type="button" onClick={() => setOpened((now) => !now)}>toggle</button>
          {dialog(opened)}
        </>
      )
    }
    renderWithProviders(<Host />)
    await waitFor(() => expect(release).toBeDefined())
    // The dialog hides the page behind it from assistive technology, not from this test.
    const toggle = screen.getByText('toggle')
    act(() => toggle.click())
    act(() => toggle.click())
    expect(await screen.findByText(i18n.t('offerWorkspace.generate.buildError'))).toBeInTheDocument()

    release?.()
    await answered()

    expect(screen.queryByRole('button', { name: i18n.t('offerWorkspace.generate.confirm') })).toBeNull()
    expect(screen.getByText(i18n.t('offerWorkspace.generate.buildError'))).toBeInTheDocument()
  })
})

// ADR-063: the rendered document is reviewed first. A PDF that could not be read showed a spinner
// for ever, beside a «Bestätigen» that finalised the offer nobody had seen.
describe('OfferGenerateReviewModal — nothing to confirm before the document is seen (KAN-1331)', () => {
  const PREVIEW = previewTitle
  const noConfirm = () => expect(screen.queryByRole('button', { name: i18n.t('offerWorkspace.generate.confirm') })).toBeNull()

  it('a document that cannot be read says so; read again it can be confirmed, without a second build', async () => {
    const user = userEvent.setup()
    let reads = 0
    const backend = installFakeBackend([
      { method: 'POST', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ __status: 201, body: { id: 'd1', version: 1, correspondenceLanguage: 'de' } }) },
      { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: () => ((reads += 1) === 1 ? unavailable() : {}) },
    ])
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} />)

    expect(await screen.findByText(i18n.t('salesDocuments.previewError'))).toBeInTheDocument()
    noConfirm()
    expect(screen.getByRole('button', { name: i18n.t('offerWorkspace.generate.regenerate') })).toBeInTheDocument()

    await user.click(await retryButton())
    expect(await screen.findByTitle(PREVIEW())).toBeInTheDocument()
    expect(await confirmButton()).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('salesDocuments.previewError'))).toBeNull()
    expect(reads).toBe(2)
    expect(buildKeys(backend)).toHaveLength(1)
  })

  it('«Neu erzeugen» after a failed reading reads the new document', async () => {
    const user = userEvent.setup()
    let builds = 0
    const backend = installFakeBackend([
      { method: 'POST', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ __status: 201, body: { id: `d${(builds += 1)}`, version: builds, correspondenceLanguage: 'de' } }) },
      { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: unavailable },
      { method: 'GET', match: /^\/sales\/documents\/d2\/pdf$/, handler: () => ({}) },
    ])
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} />)
    await screen.findByText(i18n.t('salesDocuments.previewError'))
    await user.click(screen.getByRole('button', { name: i18n.t('offerWorkspace.generate.regenerate') }))

    expect(await screen.findByTitle(PREVIEW())).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('salesDocuments.previewError'))).toBeNull()
    expect(buildKeys(backend)).toHaveLength(2)
  })

  it('a document still loading cannot be confirmed yet', async () => {
    let release = () => {}
    const held = new Promise<void>((resolve) => { release = resolve })
    installFakeBackend([
      { method: 'POST', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ __status: 201, body: { id: 'd1', version: 1, correspondenceLanguage: 'de' } }) },
      { method: 'GET', match: /^\/sales\/documents\/d1\/pdf$/, handler: () => held.then(() => ({})) },
    ])
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} />)
    expect(await screen.findByRole('button', { name: i18n.t('offerWorkspace.generate.regenerate') })).toBeInTheDocument()
    noConfirm()
    release()
    expect(await confirmButton()).toBeInTheDocument()
  })
})

describe('OfferGenerateReviewModal — a refusal in the UI language (KAN-437)', () => {
  afterEach(async () => {
    await i18n.changeLanguage('de')
  })

  it('says a refused confirmation by its reason, in Italian, never in the API\'s English text', async () => {
    await i18n.changeLanguage('it')
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'POST', match: /^\/sales\/offers\/o1\/documents$/, handler: () => ({ __status: 201, body: { id: 'd1', version: 1, correspondenceLanguage: 'it' } }) },
      { method: 'GET', match: /^\/sales\/documents\/d\d+\/pdf$/, handler: () => ({}) },
      {
        method: 'POST',
        match: /^\/sales\/offers\/o1\/finalize$/,
        handler: () =>
          status(409, { error: { code: 'conflict', message: 'Offer O-000001 has contract V-000003 — edit the contract.', details: { reason: 'offer_has_contract', contractNumber: 'V-000003' } } }),
      },
    ])
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} />)

    await user.click(await confirmButton())
    expect(await screen.findByText(i18n.t('apiRefusal.reasons.offer_has_contract', { contractNumber: 'V-000003' }))).toBeInTheDocument()
    expect(screen.queryByText(/edit the contract/)).not.toBeInTheDocument()
  })
})

describe('OfferGenerateReviewModal — a negative margin is said before the document exists (KAN-1328)', () => {
  const LOSS = { ...OFFER, costBasis: '21850.00', margin: '-2750.00', discountAmount: '10000.00' } as SalesOfferRead

  // KAN-1331: the dialog builds at once, so it says so while the document is on its way.
  it('stands there while the document is built and in the review, and blocks neither step', async () => {
    const user = userEvent.setup()
    const onFinalized = vi.fn()
    install()
    renderWithProviders(<OfferGenerateReviewModal opened offer={LOSS} onClose={() => {}} onFinalized={onFinalized} />)

    expect(screen.getByText(i18n.t('offerWorkspace.generate.building'))).toBeInTheDocument()
    expect(screen.getByTestId('negative-margin')).toHaveTextContent(i18n.t('offerWorkspace.pricing.marginNegativeByDiscount'))

    const confirm = await confirmButton()
    // Said once, beside the document.
    expect(screen.getByTestId('negative-margin')).toHaveTextContent(i18n.t('offerWorkspace.pricing.marginNegativeByDiscount'))
    expect(screen.getByText(i18n.t('offerWorkspace.pricing.discountScope'))).toBeInTheDocument()
    await user.click(confirm)
    await waitFor(() => expect(onFinalized).toHaveBeenCalled())
  })

  it('is absent when the margin is not known', async () => {
    install()
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={() => {}} onFinalized={() => {}} />)
    await confirmButton()
    expect(screen.queryByTestId('negative-margin')).not.toBeInTheDocument()
  })
})

// ADR-466 — closed while «Bestätigen» was on its way, a refused offer looked as if it had gone out.
describe('OfferGenerateReviewModal — held while it sends (KAN-1700)', () => {
  const cross = () => screen.getByRole('button', { name: i18n.t('common.overlay.close') })
  const leave = () => {
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
    fireEvent.click(cross())
    fireEvent.click(document.querySelector('.mantine-Modal-overlay')!)
  }

  it('is not left while the document is built or the offer is confirmed, and is in between and after', async () => {
    const user = userEvent.setup()
    const answer: (() => void)[] = []
    const onItsWay = () => new Promise<void>((resolve) => void answer.push(resolve))
    installFakeBackend([
      {
        method: 'POST',
        match: /^\/sales\/offers\/o1\/documents$/,
        handler: async () => (await onItsWay(), { __status: 201, body: { id: 'd1', version: 1, correspondenceLanguage: 'de' } }),
      },
      { method: 'GET', match: /^\/sales\/documents\/d\d+\/pdf$/, handler: () => ({}) },
      { method: 'POST', match: /^\/sales\/offers\/o1\/finalize$/, handler: async () => (await onItsWay(), unavailable()) },
    ])
    const onClose = vi.fn()
    renderWithProviders(<OfferGenerateReviewModal opened offer={OFFER} onClose={onClose} onFinalized={() => {}} />)

    await waitFor(() => expect(answer).toHaveLength(1))
    expect(cross()).toBeDisabled()
    leave()
    expect(onClose).not.toHaveBeenCalled()

    answer[0]()
    const confirm = await confirmButton()
    leave()
    expect(onClose).toHaveBeenCalledTimes(3)

    await user.click(confirm)
    await waitFor(() => expect(answer).toHaveLength(2))
    leave()
    expect(onClose).toHaveBeenCalledTimes(3)

    answer[1]()
    expect(await screen.findByText(i18n.t('offerWorkspace.generate.finalizeError'))).toBeInTheDocument()
    leave()
    expect(onClose).toHaveBeenCalledTimes(6)
  })
})
