// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import type { IntegrationConnectionRead, IntegrationProviderRead } from '../../../api/types'
import { IntegrationDealerView } from './IntegrationDealerView'

// KAN-217 PR-8 (Anto, 2026-12-11, Q2 option 1) — WhatsApp's delivery reports:
// the Connect dialog asks for the Meta App Secret (optional), then shows the
// webhook URL and the verify token to copy into the Meta app; the card says
// whether the reports are set up and keeps both values.

const WEBHOOK = 'https://dms.invented.example/v1/integrations/messaging/conn-wa/meta-webhook'
const VERIFY = 'invented-verify-token-kan217-pr8-0123456789'

const META = {
  id: 'prov-wa', providerCode: 'meta_whatsapp', displayName: 'WhatsApp Business (Meta)', category: 'messaging',
  authType: 'bearer_token', capabilityCodes: ['messaging_send'], requiredConfigKeys: ['phoneNumberId'],
  requiredSecretSlots: ['access_token'], optionalSecretSlots: ['app_secret'], supportsSandbox: false,
  platformOnly: false, docsUrl: null, version: 1,
} as unknown as IntegrationProviderRead
const TWILIO = {
  ...META, id: 'prov-sms', providerCode: 'twilio', displayName: 'Twilio (SMS)', requiredConfigKeys: ['accountSid'],
  requiredSecretSlots: ['api_key'], optionalSecretSlots: [],
} as unknown as IntegrationProviderRead

function connection(overrides: Record<string, unknown>): IntegrationConnectionRead {
  return {
    id: 'conn-wa', providerId: 'prov-wa', providerCode: 'meta_whatsapp', scope: 'tenant', tenantId: 't1',
    displayName: 'WhatsApp Business (Meta)', environment: 'production', config: { phoneNumberId: '100000000000017' },
    enabled: true, status: 'not_configured', lastVerifiedAt: null, lastError: null, expiresAt: null, rotatedAt: null,
    accountIdentifier: '100000000000017', locationId: null, locationLabel: null, locationBindable: false,
    secretSlots: [{ slot: 'access_token', rotatedAt: null }], entitlements: [], entitlementProbes: [],
    deliveryReports: { ready: false, webhookUrl: WEBHOOK, verifyToken: VERIFY, appSecretSet: false },
    version: 1, createdAt: '2026-12-11T10:00:00Z', updatedAt: '2026-12-11T10:00:00Z',
    ...overrides,
  } as unknown as IntegrationConnectionRead
}

const page = (items: unknown[]) => ({ items, nextCursor: null, total: items.length, totalIsEstimate: false })

afterEach(() => cleanup())

describe('IntegrationDealerView — WhatsApp delivery reports (KAN-217 PR-8)', () => {
  it('asks for the optional App Secret on connect, then shows the webhook URL and the verify token to copy', async () => {
    const user = userEvent.setup()
    const created = connection({})
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/integrations\/providers$/, handler: () => ({ items: [META] }) },
      { method: 'GET', match: /^\/integrations\/connections$/, handler: () => page([]) },
      { method: 'POST', match: /^\/integrations\/connections$/, handler: () => ({ __status: 201, body: created }) },
      { method: 'PUT', match: /\/secrets\/(access_token|app_secret)$/, handler: () => ({ slot: 'x', rotatedAt: null }) },
      {
        method: 'GET', match: /^\/integrations\/connections\/conn-wa$/,
        handler: () => connection({ deliveryReports: { ready: true, webhookUrl: WEBHOOK, verifyToken: VERIFY, appSecretSet: true } }),
      },
    ])
    renderWithProviders(<IntegrationDealerView />)

    await user.click(await screen.findByRole('button', { name: i18n.t('integrationsList.actions.connect') }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(i18n.t('integrationsList.deliveryReports.appSecretHint'))).toBeInTheDocument()
    await user.type(within(dialog).getByLabelText(i18n.t('integrationEnums.configKey.phoneNumberId')), '100000000000017')
    await user.type(within(dialog).getByLabelText(i18n.t('integrationEnums.secretSlot.access_token')), 'invented-token')
    await user.type(within(dialog).getByLabelText(new RegExp(i18n.t('integrationEnums.secretSlot.app_secret'))), 'invented-app-secret')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('integrationsList.actions.connect') }))

    const setup = await screen.findByRole('dialog', { name: i18n.t('integrationsList.deliveryReports.title', { provider: META.displayName }) })
    expect(backend.callsTo(/\/secrets\/app_secret$/, 'PUT')[0].body).toEqual({ secretValue: 'invented-app-secret' })
    expect(within(setup).getByLabelText(i18n.t('integrationsList.deliveryReports.webhookUrl'))).toHaveValue(WEBHOOK)
    expect(within(setup).getByLabelText(i18n.t('integrationsList.deliveryReports.verifyToken'))).toHaveValue(VERIFY)
    expect(within(setup).getByText(i18n.t('integrationsList.deliveryReports.metaSteps'))).toBeInTheDocument()
    expect(within(setup).getByText(new RegExp(i18n.t('integrationsList.deliveryReports.ready')))).toBeInTheDocument()
    expect(within(setup).queryByDisplayValue('invented-app-secret')).toBeNull()

    await user.click(within(setup).getByRole('button', { name: i18n.t('integrationsList.deliveryReports.done') }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('connects without the App Secret and sends none', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/integrations\/providers$/, handler: () => ({ items: [META] }) },
      { method: 'GET', match: /^\/integrations\/connections$/, handler: () => page([]) },
      { method: 'POST', match: /^\/integrations\/connections$/, handler: () => ({ __status: 201, body: connection({}) }) },
      { method: 'PUT', match: /\/secrets\/access_token$/, handler: () => ({ slot: 'access_token', rotatedAt: null }) },
      { method: 'GET', match: /^\/integrations\/connections\/conn-wa$/, handler: () => connection({}) },
    ])
    renderWithProviders(<IntegrationDealerView />)

    await user.click(await screen.findByRole('button', { name: i18n.t('integrationsList.actions.connect') }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByLabelText(i18n.t('integrationEnums.secretSlot.access_token')), 'invented-token')
    await user.click(within(dialog).getByRole('button', { name: i18n.t('integrationsList.actions.connect') }))

    const setup = await screen.findByRole('dialog', { name: i18n.t('integrationsList.deliveryReports.title', { provider: META.displayName }) })
    expect(within(setup).getByText(new RegExp(i18n.t('integrationsList.deliveryReports.notSetUp')))).toBeInTheDocument()
    expect(backend.callsTo(/\/secrets\/app_secret$/, 'PUT')).toHaveLength(0)
  })

  it('says on the card whether the reports are set up, keeps the values to copy, and says when they are not available', async () => {
    installFakeBackend([
      { method: 'GET', match: /^\/integrations\/providers$/, handler: () => ({ items: [META, TWILIO] }) },
      {
        method: 'GET', match: /^\/integrations\/connections$/,
        handler: () => page([
          connection({}),
          connection({
            id: 'conn-sms', providerId: 'prov-sms', providerCode: 'twilio', displayName: 'Twilio (SMS)',
            deliveryReports: { ready: false, webhookUrl: null, verifyToken: null, appSecretSet: false },
          }),
        ]),
      },
    ])
    renderWithProviders(<IntegrationDealerView />)

    expect(await screen.findByText(i18n.t('integrationsList.deliveryReports.notSetUp'))).toBeInTheDocument()
    expect(screen.getByText(i18n.t('integrationsList.deliveryReports.unavailable'))).toBeInTheDocument()
    expect(screen.getByDisplayValue(WEBHOOK)).toBeInTheDocument()
    expect(screen.getByDisplayValue(VERIFY)).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: new RegExp(`^${i18n.t('integrationsList.deliveryReports.copy')}`) })).toHaveLength(2)
  })
})
