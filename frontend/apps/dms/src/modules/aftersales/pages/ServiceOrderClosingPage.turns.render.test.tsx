// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { status } from '../../../test/fakeBackend'
import type { BillingRead } from '../../../api/types'
import { LABOUR_BY_TIME, ORDER_ID, order } from '../test/serviceOrderFixtures'
import { bar, billing, card, chosenTimes, doneOrder, NOT_CHOSEN, ORDER_PATH, readyButton, t, timeGroup } from '../test/closingPage'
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
    orders.release()
    await waitFor(async () => expect(await saveCheck()).toBeEnabled())
    await user.click(await saveCheck())
    await waitFor(() => expect(backend.callsTo(/\/quality-checks$/, 'POST')).toHaveLength(1))
    expect(backend.callsTo(/\/quality-checks$/, 'POST')[0].headers.get('If-Match')).toBe('8')
  })

  it('«Erledigt für» opened right after a time was chosen waits for the order\'s new version', async () => {
    const orders = gate()
    const open = { jobs: order().jobs.map((job) => ({ ...job, positions: [LABOUR_BY_TIME] })) }
    let current = billing({ stops: [NOT_CHOSEN] })
    let shown = doneOrder(open)
    renderPage(
      () => current,
      [
        {
          method: 'PUT', match: /\/time-to-bill$/,
          handler: () => {
            shown = doneOrder({ ...open, version: 8 })
            return (current = billing({ version: 8, times: chosenTimes() }))
          },
        },
        { method: 'GET', match: ORDER_PATH, handler: () => (shown.version === 7 ? shown : orders.through(() => shown)) },
      ],
    )
    const user = userEvent.setup()
    await user.click(await offered())
    await waitFor(() => expect(orders.waiting.length).toBeGreaterThan(0))
    await user.click(screen.getByRole('button', { name: t('serviceOrder.workTime.doneForAction') }))
    const submit = within(await screen.findByRole('dialog')).getByRole('button', { name: t('serviceOrder.workTime.doneForDialog.submit') })
    expect(submit).toBeDisabled()
    orders.release()
    await waitFor(() => expect(submit).toBeEnabled())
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
})
