// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { beginningsLost, keyByKey } from '../../../../test/keyByKey'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { RecordCostDialog } from './RecordCostDialog'

// KAN-266 — `sourceRef` is the ledger's own idempotency key
// (services/ledger.py::record_cost). It was minted per click, so a retry
// after a failure (a response lost on the way back) booked the cost twice.
// Now it is one per request: a retry keeps it, a corrected entry gets a
// new one. A failed save is shown, so the user knows to send it again.

type Entry = { category: string; amount: string; occurredAt: string; sourceRef: string }

function renderDialog() {
  const submitted: Entry[] = []
  const onSubmit = vi.fn(async (entry: Entry) => {
    submitted.push(entry)
    if (submitted.length === 1) throw new Error('network')
  })
  renderWithProviders(<RecordCostDialog opened onClose={() => {}} onSubmit={onSubmit} />)
  return { submitted }
}

async function setAmount(user: ReturnType<typeof userEvent.setup>, amount: string) {
  const field = screen.getByRole('textbox', { name: i18n.t('stockDetail.wagenbuch.fields.amount') })
  await user.clear(field)
  await user.type(field, amount)
}

async function fill(user: ReturnType<typeof userEvent.setup>, amount: string) {
  await user.click(screen.getByRole('textbox', { name: i18n.t('stockDetail.wagenbuch.fields.category') }))
  await user.click((await screen.findAllByRole('option'))[0])
  await setAmount(user, amount)
}

const submit = (user: ReturnType<typeof userEvent.setup>) =>
  user.click(screen.getByRole('button', { name: i18n.t('stockDetail.wagenbuch.submit') }))

// KAN-172 — renderWithProviders' AuthProvider and preference scope fetch on
// mount; the fake backend answers them instead of the network.
beforeEach(() => {
  installFakeBackend([])
})
afterEach(() => cleanup())

describe('RecordCostDialog — one sourceRef per request (KAN-266)', () => {
  it('a failed save is shown, and its retry carries the same sourceRef', async () => {
    const user = userEvent.setup()
    const { submitted } = renderDialog()
    await fill(user, '350')

    await submit(user)
    expect(await screen.findByRole('alert')).toHaveTextContent(i18n.t('stockDetail.wagenbuch.error'))
    await submit(user)
    await waitFor(() => expect(submitted).toHaveLength(2))

    expect(submitted[0].sourceRef).toBeTruthy()
    expect(submitted[1].sourceRef).toBe(submitted[0].sourceRef)
  })

  it('a corrected amount after a failure is another request and gets a new sourceRef', async () => {
    const user = userEvent.setup()
    const { submitted } = renderDialog()
    await fill(user, '350')
    await submit(user)
    expect(await screen.findByRole('alert')).toBeInTheDocument()

    await setAmount(user, '420')
    await submit(user)
    await waitFor(() => expect(submitted).toHaveLength(2))

    expect(submitted[1].amount).toBe('420')
    expect(submitted[1].sourceRef).toBeTruthy()
    expect(submitted[1].sourceRef).not.toBe(submitted[0].sourceRef)
  })
})

// KAN-358 — the cost date is pre-filled with the local calendar day, not the
// UTC day (yesterday between midnight and 01:00/02:00 Swiss time).
describe('RecordCostDialog — the default date is the local day (KAN-358)', () => {
  it('at 00:30 Zurich time it proposes today, not yesterday', () => {
    const tz = process.env.TZ
    process.env.TZ = 'Europe/Zurich'
    vi.useFakeTimers({ toFake: ['Date'] })
    try {
      // 2026-10-14T22:30Z is 00:30 on 15 October in Zurich (CEST, UTC+2).
      vi.setSystemTime(new Date('2026-10-14T22:30:00Z'))
      renderWithProviders(<RecordCostDialog opened onClose={() => {}} onSubmit={async () => {}} />)
      const field = screen.getByLabelText(i18n.t('stockDetail.wagenbuch.fields.occurredAt'), { exact: false }) as HTMLInputElement
      expect(field.value).toBe('15.10.2026')
    } finally {
      vi.useRealTimers()
      if (tz === undefined) delete process.env.TZ
      else process.env.TZ = tz
    }
  })
})

// KAN-847 — UI/UX Specification (Forms): the submit is disabled only while a request is in
// flight; an incomplete form is submitted and says what is missing, sending nothing.
describe('RecordCostDialog — submit-then-say (KAN-847)', () => {
  it('an empty form submits, names the missing category and amount, and sends nothing', async () => {
    const user = userEvent.setup()
    const { submitted } = renderDialog()
    const button = screen.getByRole('button', { name: i18n.t('stockDetail.wagenbuch.submit') })
    expect(button).toBeEnabled()

    await submit(user)

    expect(await screen.findByText(i18n.t('stockDetail.wagenbuch.missing.category'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('stockDetail.wagenbuch.missing.amount'))).toBeInTheDocument()
    expect(submitted).toHaveLength(0)
  })

  it('a field filled after the first submit loses its sentence', async () => {
    const user = userEvent.setup()
    renderDialog()
    await submit(user)
    await setAmount(user, '120')

    expect(screen.queryByText(i18n.t('stockDetail.wagenbuch.missing.amount'))).not.toBeInTheDocument()
    expect(screen.getByText(i18n.t('stockDetail.wagenbuch.missing.category'))).toBeInTheDocument()
  })
})

describe('RecordCostDialog — the amount keeps what is typed (KAN-1652)', () => {
  it('key by key; a lone «-» is no amount and nothing is sent; «0,5» is 0.5', async () => {
    const user = userEvent.setup()
    const { submitted } = renderDialog()
    await fill(user, '1')
    const amount = screen.getByRole('textbox', { name: i18n.t('stockDetail.wagenbuch.fields.amount') })
    expect(await beginningsLost(user, amount, { prefix: 'CHF ' })).toEqual([])
    await submit(user)
    expect(submitted).toHaveLength(0)
    expect(amount).toHaveAttribute('aria-invalid', 'true')

    await keyByKey(user, amount, '0,5')
    await submit(user)
    await waitFor(() => expect(submitted).toHaveLength(1))
    expect(submitted[0].amount).toBe('0.5')
  })
})
