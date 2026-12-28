// @vitest-environment jsdom
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import en from '../../../../i18n/locales/en'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../../test/fakeBackend'
import { contact, email, phone } from '../../../../test/fixtures'
import { MergeContactModal } from './MergeContactModal'

// KAN-268 — the merge dialog was English in every UI language, and it is the
// one irreversible contact action: its warning is the text the user must
// understand. KAN-266 — the merge POST carries If-Match and one
// Idempotency-Key per submission: a retry after a failure reuses it, a new
// opening of the dialog gets its own.

const MARKER = /⚠ MISSING I18N KEY/

const DUPLICATE = contact({ id: 'dup-1', contactNumber: 'K-000001', firstName: 'Hans', lastName: 'Muster', version: 4 })
const SURVIVOR = contact({ id: 'surv-1', contactNumber: 'K-000002', firstName: 'Hans', lastName: 'Mustermann' })

// Every English string the dialog shows — its own, and the labels of the
// contact-type and lifecycle badges it renders — none may show in another
// language.
const ENGLISH_PHRASES = [
  ...Object.entries(en.contactDetail.merge)
    .filter(([key]) => key !== 'intro')
    .flatMap(([, value]) => (typeof value === 'string' ? [value] : Object.values(value))),
  en.contactEnums.contactType.individual,
  en.contactEnums.lifecycleStatus.active,
]
const ENGLISH_INTRO = /should be merged into/

function install({ failFirstMerge = false } = {}) {
  let merges = 0
  return installFakeBackend([
    { method: 'GET', match: /^\/contacts$/, handler: () => ({ items: [DUPLICATE, SURVIVOR], nextCursor: null }) },
    { method: 'GET', match: /^\/contacts\/surv-1\/phones$/, handler: () => ({ items: [phone({ contactId: 'surv-1', value: '+41791112233' })] }) },
    { method: 'GET', match: /^\/contacts\/surv-1\/emails$/, handler: () => ({ items: [email({ contactId: 'surv-1', value: 'hans@example.ch' })] }) },
    {
      method: 'POST',
      match: /^\/contacts\/dup-1\/merge$/,
      handler: () => {
        merges += 1
        // A gateway timeout: an HTML body, not the API's error envelope (KAN-271).
        if (failFirstMerge && merges === 1) {
          return new Response('<html><body>504 Gateway Time-out</body></html>', { status: 504, headers: { 'content-type': 'text/html' } })
        }
        return status(200, { ...DUPLICATE, lifecycleStatus: 'merged' })
      },
    },
  ])
}

function renderModal(props: { onMerged?: (id: string) => void; onClose?: () => void } = {}) {
  const onMerged = props.onMerged ?? (() => {})
  const onClose = props.onClose ?? (() => {})
  let setOpenedState: (opened: boolean) => void = () => {}
  function Harness() {
    const [opened, setOpened] = useState(true)
    setOpenedState = setOpened
    return <MergeContactModal opened={opened} onClose={onClose} contact={DUPLICATE} phones={[]} emails={[]} onMerged={onMerged} />
  }
  const result = renderWithProviders(<Harness />)
  return { ...result, setOpened: (opened: boolean) => act(() => setOpenedState(opened)) }
}

async function pickSurvivor(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByPlaceholderText(i18n.t('contactDetail.merge.searchPlaceholder')), 'Muster')
  await user.click(await screen.findByText('Hans Mustermann'))
  await screen.findByText(i18n.t('contactDetail.merge.irreversibleTitle'))
}

async function confirmAndSubmit(user: ReturnType<typeof userEvent.setup>) {
  const checkbox = screen.getByLabelText(i18n.t('contactDetail.merge.confirm'))
  if (!(checkbox as HTMLInputElement).checked) await user.click(checkbox)
  await user.click(screen.getByRole('button', { name: i18n.t('contactDetail.merge.submit') }))
}

const mergeCalls = (backend: ReturnType<typeof install>) => backend.callsTo(/^\/contacts\/dup-1\/merge$/, 'POST')

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('MergeContactModal — every string is translated (KAN-268)', () => {
  for (const lng of ['fr', 'it', 'de'] as const) {
    it(`renders both steps in ${lng} with no English and no missing-key marker`, async () => {
      await i18n.changeLanguage(lng)
      const user = userEvent.setup()
      install()
      renderModal()

      const dialog = await screen.findByRole('dialog')
      expect(screen.getByText(i18n.t('contactDetail.merge.title'))).toBeInTheDocument()
      expect(dialog.textContent).toContain('Hans Muster')
      expect(dialog.textContent).not.toMatch(ENGLISH_INTRO)

      // Step 1: the search result rows, lifecycle badge included.
      await user.type(screen.getByPlaceholderText(i18n.t('contactDetail.merge.searchPlaceholder')), 'Muster')
      await screen.findByText('Hans Mustermann')
      expect(screen.getByText(i18n.t('contactEnums.lifecycleStatus.active'))).toBeInTheDocument()
      const searchText = screen.getByRole('dialog').textContent ?? ''
      for (const phrase of ENGLISH_PHRASES) {
        expect(searchText.includes(phrase), `"${phrase}" leaked on the search step in ${lng}`).toBe(false)
      }

      await user.click(screen.getByText('Hans Mustermann'))
      await screen.findByText(i18n.t('contactDetail.merge.irreversibleTitle'))
      expect(screen.getByText(i18n.t('contactDetail.merge.duplicateColumn'))).toBeInTheDocument()
      expect(screen.getByText(i18n.t('contactDetail.merge.survivorColumn'))).toBeInTheDocument()
      expect(screen.getByText(i18n.t('contactDetail.merge.irreversibleBody'))).toBeInTheDocument()
      expect(screen.getByRole('button', { name: i18n.t('contactDetail.merge.submit') })).toBeInTheDocument()
      expect(screen.getAllByText(i18n.t('contactEnums.contactType.individual'))).toHaveLength(2)
      expect(screen.getAllByText(i18n.t('contactEnums.lifecycleStatus.active'))).toHaveLength(2)

      const text = screen.getByRole('dialog').textContent ?? ''
      expect(text).not.toMatch(MARKER)
      for (const phrase of ENGLISH_PHRASES) {
        expect(text.includes(phrase), `"${phrase}" leaked in ${lng}`).toBe(false)
      }
    })
  }

  it('shows the translated empty state when the search finds no other contact', async () => {
    await i18n.changeLanguage('fr')
    const user = userEvent.setup()
    installFakeBackend([{ method: 'GET', match: /^\/contacts$/, handler: () => ({ items: [DUPLICATE], nextCursor: null }) }])
    renderModal()

    await user.type(screen.getByPlaceholderText(i18n.t('contactDetail.merge.searchPlaceholder')), 'Muster')
    expect(await screen.findByText(i18n.t('contactDetail.merge.noMatches'))).toBeInTheDocument()
    expect(screen.queryByText(en.contactDetail.merge.noMatches)).toBeNull()
  })
})

describe('MergeContactModal — the intro names the duplicate verbatim', () => {
  it('renders a name that looks like markup as text', async () => {
    installFakeBackend([])
    const odd = contact({ ...DUPLICATE, contactType: 'business', companyName: 'Garage <strong>Alpha</strong> & Söhne AG' })
    renderWithProviders(<MergeContactModal opened onClose={() => {}} contact={odd} phones={[]} emails={[]} onMerged={() => {}} />)

    const name = await screen.findByText('Garage <strong>Alpha</strong> & Söhne AG')
    expect(name.tagName).toBe('STRONG')
  })
})

describe('MergeContactModal — the merge POST (KAN-266, KAN-271)', () => {
  it('sends If-Match and an Idempotency-Key, and names the survivor', async () => {
    const user = userEvent.setup()
    const onMerged = vi.fn()
    const backend = install()
    renderModal({ onMerged })

    await pickSurvivor(user)
    await confirmAndSubmit(user)

    await waitFor(() => expect(onMerged).toHaveBeenCalledWith('surv-1'))
    const [call] = mergeCalls(backend)
    expect(call.body).toEqual({ duplicateOfContactId: 'surv-1' })
    expect(call.headers.get('If-Match')).toBe('4')
    expect(call.headers.get('Idempotency-Key')).toBeTruthy()
  })

  it('a gateway timeout shows a translated message in fr, and the retry reuses the key', async () => {
    await i18n.changeLanguage('fr')
    const user = userEvent.setup()
    const onMerged = vi.fn()
    const backend = install({ failFirstMerge: true })
    renderModal({ onMerged })

    await pickSurvivor(user)
    await confirmAndSubmit(user)

    expect(await screen.findByText(i18n.t('common.requestFailed'))).toBeInTheDocument()
    expect(screen.queryByText(en.common.requestFailed)).toBeNull()
    expect(screen.queryByText('Something went wrong.')).toBeNull()
    expect(onMerged).not.toHaveBeenCalled()

    await confirmAndSubmit(user)
    await waitFor(() => expect(onMerged).toHaveBeenCalledWith('surv-1'))

    const [first, retry] = mergeCalls(backend)
    expect(first.headers.get('Idempotency-Key')).toBeTruthy()
    expect(retry.headers.get('Idempotency-Key')).toBe(first.headers.get('Idempotency-Key'))
  })

  it('a dropped connection (no response at all) says in the UI language that the merge may be done (KAN-1719)', async () => {
    await i18n.changeLanguage('it')
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: /^\/contacts$/, handler: () => ({ items: [DUPLICATE, SURVIVOR], nextCursor: null }) },
      { method: 'GET', match: /^\/contacts\/surv-1\/(phones|emails)$/, handler: () => ({ items: [] }) },
      {
        method: 'POST',
        match: /^\/contacts\/dup-1\/merge$/,
        handler: () => {
          throw new TypeError('Failed to fetch')
        },
      },
    ])
    renderModal()

    await pickSurvivor(user)
    await confirmAndSubmit(user)
    expect(await screen.findByText(i18n.t('common.noAnswer.write'))).toBeInTheDocument()
    expect(i18n.t('common.noAnswer.write')).not.toBe(en.common.noAnswer.write)
  })

  it('opening the dialog again is a new submission under a new key', async () => {
    const user = userEvent.setup()
    const backend = install({ failFirstMerge: true })
    const { setOpened } = renderModal()

    await pickSurvivor(user)
    await confirmAndSubmit(user)
    await screen.findByText(i18n.t('common.requestFailed'))

    setOpened(false)
    // Let the search's 300 ms debounce settle on the cleared query, as it
    // does for a user who closes the dialog and comes back to it.
    await act(() => new Promise((resolve) => setTimeout(resolve, 400)))
    setOpened(true)
    await pickSurvivor(user)
    await confirmAndSubmit(user)
    await waitFor(() => expect(mergeCalls(backend)).toHaveLength(2))

    const [first, second] = mergeCalls(backend)
    expect(second.headers.get('Idempotency-Key')).toBeTruthy()
    expect(second.headers.get('Idempotency-Key')).not.toBe(first.headers.get('Idempotency-Key'))
  })
})

// KAN-299 — the compare columns are the user's last check before an
// irreversible merge: a failed survivor contact load is said, and never
// leaves a previously picked survivor's phone and email beside the new one.
// A failed search is an error, never "No matches".
describe('MergeContactModal — failed loads are said, never mixed up (KAN-299)', () => {
  const OTHER = contact({ id: 'surv-2', contactNumber: 'K-000003', firstName: 'Hans', lastName: 'Musterli' })
  const unavailable = () => status(503, { error: { code: 'unavailable', message: 'Service unavailable', details: null } })

  it('picking B after A, when B\'s phones fail to load, shows the error and none of A\'s contacts', async () => {
    await i18n.changeLanguage('fr')
    const user = userEvent.setup()
    installFakeBackend([
      { method: 'GET', match: /^\/contacts$/, handler: () => ({ items: [DUPLICATE, SURVIVOR, OTHER], nextCursor: null }) },
      { method: 'GET', match: /^\/contacts\/surv-1\/phones$/, handler: () => ({ items: [phone({ contactId: 'surv-1', value: '+41791112233' })] }) },
      { method: 'GET', match: /^\/contacts\/surv-1\/emails$/, handler: () => ({ items: [email({ contactId: 'surv-1', value: 'hans@example.ch' })] }) },
      { method: 'GET', match: /^\/contacts\/surv-2\/phones$/, handler: unavailable },
      { method: 'GET', match: /^\/contacts\/surv-2\/emails$/, handler: () => ({ items: [] }) },
    ])
    renderModal()

    await pickSurvivor(user)
    expect(await screen.findByText('+41791112233')).toBeInTheDocument()

    await user.click(screen.getByText(i18n.t('contactDetail.merge.chooseDifferent')))
    await user.click(await screen.findByText('Hans Musterli'))

    expect(await screen.findByText(i18n.t('contactDetail.merge.survivorContactsFailed'))).toBeInTheDocument()
    expect(screen.queryByText('+41791112233')).toBeNull()
    expect(screen.queryByText('hans@example.ch')).toBeNull()
    expect(screen.getByRole('dialog').textContent).not.toMatch(MARKER)

    // The merge is irreversible: it waits until the survivor's contacts can
    // be compared, even once the user has ticked the confirmation. KAN-847: the
    // submit says so and sends nothing, rather than being greyed out.
    await user.click(screen.getByLabelText(i18n.t('contactDetail.merge.confirm')))
    const submit = screen.getByRole('button', { name: i18n.t('contactDetail.merge.submit') })
    expect(submit).toBeEnabled()
    await user.click(submit)
    expect(await screen.findByText(i18n.t('contactDetail.merge.missing.contactsFailed'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('contactDetail.merge.missing.confirm'))).toBeNull()
  })

  it('a failed search says so instead of "No matches"', async () => {
    const user = userEvent.setup()
    installFakeBackend([{ method: 'GET', match: /^\/contacts$/, handler: unavailable }])
    renderModal()

    await user.type(screen.getByPlaceholderText(i18n.t('contactDetail.merge.searchPlaceholder')), 'Muster')

    expect(await screen.findByText(i18n.t('contactDetail.merge.searchFailed'))).toBeInTheDocument()
    expect(screen.queryByText(i18n.t('contactDetail.merge.noMatches'))).toBeNull()
  })
})

// KAN-366 — a refused merge is said in the user's language, keyed by the
// 409's `details.reason`; the API's English message is never shown.
// KAN-847 (Anto, 28.11.2026, option 1) — the confirmation tick is said on submit, never a greyed
// button: merging without it names the tick and sends nothing.
describe('MergeContactModal — an unticked confirmation is said on submit (KAN-847)', () => {
  it('merging without the tick says so and sends nothing; ticked, it merges', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderModal()
    await pickSurvivor(user)
    await screen.findByText('+41791112233')

    const submit = screen.getByRole('button', { name: i18n.t('contactDetail.merge.submit') })
    expect(submit).toBeEnabled()
    await user.click(submit)

    expect(await screen.findByText(i18n.t('contactDetail.merge.missing.confirm'))).toBeInTheDocument()
    expect(mergeCalls(backend)).toHaveLength(0)

    await confirmAndSubmit(user)
    await waitFor(() => expect(mergeCalls(backend)).toHaveLength(1))
  })
})

describe('MergeContactModal — a refused merge is translated (KAN-366)', () => {
  function installRefusal(httpStatus: number, message: string, details: Record<string, unknown> | null) {
    return installFakeBackend([
      { method: 'GET', match: /^\/contacts$/, handler: () => ({ items: [DUPLICATE, SURVIVOR], nextCursor: null }) },
      { method: 'GET', match: /^\/contacts\/surv-1\/(phones|emails)$/, handler: () => ({ items: [] }) },
      {
        method: 'POST',
        match: /^\/contacts\/dup-1\/merge$/,
        handler: () => status(httpStatus, { error: { code: 'conflict', message, details } }),
      },
    ])
  }

  const cases = [
    {
      name: 'merge_vehicle_party_busy',
      httpStatus: 409,
      message: 'A vehicle of this contact is being changed right now; send the merge again.',
      details: { reason: 'merge_vehicle_party_busy', vehicleId: 'v-1', role: 'owner' },
      key: 'apiRefusal.reasons.merge_vehicle_party_busy',
    },
    {
      name: 'merge_target_merged',
      httpStatus: 409,
      message: 'Cannot merge into a contact that has itself been merged.',
      details: { reason: 'merge_target_merged', duplicateOfContactId: 'surv-1' },
      key: 'apiRefusal.reasons.merge_target_merged',
    },
    {
      name: 'a stale If-Match version',
      httpStatus: 409,
      message: 'Contact has been modified.',
      details: { currentVersion: 5, ifMatchVersion: 4 },
      key: 'contactDetail.mergeRefused.staleVersion',
    },
    {
      name: 'an unknown refusal',
      httpStatus: 409,
      message: 'Something the dialog does not know.',
      details: { reason: 'not_a_known_reason' },
      key: 'contactDetail.merge.error',
    },
  ]

  for (const c of cases) {
    it(`shows ${c.name} in fr, never the API's English message`, async () => {
      await i18n.changeLanguage('fr')
      const user = userEvent.setup()
      installRefusal(c.httpStatus, c.message, c.details)
      renderModal()

      await pickSurvivor(user)
      await confirmAndSubmit(user)

      expect(await screen.findByText(i18n.t(c.key))).toBeInTheDocument()
      expect(screen.queryByText(c.message)).toBeNull()
      expect(screen.getByRole('dialog').textContent).not.toMatch(MARKER)
    })
  }
})

// KAN-1700 (ADR-466) — the one irreversible contact action could be closed while it was on its way:
// a merge the server refused then looked as if it had happened. No way out closes it now, and a
// refusal is read in the dialog it belongs to.
describe('MergeContactModal — held while the merge is sent (KAN-1700)', () => {
  const cancel = () => screen.getByRole('button', { name: i18n.t('common.cancel') })
  const cross = () => screen.getByRole('button', { name: i18n.t('common.overlay.close') })
  const WAYS_OUT: [string, () => void][] = [
    ['Escape', () => void fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })],
    ['✕', () => void fireEvent.click(cross())],
    ['a click beside it', () => void fireEvent.click(document.querySelector('.mantine-Modal-overlay')!)],
    ['«Abbrechen»', () => void fireEvent.click(cancel())],
  ]

  /** The dialog with the merge sent and not answered. */
  async function sent() {
    const user = userEvent.setup()
    let refuse: () => void = () => {}
    const answered = new Promise<void>((resolve) => {
      refuse = resolve
    })
    installFakeBackend([
      { method: 'GET', match: /^\/contacts$/, handler: () => ({ items: [DUPLICATE, SURVIVOR], nextCursor: null }) },
      { method: 'GET', match: /^\/contacts\/surv-1\/(phones|emails)$/, handler: () => ({ items: [] }) },
      {
        method: 'POST',
        match: /^\/contacts\/dup-1\/merge$/,
        handler: async () => {
          await answered
          return status(409, { error: { code: 'conflict', message: 'Refused.', details: { reason: 'merge_target_merged' } } })
        },
      },
    ])
    const onClose = vi.fn()
    renderModal({ onClose })
    await pickSurvivor(user)
    return { user, onClose, refuse }
  }

  it.each(WAYS_OUT)('%s closes it at rest, not while the merge is sent, and again once it was refused', async (_way, leave) => {
    const { user, onClose, refuse } = await sent()
    leave()
    expect(onClose).toHaveBeenCalledTimes(1)

    await confirmAndSubmit(user)
    leave()
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(cancel()).toBeDisabled()
    expect(cross()).toBeDisabled()

    refuse()
    expect(await screen.findByText(i18n.t('apiRefusal.reasons.merge_target_merged'))).toBeInTheDocument()
    leave()
    expect(onClose).toHaveBeenCalledTimes(2)
  })

  it('no answer for thirty seconds: it says so, and can be closed', async () => {
    const { user, onClose } = await sent()
    await user.click(screen.getByLabelText(i18n.t('contactDetail.merge.confirm')))
    vi.useFakeTimers()
    try {
      fireEvent.click(screen.getByRole('button', { name: i18n.t('contactDetail.merge.submit') }))
      act(() => void vi.advanceTimersByTime(30_000))
      expect(screen.getByText(i18n.t('common.overlay.noAnswer'))).toBeInTheDocument()
      fireEvent.click(cancel())
      expect(onClose).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
    // The request ends with the dialog's hold (KAN-1719, `REQUEST_LIMIT_MS`): the merge may have happened.
    expect(await screen.findByText(i18n.t('common.noAnswer.write'))).toBeInTheDocument()
  })
})
