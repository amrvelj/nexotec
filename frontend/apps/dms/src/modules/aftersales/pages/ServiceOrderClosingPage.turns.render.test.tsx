// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { REQUEST_LIMIT_MS } from '../../../api/requestLimits'
import { status } from '../../../test/fakeBackend'
import type { BillingRead } from '../../../api/types'
import { LABOUR_BY_TIME, ORDER_ID, order } from '../test/serviceOrderFixtures'
import {
  bar, billing, card, chosenTimes, CLOCK, doneOrder, NOT_CHOSEN, ORDER_PATH, PACKAGE, readyButton, readyOrder, t, timeGroup, VERSIONS,
} from '../test/closingPage'
import { renderPage } from '../test/renderClosingPage'

// KAN-1686: a quick hand on a slow connection. The user's own change moved the order's version; sent
// with the version before, the next one came back as «in der Zwischenzeit geändert».
describe('the page\'s changes take turns, each under the version the last one made (KAN-1686)', () => {
  const OFFERED = 'Angeboten 1 h 30 min'
  const CHECK_DUE = { qualityCheckRefusal: null }
  /** Answers held back until `release`, and none after it. */
  const gate = () => {
    const waiting: (() => void)[] = []
    let closed = true
    return {
      waiting,
      through: <T,>(answer: () => T): T | Promise<T> =>
        closed ? new Promise<T>((resolve) => waiting.push(() => resolve(answer()))) : answer(),
      release: () => {
        closed = false
        for (const go of waiting) go()
      },
    }
  }
  const checkCard = async () => within(await card('serviceOrder.qualityCheck.title'))
  const saveCheck = async () => (await checkCard()).getByTestId('quality-check-save')
  const pass = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(await (await checkCard()).findByRole('button', { name: t('serviceOrder.qualityCheck.passed') }))
    await user.click(await saveCheck())
  }
  const offered = async () => (await timeGroup()).getByRole('button', { name: OFFERED })

  it('a time chosen right after the quality check waits for the new review, then goes under the check\'s version', async () => {
    const review = gate()
    let current = billing({ stops: [NOT_CHOSEN] })
    let shown = doneOrder(CHECK_DUE)
    const backend = renderPage(
      (() => (current.version === 7 ? current : review.through(() => current))) as () => BillingRead,
      [
        {
          method: 'POST', match: /\/quality-checks$/,
          handler: () => {
            current = billing({ version: 8, stops: [NOT_CHOSEN] })
            return (shown = doneOrder({ version: 8 }))
          },
        },
        { method: 'PUT', match: /\/time-to-bill$/, handler: () => (current = billing({ version: 9, times: chosenTimes() })) },
      ],
      () => shown,
    )
    const user = userEvent.setup()
    // Held without a gap: from the press on «Kontrolle speichern» until the new review is there.
    const held = await offered()
    let gaps = 0
    let pressed = false
    const watch = new MutationObserver(() => {
      if (held.hasAttribute('disabled')) pressed = true
      else if (pressed) gaps += 1
    })
    watch.observe(held, { attributes: true, attributeFilter: ['disabled'] })
    await pass(user)
    await waitFor(() => expect(review.waiting.length).toBeGreaterThan(0))

    expect(await offered()).toBeDisabled()
    expect({ pressed, gaps }).toEqual({ pressed: true, gaps: 0 })
    watch.disconnect()
    expect((await card('serviceOrderClosing.times.title')).querySelector('button:enabled')).toBeNull()
    await user.click(await offered())
    review.release()
    await waitFor(async () => expect(await offered()).toBeEnabled())
    expect(backend.callsTo(/time-to-bill$/, 'PUT')).toHaveLength(0)

    await user.click(await offered())
    expect(await (await bar()).findByText('Alles erledigt.')).toBeInTheDocument()
    expect(backend.callsTo(/time-to-bill$/, 'PUT').map((call) => call.headers.get('If-Match'))).toEqual(['8'])
  })

  it('the check saved right after a time was chosen waits too, then goes under the choice\'s version', async () => {
    const orders = gate()
    let current = billing({ stops: [NOT_CHOSEN] })
    let shown = doneOrder(CHECK_DUE)
    const backend = renderPage(
      () => current,
      [
        {
          method: 'PUT', match: /\/time-to-bill$/,
          handler: () => {
            shown = doneOrder({ ...CHECK_DUE, version: 8 })
            return (current = billing({ version: 8, times: chosenTimes() }))
          },
        },
        { method: 'POST', match: /\/quality-checks$/, handler: () => (shown = doneOrder({ version: 9 })) },
        { method: 'GET', match: ORDER_PATH, handler: () => (shown.version === 7 ? shown : orders.through(() => shown)) },
      ],
    )
    const user = userEvent.setup()
    await user.click(await (await checkCard()).findByRole('button', { name: t('serviceOrder.qualityCheck.passed') }))
    await user.click(await offered())
    await waitFor(() => expect(orders.waiting.length).toBeGreaterThan(0))

    expect(await saveCheck()).toBeDisabled()
    // KAN-1653: and it says why, beside the button and to a reader.
    const waits = 'Wartet, bis der Auftrag gespeichert und neu gelesen ist.'
    expect((await checkCard()).getByText(waits)).toBeVisible()
    expect(await saveCheck()).toHaveAccessibleDescription(waits)
    orders.release()
    await waitFor(async () => expect(await saveCheck()).toBeEnabled())
    expect((await checkCard()).queryByText(waits)).not.toBeInTheDocument()
    await user.click(await saveCheck())
    await waitFor(() => expect(backend.callsTo(/\/quality-checks$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/\/quality-checks$/, 'POST')[0].headers.get('If-Match')).toBe('8')
  })

  describe('«Erledigt für»', () => {
    const OPEN = { jobs: order().jobs.map((job) => ({ ...job, positions: [LABOUR_BY_TIME] })) }
    const DONE_FOR_PATH = /\/done-for$/
    const technicians = { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [{ id: 'user-marco', label: 'Marco Mechaniker' }] }) }
    const submitButton = () => within(screen.getByRole('dialog')).getByRole('button', { name: t('serviceOrder.workTime.doneForDialog.submit') })
    const openFilled = async (user: ReturnType<typeof userEvent.setup>) => {
      await user.click(await screen.findByRole('button', { name: t('serviceOrder.workTime.doneForAction') }))
      const dialog = within(await screen.findByRole('dialog'))
      const field = (label: string) => dialog.getByRole('textbox', { name: (n) => n.startsWith(t(`serviceOrder.workTime.doneForDialog.${label}`)) })
      await user.click(field('technician'))
      await user.click(await screen.findByRole('option', { name: 'Marco Mechaniker' }))
      await user.type(field('reason'), 'vergessen')
    }

    it('right after a time was chosen it waits, «Abbrechen» does not, then it goes under the order\'s new version', async () => {
      const orders = gate()
      let current = billing({ stops: [NOT_CHOSEN] })
      let shown = doneOrder(OPEN)
      const backend = renderPage(
        () => current,
        [
          {
            method: 'PUT', match: /\/time-to-bill$/,
            handler: () => {
              shown = doneOrder({ ...OPEN, version: 8 })
              return (current = billing({ version: 8, times: chosenTimes() }))
            },
          },
          { method: 'POST', match: DONE_FOR_PATH, handler: () => (shown = doneOrder({ ...OPEN, version: 9 })) },
          technicians,
          { method: 'GET', match: ORDER_PATH, handler: () => (shown.version === 7 ? shown : orders.through(() => shown)) },
        ],
      )
      const user = userEvent.setup()
      await user.click(await offered())
      await waitFor(() => expect(orders.waiting.length).toBeGreaterThan(0))
      await openFilled(user)
      expect(submitButton()).toBeDisabled()
      expect(within(screen.getByRole('dialog')).getByRole('button', { name: t('common.cancel') })).toBeEnabled()

      orders.release()
      await waitFor(() => expect(submitButton()).toBeEnabled())
      await user.click(submitButton())
      await waitFor(() => expect(backend.callsTo(DONE_FOR_PATH, 'POST')).toHaveLength(1))
      expect(backend.callsTo(DONE_FOR_PATH, 'POST')[0].headers.get('If-Match')).toBe('8')
    })

    it('KAN-1688: Escape does not close its dialog while it is being saved, and the times wait for it', async () => {
      const answer = gate()
      let current = billing({ stops: [NOT_CHOSEN] })
      let shown = doneOrder(OPEN)
      const backend = renderPage(
        () => current,
        [
          {
            method: 'POST', match: DONE_FOR_PATH,
            handler: () =>
              answer.through(() => {
                current = billing({ version: 8, stops: [NOT_CHOSEN] })
                return (shown = doneOrder({ ...OPEN, version: 8 }))
              }),
          },
          technicians,
          { method: 'PUT', match: /\/time-to-bill$/, handler: () => (current = billing({ version: 9, times: chosenTimes() })) },
        ],
        () => shown,
      )
      const user = userEvent.setup()
      await openFilled(user)
      await user.click(submitButton())
      await waitFor(() => expect(answer.waiting).toHaveLength(1))
      await user.keyboard('{Escape}')
      expect(screen.getByRole('dialog')).toBeInTheDocument()
      expect(await offered()).toBeDisabled()

      answer.release()
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      await waitFor(async () => expect(await offered()).toBeEnabled())
      await user.click(await offered())
      await waitFor(() => expect(backend.callsTo(/time-to-bill$/, 'PUT')).toHaveLength(1))
      expect(backend.callsTo(/time-to-bill$/, 'PUT')[0].headers.get('If-Match')).toBe('8')
    })
  })

  it('the handover waits for the review of the order\'s newest version; its dialog stays while it is being saved (KAN-1688), and taking back waits for it', async () => {
    const reviews = gate()
    const answer = gate()
    let current = billing({ version: 9, readyForBilling: true, package: PACKAGE, packageVersions: VERSIONS })
    let shown = readyOrder()
    const backend = renderPage(
      (() => (current.version === 9 ? current : reviews.through(() => current))) as () => BillingRead,
      [{
        method: 'POST', match: /\/handover$/,
        handler: () =>
          answer.through(() => {
            current = { ...current, version: 11 }
            return (shown = readyOrder({ version: 11 }))
          }),
      }],
      () => shown,
    )
    const user = userEvent.setup()
    await user.click(await screen.findByTestId('billing-take-back'))
    const takeBack = within(screen.getByTestId('billing-take-back-form')).getByRole('button', { name: t('serviceOrderBilling.takeBack.submit') })
    await user.click((await bar()).getByRole('button', { name: t('serviceOrder.handover.title') }))
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(dialog.getByRole('textbox', { name: (n) => n.startsWith(t('serviceOrder.handover.mileage')) }), '166500')
    await user.click(dialog.getByRole('checkbox', { name: t('serviceOrder.handover.key') }))
    const submit = dialog.getByRole('button', { name: t('serviceOrder.handover.submit') })
    expect(submit).toBeEnabled()

    // The order moves while the dialog is open: the handover waits for the review of that version.
    current = { ...current, version: 10 }
    shown = readyOrder({ version: 10 })
    act(() => void backend.queryClient.setQueryData(['service-order', ORDER_ID], shown))
    await waitFor(() => expect(submit).toBeDisabled())
    act(() => reviews.release())
    await waitFor(() => expect(submit).toBeEnabled())

    await user.click(submit)
    await waitFor(() => expect(answer.waiting).toHaveLength(1))
    expect(backend.callsTo(/\/handover$/, 'POST')[0].headers.get('If-Match')).toBe('10')
    await user.keyboard('{Escape}')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(takeBack).toBeDisabled()
    act(() => answer.release())
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    await waitFor(() => expect(takeBack).toBeEnabled())
    expect(backend.callsTo(/\/handover$/, 'POST')).toHaveLength(1)
  })

  it('a corrected clock opens the chosen time again: the times wait until the page has read it', async () => {
    const review = gate()
    let corrected = false
    renderPage(
      (() => (corrected ? review.through(() => billing({ stops: [NOT_CHOSEN] })) : billing({ times: chosenTimes() }))) as () => BillingRead,
      [
        {
          method: 'POST', match: /\/clocks\/clock-1\/corrections$/,
          handler: () => {
            corrected = true
            return CLOCK
          },
        },
        { method: 'GET', match: /\/clocks$/, handler: () => [CLOCK] },
      ],
      doneOrder({ jobs: order().jobs.map((job) => ({ ...job, positions: [{ ...LABOUR_BY_TIME, state: 'done' as const }] })) }),
    )
    const user = userEvent.setup()
    expect(await offered()).toHaveAttribute('aria-pressed', 'true')
    await user.click(within(await screen.findByTestId('work-time-clock')).getByRole('button', { name: t('workshop.myTimes.correct') }))
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(dialog.getByRole('textbox', { name: (n) => n.startsWith(t('workshop.correct.reason')) }), 'vergessen')
    await user.click(dialog.getByRole('button', { name: t('workshop.correct.submit') }))
    await waitFor(() => expect(review.waiting.length).toBeGreaterThan(0))
    // Pressed now, the choice still shown would look taken and send nothing.
    expect(await offered()).toBeDisabled()

    review.release()
    await waitFor(async () => expect(await offered()).toBeEnabled())
    expect(await offered()).toHaveAttribute('aria-pressed', 'false')
  })

  it('while the check is being saved the times wait, and after a refusal both can be pressed again', async () => {
    const answer = gate()
    renderPage(
      billing({ stops: [NOT_CHOSEN] }),
      [{ method: 'POST', match: /\/quality-checks$/, handler: () => answer.through(() => status(500, {})) }],
      doneOrder(CHECK_DUE),
    )
    await pass(userEvent.setup())
    await waitFor(() => expect(answer.waiting).toHaveLength(1))
    expect(await saveCheck()).toHaveAttribute('data-loading', 'true')
    // Its own saving is the spinner; it waits for nothing else.
    expect((await checkCard()).queryByTestId('quality-check-waits')).not.toBeInTheDocument()
    expect(await offered()).toBeDisabled()

    answer.release()
    expect(await (await checkCard()).findByRole('alert')).toBeInTheDocument()
    expect(await saveCheck()).toBeEnabled()
    expect(await offered()).toBeEnabled()
  })

  it('a confirmation open while the order gets a new version waits for its review, and is never dropped', async () => {
    const review = gate()
    let current = billing({ times: chosenTimes() })
    const backend = renderPage((() => (current.version === 7 ? current : review.through(() => current))) as () => BillingRead, [
      { method: 'POST', match: /\/ready-for-billing$/, handler: () => status(500, {}) },
    ])
    const user = userEvent.setup()
    await user.click(await readyButton())
    const submit = within(await screen.findByRole('dialog')).getByRole('button', { name: t('serviceOrderBilling.confirm.submit') })
    current = billing({ version: 8, times: chosenTimes() })
    act(() => void backend.queryClient.setQueryData(['service-order', ORDER_ID], doneOrder({ version: 8 })))
    await waitFor(() => expect(submit).toBeDisabled())

    review.release()
    await waitFor(() => expect(submit).toBeEnabled())
    await user.click(submit)
    await waitFor(() => expect(backend.callsTo(/\/ready-for-billing$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/\/ready-for-billing$/, 'POST')[0].headers.get('If-Match')).toBe('8')
  })

  describe('a request nobody answers (KAN-1719)', () => {
    afterEach(() => vi.useRealTimers())

    it('a time chosen ends in words that it may be saved; an order that is not read again holds the changes until «Neu laden»', async () => {
      let silent = false
      const quiet = <T,>(answer: () => T): T | Promise<never> => (silent ? new Promise<never>(() => {}) : answer())
      let current = billing({ stops: [NOT_CHOSEN] })
      let shown = doneOrder(CHECK_DUE)
      renderPage(
        (() => quiet(() => current)) as () => BillingRead,
        [
          {
            method: 'PUT', match: /\/time-to-bill$/,
            handler: () => {
              current = billing({ version: 8, times: chosenTimes() })
              shown = doneOrder({ ...CHECK_DUE, version: 8 })
              silent = true
              return new Promise(() => {})
            },
          },
        ],
        (() => quiet(() => shown)) as () => typeof shown,
      )
      const button = await offered()
      vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
      const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
      await user.click(button)
      await pass(REQUEST_LIMIT_MS)
      expect(await screen.findByText(t('common.noAnswer.write'))).toBeInTheDocument()
      expect(await offered()).toBeDisabled()
      await pass(REQUEST_LIMIT_MS)
      const alert = await screen.findByTestId('order-not-read-again')
      expect(await offered()).toBeDisabled()

      silent = false
      await user.click(within(alert).getByRole('button', { name: t('serviceOrder.reload') }))
      await waitFor(async () => expect(await offered()).toBeEnabled())
      expect(screen.queryByTestId('order-not-read-again')).not.toBeInTheDocument()
      expect(await offered()).toHaveAttribute('aria-pressed', 'true')
    })
  })
})
