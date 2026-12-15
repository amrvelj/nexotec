// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend, status, type FakeRoute } from '../test/fakeBackend'
import { DmsShell } from './DmsShell'

// KAN-952 (Anto, 2026-12-03, option 1) — drain on demand: where no outbox
// worker runs (VITE_OUTBOX_WORKER_ABSENT=true, staging), a platform admin
// delivers the pending events once from the deployment notice itself; a
// dealer user sees the notice without the action. KAN-962 PR-6 (D2 = A): the
// manager of Nexotec's own test Betrieb too — whom the session's
// `mayDeliverEventsOnDemand` names, the server's rule, never the SPA's guess.

const delivered = () => ({ rounds: 2, claimed: 4, published: 3, retried: 1, deadLettered: 0, morePending: false })

function install(
  accessRoles: string[],
  drain: FakeRoute['handler'] = delivered,
  { may = accessRoles.includes('platform_admin'), manager = false }: { may?: boolean; manager?: boolean } = {},
) {
  return installFakeBackend([
    {
      method: 'GET',
      match: /\/me\/preferences\/ui$/,
      handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage: 'de', density: 'default' } }),
    },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'Staff', email: 'staff@example.ch',
          phone: null, role: 'service_advisor', accessRoles, isDealerManager: false,
          employmentStatus: 'active', authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'd-1', legalName: 'Nexotec AG' },
        memberships: [{ id: 'd-1', legalName: 'Nexotec AG' }], entitlements: ALL_ENTITLEMENTS,
        isActiveDealershipManager: manager, mayDeliverEventsOnDemand: may,
      }),
    },
    { method: 'POST', match: /\/platform\/outbox\/drain$/, handler: drain },
  ])
}

async function renderShell() {
  renderWithProviders(
    <DmsShell>
      <div />
    </DmsShell>,
  )
  await screen.findByRole('navigation', { name: i18n.t('shell.sidebar.mainNavigation') })
}

const drainButton = () => screen.queryByRole('button', { name: i18n.t('shell.environmentNotice.drain.action') })

afterEach(() => vi.unstubAllEnvs())

describe('DmsShell — drain on demand (KAN-952)', () => {
  it('a platform admin delivers the pending events once and reads what was delivered', async () => {
    vi.stubEnv('VITE_OUTBOX_WORKER_ABSENT', 'true')
    const backend = install(['platform_admin'])
    await renderShell()

    await userEvent.setup().click(await screen.findByRole('button', { name: i18n.t('shell.environmentNotice.drain.action') }))

    expect(await screen.findByText(i18n.t('shell.environmentNotice.drain.result', { published: 3, retried: 1, dead: 0 }))).toBeInTheDocument()
    expect(backend.callsTo(/\/platform\/outbox\/drain$/, 'POST')).toHaveLength(1)
  })

  it('more due than one drain delivers says so', async () => {
    vi.stubEnv('VITE_OUTBOX_WORKER_ABSENT', 'true')
    install(['platform_admin'], () => ({ rounds: 100, claimed: 10000, published: 10000, retried: 0, deadLettered: 0, morePending: true }))
    await renderShell()

    await userEvent.setup().click(await screen.findByRole('button', { name: i18n.t('shell.environmentNotice.drain.action') }))

    expect(await screen.findByText(i18n.t('shell.environmentNotice.drain.resultMore', { published: 10000, retried: 0, dead: 0 }))).toBeInTheDocument()
  })

  it('a refusal is said in the UI language', async () => {
    vi.stubEnv('VITE_OUTBOX_WORKER_ABSENT', 'true')
    install(['platform_admin'], () =>
      status(403, { error: { code: 'forbidden', message: 'No.', details: { reason: 'outbox_drain_not_in_production' } } }),
    )
    await renderShell()

    await userEvent.setup().click(await screen.findByRole('button', { name: i18n.t('shell.environmentNotice.drain.action') }))

    expect(await screen.findByText(i18n.t('apiRefusal.reasons.outbox_drain_not_in_production'))).toBeInTheDocument()
  })

  it('a dealer user sees the notice without the action', async () => {
    vi.stubEnv('VITE_OUTBOX_WORKER_ABSENT', 'true')
    install(['sales'])
    await renderShell()

    await waitFor(() => expect(screen.getAllByRole('status')[0]).toHaveTextContent(i18n.t('shell.environmentNotice.outboxWorkerAbsent')))
    expect(drainButton()).not.toBeInTheDocument()
  })

  it("the test Betrieb's Geschäftsführer, whom the session names, delivers them too (KAN-962 PR-6)", async () => {
    vi.stubEnv('VITE_OUTBOX_WORKER_ABSENT', 'true')
    const backend = install(['sales', 'aftersales', 'inventory'], delivered, { may: true, manager: true })
    await renderShell()

    await userEvent.setup().click(await screen.findByRole('button', { name: i18n.t('shell.environmentNotice.drain.action') }))

    expect(await screen.findByText(i18n.t('shell.environmentNotice.drain.result', { published: 3, retried: 1, dead: 0 }))).toBeInTheDocument()
    expect(backend.callsTo(/\/platform\/outbox\/drain$/, 'POST')).toHaveLength(1)
  })

  it("another Betrieb's manager sees the notice without the action", async () => {
    vi.stubEnv('VITE_OUTBOX_WORKER_ABSENT', 'true')
    install(['sales'], delivered, { may: false, manager: true })
    await renderShell()

    await waitFor(() => expect(screen.getAllByRole('status')[0]).toHaveTextContent(i18n.t('shell.environmentNotice.outboxWorkerAbsent')))
    expect(drainButton()).not.toBeInTheDocument()
  })

  it('a platform admin whose session says no sees no action: the session decides, not the role', async () => {
    vi.stubEnv('VITE_OUTBOX_WORKER_ABSENT', 'true')
    install(['platform_admin'], delivered, { may: false })
    await renderShell()

    await waitFor(() => expect(screen.getAllByRole('status')[0]).toHaveTextContent(i18n.t('shell.environmentNotice.outboxWorkerAbsent')))
    expect(drainButton()).not.toBeInTheDocument()
  })

  it('with a worker (no setting) there is no notice and no action, a platform admin included', async () => {
    install(['platform_admin'])
    await renderShell()

    expect(drainButton()).not.toBeInTheDocument()
  })
})
