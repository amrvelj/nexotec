// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import type { IntegrationConnectionRead, IntegrationProviderRead } from '../../../api/types'
import { IntegrationDealerView } from './IntegrationDealerView'

// KAN-266 — the dealer's integration screen sends one Idempotency-Key per
// submission: "Verbindung testen" (a logged, possibly billed provider call)
// and the connect dialog's create, whose key a retry of a failed create keeps
// and a successful create renews (KAN-603: a refused secret write after it is
// repaired on the card, never by a second create).

const PROVIDER = {
  id: 'prov-1', providerCode: 'auto_i_dat', displayName: 'auto-i-dat', category: 'vehicle_data', authType: 'oauth2_user_enrollment',
  capabilityCodes: [], requiredConfigKeys: [], requiredSecretSlots: ['client_secret'], supportsSandbox: true, platformOnly: false,
  docsUrl: null, version: 1,
} as unknown as IntegrationProviderRead

const CONNECTION = {
  id: 'conn-1', providerId: 'prov-1', providerCode: 'auto_i_dat', displayName: 'auto-i-dat', environment: 'sandbox',
  status: 'connected', enabled: true, config: {}, lastVerifiedAt: null, lastError: null, version: 1,
} as unknown as IntegrationConnectionRead

const unavailable = () => status(503, { error: { code: 'unavailable', message: 'Service unavailable', details: null } })

function install({ connected = true, failFirstCreate = false, failFirstSecret = false, dropSecret = false } = {}) {
  let creates = 0
  let secrets = 0
  return installFakeBackend([
    { method: 'GET', match: /^\/integrations\/providers$/, handler: () => ({ items: [PROVIDER] }) },
    {
      method: 'GET',
      match: /^\/integrations\/connections$/,
      handler: () => ({ items: connected ? [CONNECTION] : [], nextCursor: null, total: 0, totalIsEstimate: false }),
    },
    { method: 'POST', match: /^\/integrations\/connections\/conn-1\/test$/, handler: () => CONNECTION },
    {
      method: 'POST',
      match: /^\/integrations\/connections$/,
      handler: () => {
        creates += 1
        if (failFirstCreate && creates === 1) return unavailable()
        return { __status: 201, body: CONNECTION }
      },
    },
    {
      method: 'PUT',
      match: /^\/integrations\/connections\/conn-1\/secrets\/client_secret$/,
      handler: () => {
        secrets += 1
        if (dropSecret) throw new TypeError('Failed to fetch')
        if (failFirstSecret && secrets === 1) return unavailable()
        return { slot: 'client_secret', rotatedAt: null }
      },
    },
  ])
}

const keysTo = (backend: ReturnType<typeof install>, pattern: RegExp) =>
  backend.callsTo(pattern, 'POST').map((call) => call.headers.get('Idempotency-Key'))

async function connect(user: ReturnType<typeof userEvent.setup>) {
  const dialog = await screen.findByRole('dialog')
  const secret = within(dialog).getByLabelText(i18n.t('integrationEnums.secretSlot.client_secret', 'client_secret'))
  await user.clear(secret)
  await user.type(secret, 's3cret')
  await user.click(within(dialog).getByRole('button', { name: i18n.t('integrationsList.actions.connect') }))
}

afterEach(() => cleanup())

describe('IntegrationDealerView — one Idempotency-Key per submission (KAN-266)', () => {
  it('two connection tests in a row are two submissions, each under its own key', async () => {
    const user = userEvent.setup()
    const backend = install()
    renderWithProviders(<IntegrationDealerView />)

    const test = await screen.findByRole('button', { name: i18n.t('integrationsList.actions.test') })
    await user.click(test)
    await waitFor(() => expect(keysTo(backend, /\/test$/)).toHaveLength(1))
    await user.click(test)
    await waitFor(() => expect(keysTo(backend, /\/test$/)).toHaveLength(2))

    const [first, second] = keysTo(backend, /\/test$/)
    expect(first).toBeTruthy()
    expect(second).toBeTruthy()
    expect(second).not.toBe(first)
  })

  it('a failed secret write after the create is said as such and never creates a second time (KAN-603)', async () => {
    const user = userEvent.setup()
    const backend = install({ connected: false, failFirstSecret: true })
    renderWithProviders(<IntegrationDealerView />)

    await user.click(await screen.findByRole('button', { name: i18n.t('integrationsList.actions.connect') }))
    await connect(user)
    const alert = await within(screen.getByRole('dialog')).findByRole('alert')
    expect(alert).toHaveTextContent(
      i18n.t('integrationsList.connectModal.secretFailed', {
        reason: i18n.t('integrationsList.connectModal.secretFailedFallback'),
      })
    )
    expect(screen.queryByText(i18n.t('integrationsList.connectError'))).not.toBeInTheDocument()
    expect(keysTo(backend, /^\/integrations\/connections$/)).toHaveLength(1)
  })

  it('a secret write nobody answered is not said to have failed (KAN-1719)', async () => {
    const user = userEvent.setup()
    install({ connected: false, dropSecret: true })
    renderWithProviders(<IntegrationDealerView />)

    await user.click(await screen.findByRole('button', { name: i18n.t('integrationsList.actions.connect') }))
    await connect(user)
    const alert = await within(screen.getByRole('dialog')).findByRole('alert')
    expect(alert).toHaveTextContent(i18n.t('common.noAnswer.write'))
    expect(alert).not.toHaveTextContent(i18n.t('integrationsList.connectModal.secretFailed', { reason: '' }).trim())
  })

  it('reopening the connect dialog after a failure gets a new key', async () => {
    const user = userEvent.setup()
    const backend = install({ connected: false, failFirstCreate: true })
    renderWithProviders(<IntegrationDealerView />)

    const open = await screen.findByRole('button', { name: i18n.t('integrationsList.actions.connect') })
    await user.click(open)
    await connect(user)
    await screen.findByText(i18n.t('integrationsList.connectError'))
    await user.click(within(screen.getByRole('dialog')).getByRole('button', { name: i18n.t('common.cancel') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    await user.click(screen.getByRole('button', { name: i18n.t('integrationsList.actions.connect') }))
    await connect(user)
    await waitFor(() => expect(keysTo(backend, /^\/integrations\/connections$/)).toHaveLength(2))

    const [first, reopened] = keysTo(backend, /^\/integrations\/connections$/)
    expect(first).toBeTruthy()
    expect(reopened).toBeTruthy()
    expect(reopened).not.toBe(first)
  })
})
