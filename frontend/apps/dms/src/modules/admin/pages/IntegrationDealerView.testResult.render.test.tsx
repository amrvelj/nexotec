// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import type { components } from '../../../api/schema'
import type { IntegrationConnectionRead, IntegrationProviderRead } from '../../../api/types'
import de from '../../../i18n/locales/de'
import en from '../../../i18n/locales/en'
import fr from '../../../i18n/locales/fr'
import italian from '../../../i18n/locales/it'
import { IntegrationDealerView } from './IntegrationDealerView'

// KAN-918 — «Verbindung testen» answered nothing on screen: no progress while the login, the
// vocabulary and six probes ran, no result after. Now the button is busy while the request is in
// flight, the card says how the test ended, and every licence option shows its last probe — a
// refusal as «Nicht prüfbar», never as «nicht im Vertrag». The platform grid's dialog, where Nexotec
// staff read the provider's answer too: `IntegrationPlatformView.rowMenu.render.test.tsx`.
// KAN-1637 — a dealer reads no HTTP status and no English sentence of ours: a failed test says what
// failed and what to do, right after it and whenever the card is opened with the badge «Fehler».

type ConnectionFailure = components['schemas']['ConnectionFailure']

const PROVIDER = {
  id: 'prov-1', providerCode: 'auto_i_dat', displayName: 'auto-i-dat', category: 'vehicle_data', authType: 'oauth2_user_enrollment',
  capabilityCodes: [], requiredConfigKeys: [], requiredSecretSlots: ['client_secret'], supportsSandbox: true, platformOnly: false,
  docsUrl: null, version: 1,
} as unknown as IntegrationProviderRead

const PROBED_AT = '2026-12-03T09:00:00Z'
const CONNECTION = {
  id: 'conn-1', providerId: 'prov-1', providerCode: 'auto_i_dat', displayName: 'auto-i-dat Test', environment: 'sandbox',
  status: 'connected', enabled: true, config: {}, lastVerifiedAt: null, lastError: null, lastFailure: null, version: 1, entitlementProbes: [],
  tenantId: 'tenant-1', scope: 'tenant', secretSlots: [], entitlements: [],
} as unknown as IntegrationConnectionRead

const TESTED = {
  ...CONNECTION,
  lastVerifiedAt: PROBED_AT,
  entitlementProbes: [
    { capabilityCode: 'vin', outcome: 'declined', httpStatus: null, providerError: null, probedAt: PROBED_AT },
    { capabilityCode: 'ident_basis', outcome: 'granted', httpStatus: null, providerError: null, probedAt: PROBED_AT },
    { capabilityCode: 'ausstattung', outcome: 'failed', httpStatus: null, providerError: null, probedAt: PROBED_AT },
  ],
} as unknown as IntegrationConnectionRead

const failed = (lastFailure: ConnectionFailure | null) =>
  ({ ...CONNECTION, status: 'error', lastFailure }) as unknown as IntegrationConnectionRead

function install(answer: () => unknown, before: IntegrationConnectionRead = CONNECTION) {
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
      handler: () => ({ items: [tested ? TESTED : before], nextCursor: null, total: 1, totalIsEstimate: false }),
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
      t('integrationsList.probes.declined'),
      t('integrationsList.probes.declinedAdvice'), t('integrationsList.probes.failedAdvice'),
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

    // By its words: the Business Profile section below the cards has an alert of its own here.
    expect(await screen.findByText(t('integrationsList.testFailed'))).toBeInTheDocument()
  })
})

describe('IntegrationDealerView — a failed test says what failed and what to do (KAN-1637)', () => {
  it('right after the test', async () => {
    const user = userEvent.setup()
    const backend = install(() => failed('credentials_refused'))
    renderWithProviders(<IntegrationDealerView />)

    await user.click(await screen.findByRole('button', { name: t('integrationsList.actions.test') }))
    backend.release()

    const outcome = await screen.findByRole('status')
    expect(outcome).toHaveTextContent(t('integrationEnums.connectionStatus.error'))
    expect(outcome).toHaveTextContent(t('integrationsList.failures.credentials_refused'))
  })

  it('and on the card opened later, where the badge alone said «Fehler»', async () => {
    install(() => TESTED, failed('no_answer'))
    renderWithProviders(<IntegrationDealerView />)

    expect(await screen.findByText(t('integrationsList.failures.no_answer'))).toBeInTheDocument()
  })

  it('a failure from before the reason was recorded asks for a new test', async () => {
    install(() => TESTED, failed(null))
    renderWithProviders(<IntegrationDealerView />)

    expect(await screen.findByText(t('integrationsList.failures.not_recorded'))).toBeInTheDocument()
  })

  it('a connection that works says nothing of the kind', async () => {
    install(() => TESTED)
    renderWithProviders(<IntegrationDealerView />)

    await screen.findByRole('button', { name: t('integrationsList.actions.test') })
    expect(screen.queryByText(t('integrationsList.failures.not_recorded'))).not.toBeInTheDocument()
  })

  it('a marketplace has no test, and the refusal says how the dealer learns that it works', async () => {
    const user = userEvent.setup()
    const details = { reason: 'connection_test_not_available', providerCode: 'autoscout24' }
    const backend = install(() => status(409, { error: { code: 'conflict', message: 'Connection testing is not available.', details } }))
    renderWithProviders(<IntegrationDealerView />)

    await user.click(await screen.findByRole('button', { name: t('integrationsList.actions.test') }))
    backend.release()

    expect(await screen.findByText(t('apiRefusal.reasons.connection_test_not_available'))).toBeInTheDocument()
  })

  // One sentence per kind the API can state: a new member of the enum fails the build here.
  const KINDS: Record<ConnectionFailure | 'not_recorded', true> = {
    credentials_refused: true,
    user_limit_reached: true,
    account_limit_reached: true,
    setup_incomplete: true,
    member_required: true,
    request_declined: true,
    details_not_recognised: true,
    no_answer: true,
    paused: true,
    test_access_only: true,
    switched_off: true,
    other: true,
    not_recorded: true,
  }

  it.each(Object.entries({ de, fr, it: italian, en }))('has a sentence of its own for every reason (%s), none with a status code', (_language, bundle) => {
    const sentences: Record<string, string> = bundle.integrationsList.failures
    expect(Object.keys(sentences).sort()).toEqual(Object.keys(KINDS).sort())
    expect(new Set(Object.values(sentences)).size).toBe(Object.keys(KINDS).length)
    for (const sentence of Object.values(sentences)) expect(sentence).not.toMatch(/HTTP|\d{3}|API|Token|Timeout/i)
  })
})
