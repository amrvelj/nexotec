// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { act, screen, waitFor, within } from '@testing-library/react'
import userEvent, { type UserEvent } from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, status, type FakeRequest, type FakeRoute } from '../../../test/fakeBackend'
import type { BillingRead, ServiceOrderRead } from '../../../api/types'
import { REQUEST_LIMIT_MS } from '../../../api/requestLimits'
import { ServiceOrderDetailPage } from './ServiceOrderDetailPage'
import { doneOrder } from '../test/closingPage'
import { ORDER_ID, order } from '../test/serviceOrderFixtures'

// KAN-1689: the user's own change moved the order's version; sent with the version before, the next one came back
// as «in der Zwischenzeit geändert». The server here counts the versions and refuses an old one, as the real one does.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const ORDER_PATH = new RegExp(`^/service-orders/${ORDER_ID}$`)
const TERMS_PATH = /\/billing-terms$/
const ME: FakeRoute = {
  method: 'GET', match: /\/auth\/me$/,
  handler: () => ({
    user: {
      id: 'user-1', dealershipId: 'dealership-1', firstName: 'Sandra', lastName: 'Keller', email: 'sk@example.ch', phone: null,
      role: 'service_advisor', accessRoles: ['aftersales'], isDealerManager: false, employmentStatus: 'active',
      authIdentityId: 'auth-1', status: 'active', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
    },
    activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
    memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
    entitlements: ALL_ENTITLEMENTS,
    writableCapabilities: ALL_GATED_CAPABILITIES,
  }),
}
const MARCO = { id: 'user-2', label: 'Marco Annahme' }
const NEW_CONTACT = { id: 'contact-7', type: 'person', firstName: 'Vera', lastName: 'Neu', companyName: null, displayName: 'Vera Neu', contactNumber: 'K-7' }

/** The order as the server keeps it. `slow`: which requests are answered only on `go`. */
function open(slow: (request: FakeRequest) => boolean = () => false, start: Partial<ServiceOrderRead> = {}) {
  let shown = order({ driver: { contactId: 'contact-9', label: 'Luca Fahrer' }, advisorUserId: null, advisorLabel: null, ...start })
  let costCeiling = '500.00'
  let isSlow = slow
  let silence: { on: (request: FakeRequest) => boolean; written: boolean } | null = null
  let readsFail = false
  const waiting: (() => void)[] = []
  const answer = (request: FakeRequest, make: () => unknown): unknown => {
    if (silence?.on(request)) {
      if (silence.written) make()
      return new Promise(() => {})
    }
    return isSlow(request) ? new Promise((resolve) => waiting.push(() => resolve(make()))) : make()
  }
  const change = (request: FakeRequest, make: () => unknown) =>
    answer(request, () => {
      if (request.headers.get('If-Match') !== String(shown.version)) {
        return status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: shown.version } } })
      }
      shown = { ...shown, version: shown.version + 1 }
      return make()
    })
  const billing = (): BillingRead => ({
    orderId: ORDER_ID, version: shown.version, readyForBilling: false, stops: [], warnings: [], times: [], stepMinutes: 15, totals: null, costCeiling,
    paymentTerms: { code: null, days: 30, source: 'dealership_default', locked: false, contactCode: 'net_60', orderCode: null },
    package: null, packageVersions: [],
  })
  const backend = installFakeBackend([
    ME,
    { match: /^\/contacts\/advisor-options$/, handler: () => ({ items: [MARCO] }) },
    { method: 'GET', match: /^\/contacts$/, handler: () => ({ items: [NEW_CONTACT], nextCursor: null, totalCount: 1 }) },
    { method: 'GET', match: /\/billing$/, handler: (request) => answer(request, billing) },
    { method: 'GET', match: /\/clocks$/, handler: () => [] },
    { method: 'GET', match: ORDER_PATH, handler: (request) => answer(request, () => (readsFail ? status(500, {}) : shown)) },
    {
      method: 'PATCH', match: ORDER_PATH,
      handler: (request) =>
        change(request, () => {
          const body = request.body as Record<string, string | null>
          if ('driverContactId' in body) shown = { ...shown, driver: null }
          if ('contactId' in body) shown = { ...shown, contact: { contactId: 'contact-7', label: 'Vera Neu' } }
          if ('advisorUserId' in body) shown = { ...shown, advisorUserId: MARCO.id, advisorLabel: MARCO.label }
          return shown
        }),
    },
    {
      method: 'PATCH', match: TERMS_PATH,
      handler: (request) =>
        change(request, () => {
          costCeiling = (request.body as { costCeiling: string }).costCeiling
          return billing()
        }),
    },
    { method: 'POST', match: /\/(jobs|no-show)$/, handler: (request) => change(request, () => shown) },
  ])
  renderWithProviders(
    <Routes>
      <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
      <Route path="/aftersales/orders/:id/closing" element={<div data-testid="closing-page" />} />
    </Routes>,
    { route: `/aftersales/orders/${ORDER_ID}?tab=overview` },
  )
  return {
    waiting,
    go: () => {
      isSlow = () => false
      for (const each of waiting.splice(0)) each()
    },
    readsFail: (fail: boolean) => {
      readsFail = fail
    },
    /** These requests are never answered; `written`: the server did what they asked all the same. */
    fallSilent: (on: (request: FakeRequest) => boolean, written = true) => {
      silence = { on, written }
    },
    speakAgain: (slowNow = isSlow) => {
      silence = null
      isSlow = slowNow
    },
    /** Somebody else changes the order. */
    changeElsewhere: () => {
      shown = { ...shown, version: shown.version + 1 }
    },
    /** Every change sent, under which version. */
    sent: () => backend.calls.filter((call) => call.method !== 'GET').map((call) => [call.body, call.headers.get('If-Match')]),
    keys: () => backend.calls.filter((call) => call.method === 'POST').map((call) => call.headers.get('Idempotency-Key')),
  }
}

const STALE = t('apiRefusal.staleVersion')
const removeDriver = () => screen.findByRole('button', { name: t('serviceOrder.overview.removeDriver') })
const changeOf = (role: 'contact' | 'invoiceRecipient' | 'driver') =>
  screen.getByRole('button', { name: t('serviceOrder.overview.changeTitle', { role: t(`serviceOrder.overview.${role}`) }) })
const advisor = () => screen.getByRole('textbox', { name: t('serviceOrder.advisor.label') })
const saveTerms = () => screen.findByRole('button', { name: t('serviceOrderBilling.terms.save') })
/** Every control of the page that sends a change at once. */
const controls = async () => [advisor(), changeOf('contact'), changeOf('invoiceRecipient'), changeOf('driver'), await saveTerms()]
const allHeld = async () => {
  for (const control of await controls()) expect(control).toBeDisabled()
}
const allFree = () =>
  waitFor(
    async () => {
      for (const control of await controls()) expect(control).toBeEnabled()
    },
    { timeout: 10_000 },
  )
const typeCeiling = async (user: UserEvent, value: string) => {
  const field = await screen.findByTestId('billing-cost-ceiling')
  await user.clear(field)
  await user.type(field, value)
}
const chooseMarco = async (user: UserEvent) => {
  await waitFor(() => expect(advisor()).toBeEnabled())
  await user.click(advisor())
  await user.click(await screen.findByRole('option', { name: MARCO.label }))
}
const patch = (request: FakeRequest) => request.method === 'PATCH'

afterEach(() => vi.useRealTimers())

describe("the order page's changes take turns, each under the version the last one made (KAN-1689)", () => {
  it('«Fahrer entfernen» pressed twice is sent once, shows that it is being saved, and nobody else is blamed', async () => {
    const server = open(patch)
    const user = userEvent.setup()
    await allFree()
    await user.dblClick(await removeDriver())
    await waitFor(() => expect(server.waiting.length).toBeGreaterThan(0))

    expect(server.sent()).toEqual([[{ driverContactId: null }, '3']])
    expect(await removeDriver()).toHaveAttribute('data-loading', 'true')
    await allHeld()
    server.go()
    await allFree()
    expect(screen.queryByRole('button', { name: t('serviceOrder.overview.removeDriver') })).not.toBeInTheDocument()
    expect(server.sent()).toHaveLength(1)
    expect(screen.queryByText(STALE)).not.toBeInTheDocument()
  })

  it('a change right after «Speichern» in «Zahlungsbedingungen» waits until the order is read again, then goes under its version', async () => {
    // The saved terms answer the billing; the order's new version comes only with the second request.
    let saved = false
    const server = open((request) => {
      if (TERMS_PATH.test(request.pathname)) saved = true
      return saved && request.method === 'GET' && ORDER_PATH.test(request.pathname)
    })
    const user = userEvent.setup()
    await allFree()
    await typeCeiling(user, '700')
    await user.click(await saveTerms())
    await waitFor(() => expect(server.waiting.length).toBeGreaterThan(0))

    expect(await removeDriver()).toBeDisabled()
    await allHeld()
    server.go()
    await allFree()
    await user.click(await removeDriver())
    await waitFor(() => expect(server.sent()).toEqual([[{ costCeiling: '700.00' }, '3'], [{ driverContactId: null }, '4']]))
    await allFree()
    expect(screen.queryByText(STALE)).not.toBeInTheDocument()
  })

  it('the other way round: «Speichern» in «Zahlungsbedingungen» waits for a driver just removed, and what is typed stays', async () => {
    const server = open(patch)
    const user = userEvent.setup()
    await allFree()
    await typeCeiling(user, '700')
    await user.click(await removeDriver())
    await waitFor(() => expect(server.waiting.length).toBeGreaterThan(0))

    expect(await saveTerms()).toBeDisabled()
    server.go()
    await allFree()
    await user.click(await saveTerms())
    await waitFor(() => expect(server.sent()).toEqual([[{ driverContactId: null }, '3'], [{ costCeiling: '700.00' }, '4']]))
    await allFree()
    expect(screen.queryByText(STALE)).not.toBeInTheDocument()
  })

  it('a chosen contact, saved after its dialog has closed, holds the others; so does «Serviceberater»', async () => {
    const server = open(patch)
    const user = userEvent.setup()
    await allFree()
    await user.click(changeOf('contact'))
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(dialog.getByRole('textbox'), 'Neu')
    await user.click(await dialog.findByText('Vera Neu', undefined, { timeout: 4000 }))
    await waitFor(() => expect(server.waiting).toHaveLength(1))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    expect(changeOf('contact')).toHaveAttribute('data-loading', 'true')
    expect(await removeDriver()).toBeDisabled()
    await allHeld()
    server.waiting.splice(0).forEach((answer) => answer())
    await allFree()

    await chooseMarco(user)
    await waitFor(() => expect(server.waiting).toHaveLength(1))
    expect(await removeDriver()).toBeDisabled()
    await allHeld()
    server.go()
    await allFree()
    await user.click(await removeDriver())
    await waitFor(() =>
      expect(server.sent()).toEqual([[{ contactId: 'contact-7' }, '3'], [{ advisorUserId: MARCO.id }, '4'], [{ driverContactId: null }, '5']]),
    )
    expect(screen.queryByText(STALE)).not.toBeInTheDocument()
  })

  it.each([
    ['«Übersicht»', async (user: UserEvent) => user.click(await removeDriver())],
    ['«Serviceberater»', chooseMarco],
  ] as const)('really changed by somebody else (%s): «Neu laden» clears the red box and holds the buttons until the order is read', async (_where, press) => {
    let reload = false
    const server = open((request) => reload && request.method === 'GET' && ORDER_PATH.test(request.pathname))
    const user = userEvent.setup()
    await allFree()
    server.changeElsewhere()
    await press(user)
    expect(await screen.findByText(STALE)).toBeInTheDocument()
    await allFree()

    reload = true
    await user.click(screen.getByRole('button', { name: t('serviceOrder.reload') }))
    await waitFor(() => expect(server.waiting).toHaveLength(1))
    expect(screen.queryByText(STALE)).not.toBeInTheDocument()
    expect(await removeDriver()).toBeDisabled()
    await allHeld()
    server.go()
    await allFree()
    await user.click(await removeDriver())
    await waitFor(() => expect(server.sent().at(-1)).toEqual([{ driverContactId: null }, '4']))
  })

  it('a dialog waits for a change of the page, and the page for what the dialog saves', async () => {
    const server = open((request) => request.method !== 'GET')
    const user = userEvent.setup()
    await allFree()
    await user.click(await removeDriver())
    await waitFor(() => expect(server.waiting).toHaveLength(1))
    await user.click(screen.getByTestId('jobs-add'))
    const dialog = within(await screen.findByRole('dialog'))
    await user.type(dialog.getByRole('textbox'), 'Bremsen')
    const add = dialog.getByRole('button', { name: t('serviceOrder.jobs.dialog.add') })
    expect(add).toBeDisabled()
    server.waiting.splice(0).forEach((answer) => answer())
    await waitFor(() => expect(add).toBeEnabled())

    await user.click(add)
    await waitFor(() => expect(server.waiting).toHaveLength(1))
    // The page beneath the dialog is hidden from the accessibility tree, not gone.
    const beneath = { name: t('serviceOrder.overview.changeTitle', { role: t('serviceOrder.overview.contact') }), hidden: true }
    expect(screen.getByRole('button', beneath)).toBeDisabled()
    expect(screen.getByRole('button', { name: t('serviceOrderBilling.terms.save'), hidden: true })).toBeDisabled()
    server.go()
    await allFree()
    expect(server.sent()).toEqual([[{ driverContactId: null }, '3'], [{ name: 'Bremsen', billingCategory: 'customer' }, '4']])
  })

  it('an order that cannot be read again after a saved change says so, and holds the changes until it is read', async () => {
    const server = open()
    const user = userEvent.setup()
    await allFree()
    server.readsFail(true)
    await typeCeiling(user, '700')
    await user.click(await saveTerms())
    // The page stays: it was replaced by the refusal, with everything typed on it.
    const alert = await screen.findByTestId('order-not-read-again')
    expect(alert).toHaveTextContent(t('serviceOrderPage.notReadAgain.title'))
    expect(await removeDriver()).toBeDisabled()
    await allHeld()

    server.readsFail(false)
    await user.click(within(alert).getByRole('button', { name: t('serviceOrder.reload') }))
    await allFree()
    expect(screen.queryByTestId('order-not-read-again')).not.toBeInTheDocument()
    await user.click(await removeDriver())
    await waitFor(() => expect(server.sent().at(-1)).toEqual([{ driverContactId: null }, '4']))
  })

  it('«Abschluss» asked for while a change is being saved opens right after it', async () => {
    const server = open(patch, doneOrder({ driver: { contactId: 'contact-9', label: 'Luca Fahrer' } }))
    const user = userEvent.setup()
    await allFree()
    await user.click(await removeDriver())
    await waitFor(() => expect(server.waiting).toHaveLength(1))
    await user.click(screen.getByRole('button', { name: t('serviceOrderClosing.title') }))
    expect(screen.queryByTestId('closing-page')).not.toBeInTheDocument()
    server.go()
    expect(await screen.findByTestId('closing-page')).toBeInTheDocument()
  })

  describe('a request nobody answers (KAN-1719)', () => {
    const NOT_ANSWERED = t('common.noAnswer.write')
    const reads = (request: FakeRequest) => request.method === 'GET' && ORDER_PATH.test(request.pathname)
    const withClock = () => {
      vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'], shouldAdvanceTime: true })
      return userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    }
    const pass = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
    const openFromMenu = async (user: UserEvent, action: string) => {
      await user.click(screen.getByRole('button', { name: t('common.moreActions') }))
      await user.click(await screen.findByRole('menuitem', { name: t(action) }))
    }

    it('a change ends after its limit in words that it may be saved, and the next one goes once the order is read again', async () => {
      const server = open()
      await allFree()
      const user = withClock()
      server.fallSilent(patch)
      await user.click(await removeDriver())
      await waitFor(() => expect(server.sent()).toHaveLength(1))
      await pass(REQUEST_LIMIT_MS - 1_000)
      expect(screen.queryByText(NOT_ANSWERED)).not.toBeInTheDocument()
      await allHeld()

      // The server wrote it and speaks again; it takes its time over the order.
      server.speakAgain(reads)
      await pass(1_000)
      expect(await screen.findByText(NOT_ANSWERED)).toBeInTheDocument()
      expect(advisor()).toBeDisabled()
      expect(changeOf('contact')).toBeDisabled()
      server.go()
      await waitFor(() => expect(changeOf('contact')).toBeEnabled())
      expect(screen.queryByRole('button', { name: t('serviceOrder.overview.removeDriver') })).not.toBeInTheDocument()
      await chooseMarco(user)
      await waitFor(() => expect(server.sent()).toEqual([[{ driverContactId: null }, '3'], [{ advisorUserId: MARCO.id }, '4']]))
      expect(screen.queryByText(STALE)).not.toBeInTheDocument()
    })

    it('an order that is not read again either holds the changes, and «Neu laden» lets them go', async () => {
      const server = open()
      await allFree()
      const user = withClock()
      server.fallSilent(patch)
      await user.click(await removeDriver())
      await waitFor(() => expect(server.sent()).toHaveLength(1))
      server.fallSilent(() => true)
      await pass(REQUEST_LIMIT_MS)
      expect(await screen.findByText(NOT_ANSWERED)).toBeInTheDocument()
      await pass(REQUEST_LIMIT_MS)
      const alert = await screen.findByTestId('order-not-read-again')
      expect(changeOf('contact')).toBeDisabled()
      expect(advisor()).toBeDisabled()

      server.speakAgain()
      await user.click(within(alert).getByRole('button', { name: t('serviceOrder.reload') }))
      await waitFor(() => expect(changeOf('contact')).toBeEnabled())
      expect(screen.queryByTestId('order-not-read-again')).not.toBeInTheDocument()
    })

    it('sent again from its dialog it goes under the same Idempotency-Key, so the server never does it twice', async () => {
      const server = open()
      await allFree()
      const user = withClock()
      server.fallSilent((request) => request.method === 'POST', false)
      await user.click(screen.getByTestId('jobs-add'))
      const dialog = within(await screen.findByRole('dialog'))
      await user.type(dialog.getByRole('textbox'), 'Bremsen')
      const add = dialog.getByRole('button', { name: t('serviceOrder.jobs.dialog.add') })
      await user.click(add)
      await waitFor(() => expect(server.sent()).toHaveLength(1))
      await pass(REQUEST_LIMIT_MS)
      expect(await dialog.findByText(NOT_ANSWERED)).toBeInTheDocument()
      expect(dialog.getByRole('button', { name: t('serviceOrder.reload') })).toBeInTheDocument()
      server.speakAgain()
      await waitFor(() => expect(add).toBeEnabled())
      await user.click(add)
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
      const [first, second] = server.keys()
      expect(first).toBeTruthy()
      expect(second).toBe(first)
    })

    it('an answer that comes after its dialog was given up closes no dialog opened since, and changes nothing', async () => {
      const server = open((request) => request.method === 'POST', { noShowRefusal: null })
      await allFree()
      const user = withClock()
      await openFromMenu(user, 'serviceOrder.noShow.action')
      const noShow = await screen.findByRole('dialog', { name: t('serviceOrder.noShow.title') })
      await user.click(within(noShow).getByRole('button', { name: t('serviceOrder.noShow.submit') }))
      await waitFor(() => expect(server.waiting).toHaveLength(1))
      await pass(REQUEST_LIMIT_MS)
      await user.click(within(noShow).getByRole('button', { name: t('common.cancel') }))
      await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())

      await openFromMenu(user, 'serviceOrder.arrival.title')
      const arrival = await screen.findByRole('dialog', { name: t('serviceOrder.arrival.title') })
      server.go()
      await pass(1_000)
      expect(screen.getByRole('dialog', { name: t('serviceOrder.arrival.title') })).toBeInTheDocument()
      expect(within(arrival).getByRole('button', { name: t('serviceOrder.arrival.submit') })).toBeEnabled()
    })
  })
})
