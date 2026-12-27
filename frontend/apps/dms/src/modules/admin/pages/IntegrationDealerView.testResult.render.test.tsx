// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import type { IntegrationConnectionRead, IntegrationProviderRead } from '../../../api/types'
import { IntegrationDealerView } from './IntegrationDealerView'

// KAN-918 — «Verbindung testen» answered nothing on screen: no progress while the login, the
// vocabulary and six probes ran, no result after. Now the button is busy while the request is in
// flight, the card says how the test ended, and every licence option shows its last probe — a
// refusal as «Nicht prüfbar» with the provider's answer, never as «nicht im Vertrag». The platform
// grid's dialog: `IntegrationPlatformView.rowMenu.render.test.tsx`.

const PROVIDER = {
  id: 'prov-1', providerCode: 'auto_i_dat', displayName: 'auto-i-dat', category: 'vehicle_data', authType: 'oauth2_user_enrollment',
  capabilityCodes: [], requiredConfigKeys: [], requiredSecretSlots: ['client_secret'], supportsSandbox: true, platformOnly: false,
  docsUrl: null, version: 1,
} as unknown as IntegrationProviderRead

const PROBED_AT = '2026-12-03T09:00:00Z'
const CONNECTION = {
  id: 'conn-1', providerId: 'prov-1', providerCode: 'auto_i_dat', displayName: 'auto-i-dat Test', environment: 'sandbox',
  status: 'connected', enabled: true, config: {}, lastVerifiedAt: null, lastError: null, version: 1, entitlementProbes: [],
  tenantId: 'tenant-1', scope: 'tenant', secretSlots: [], entitlements: [],
} as unknown as IntegrationConnectionRead

const TESTED = {
  ...CONNECTION,
  lastVerifiedAt: PROBED_AT,
  entitlementProbes: [
    { capabilityCode: 'vin', outcome: 'declined', httpStatus: 403, providerError: 'Forbidden', probedAt: PROBED_AT },
    { capabilityCode: 'ident_basis', outcome: 'granted', httpStatus: null, providerError: null, probedAt: PROBED_AT },
    { capabilityCode: 'ausstattung', outcome: 'failed', httpStatus: null, providerError: null, probedAt: PROBED_AT },
  ],
} as unknown as IntegrationConnectionRead

function install(answer: () => unknown) {
  let tested = false
  let release: () => void = () => {}
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  installFakeBackend([
    { method: 'GET', match: /^\/integrations\/providers$/, handler: () => ({ items: [PROVIDER] }) },
    {
      method: 'GET',
      match: /^\/integrations\/connections$/,
      handler: () => ({ items: [tested ? TESTED : CONNECTION], nextCursor: null, total: 1, totalIsEstimate: false }),
    },
    {
      method: 'POST',
      match: /^\/integrations\/connections\/conn-1\/test$/,
      handler: async () => {
        await held
        const body = answer()
        tested = true
        return body
      },
    },
  ])
  return { release: () => release() }
}

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

afterEach(() => cleanup())

describe('IntegrationDealerView — «Verbindung testen» says what it is doing and what it found (KAN-918)', () => {
  it('is busy while the test is in flight, then names the outcome and every licence option', async () => {
    const user = userEvent.setup()
    const backend = install(() => TESTED)
    renderWithProviders(<IntegrationDealerView />)

    const button = await screen.findByRole('button', { name: t('integrationsList.actions.test') })
    expect(screen.queryByRole('group', { name: t('integrationsList.probes.title') })).not.toBeInTheDocument()
    await user.click(button)
    await waitFor(() => expect(button).toHaveAttribute('data-loading', 'true'))
    expect(button).toBeDisabled()

    backend.release()

    const outcome = await screen.findByRole('status')
    expect(outcome).toHaveTextContent(t('integrationsList.testDone'))
    const options = await screen.findByRole('group', { name: t('integrationsList.probes.title') })
    const rows = within(options).getAllByText(/./).map((node) => node.textContent)
    expect(rows).toEqual([
      t('integrationsList.probes.title'),
      t('integrationsList.probes.options.ident_basis'), t('integrationsList.probes.granted'),
      t('integrationsList.probes.options.ausstattung'), t('integrationsList.probes.failed'),
      t('integrationsList.probes.options.vin'),
      t('integrationsList.probes.declinedWith', { answer: 'HTTP 403 · Forbidden' }),
    ])
    expect(options).not.toHaveTextContent(/nicht im Vertrag/i)
    await waitFor(() => expect(button).not.toHaveAttribute('data-loading'))
  })

  it('a refused test is said in words on the card', async () => {
    const user = userEvent.setup()
    const backend = install(() => status(503, { error: { code: 'unavailable', message: 'Service unavailable', details: null } }))
    renderWithProviders(<IntegrationDealerView />)

    await user.click(await screen.findByRole('button', { name: t('integrationsList.actions.test') }))
    backend.release()

    expect(await screen.findByRole('alert')).toHaveTextContent(/\S/)
  })
})
