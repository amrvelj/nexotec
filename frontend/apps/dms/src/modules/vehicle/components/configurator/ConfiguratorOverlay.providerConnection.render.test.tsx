// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { detailsNotLoaded, detailsPresent } from '../../test/catalogueDetails'
import { installFakeBackend, type FakeRoute } from '../../../../test/fakeBackend'
import { catalogueVariant, configurationRead } from '../../test/configuratorFixtures'
import type { CatalogueSpecificationRead } from '../../../../api/types'
import { ConfiguratorOverlay } from './ConfiguratorOverlay'

// KAN-1030 (Anto, 2026-12-15, option B): at a Betrieb with no enabled auto-i-dat
// connection the configurator shows ONE notice at the top — «Kein auto-i-dat-Zugang —
// Katalogdaten werden für diesen Betrieb nicht geladen; Einrichtung unter Integrationen»
// — with «Integrationen» a link only for the Betriebs-Admin (KAN-987), and no tab
// promises a load that cannot come. With a connection nothing changes (ADR-123, KAN-982).
// The German text is written out, so a missing key fails here.

vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () => Array.from({ length: count }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

function spec(over: Partial<CatalogueSpecificationRead>): CatalogueSpecificationRead {
  return {
    hasCatalogueMatch: true,
    hasProviderConnection: false,
    packagesAvailable: false,
    imagesAvailable: false,
    dealerCanUploadImages: true,
    details: detailsNotLoaded,
    options: [],
    colours: [],
    tyreSpecs: [],
    images: [],
    optionRelations: [],
    ...over,
  }
}

function routes(specification: CatalogueSpecificationRead, { manager = false } = {}): FakeRoute[] {
  const shadowed: FakeRoute[] = manager
    ? [
        {
          method: 'GET',
          match: /\/auth\/me$/,
          handler: () => ({
            user: {
              id: 'user-1', dealershipId: 'dealership-1', firstName: 'Test', lastName: 'Admin', email: 'admin@example.ch',
              phone: null, role: 'sales', accessRoles: ['sales'], isDealerManager: false, employmentStatus: 'active',
              authIdentityId: 'auth-1', status: 'active', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
            },
            activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG', status: 'active' },
            memberships: [],
            entitlements: ['sales'],
            isActiveDealershipManager: true,
          }),
        },
      ]
    : []
  return [
    ...shadowed,
    { method: 'GET', match: /^\/catalogue\/variants\/v1$/, handler: () => catalogueVariant() },
    { method: 'GET', match: /\/catalogue\/variants\/v1\/specification$/, handler: () => specification },
    { method: 'GET', match: /\/reference-data\//, handler: () => ({ items: [], nextCursor: null }) },
  ]
}

function open() {
  renderWithProviders(<ConfiguratorOverlay allowedModes={['build']} existing={configurationRead()} onCommitted={vi.fn()} onClose={vi.fn()} />)
}

const tab = (name: string) => screen.findByText(i18n.t(`configurator.sections.${name}`))

afterEach(async () => {
  await i18n.changeLanguage('de')
})

describe('ConfiguratorOverlay — a Betrieb without an auto-i-dat connection (KAN-1030)', () => {
  it('says it once, at the top, and «Integrationen» is no link for a user without the Betriebs-Admin flag', async () => {
    installFakeBackend(routes(spec({})))
    open()

    const banner = await screen.findByTestId('provider-connection-banner')
    expect(banner).toHaveTextContent('Kein auto-i-dat-Zugang')
    expect(banner).toHaveTextContent('Katalogdaten werden für diesen Betrieb nicht geladen; Einrichtung unter Integrationen.')
    expect(screen.queryByTestId('provider-connection-banner-link')).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Integrationen' })).not.toBeInTheDocument()
  })

  it('links «Integrationen» to Verwaltung › Erweitert › Integrationen for the active Betrieb’s Betriebs-Admin', async () => {
    installFakeBackend(routes(spec({}), { manager: true }))
    open()

    const link = await screen.findByRole('link', { name: 'Integrationen' })
    expect(link).toHaveAttribute('href', '/administration/advanced/integrations')
  })

  it('no tab promises a load: options, colours, tyres, images and the energy label stay quiet', async () => {
    const user = userEvent.setup()
    installFakeBackend(routes(spec({})))
    open()
    await screen.findByTestId('provider-connection-banner')

    for (const section of ['options', 'colour', 'images', 'summary']) {
      await user.click(await tab(section))
      expect(screen.queryByText(i18n.t('configurator.details.notLoaded.title'))).not.toBeInTheDocument()
      expect(screen.queryByText(i18n.t('configurator.details.typeApprovalRequired.title'))).not.toBeInTheDocument()
      expect(screen.queryByText(i18n.t('configurator.images.unavailable.title'))).not.toBeInTheDocument()
      expect(screen.queryByTestId(/^detail-state-/)).not.toBeInTheDocument()
      // The banner stays above the tabs and is the one «Kein auto-i-dat-Zugang» on the page.
      expect(screen.getAllByText('Kein auto-i-dat-Zugang')).toHaveLength(1)
    }
    await screen.findByTestId('configuration-summary-card')
  })

  it('says it in French, Italian and English too', async () => {
    for (const [lng, title, body] of [
      ['fr', "Pas d'accès auto-i-dat", 'Les données du catalogue ne sont pas chargées pour cette entreprise ; configuration sous Intégrations.'],
      ['it', 'Nessun accesso auto-i-dat', 'I dati del catalogo non vengono caricati per questa azienda; configurazione in Integrazioni.'],
      ['en', 'No auto-i-dat access', 'Catalogue data is not loaded for this business; set up under Integrations.'],
    ] as const) {
      await i18n.changeLanguage(lng)
      installFakeBackend(routes(spec({})))
      const { unmount } = renderWithProviders(
        <ConfiguratorOverlay allowedModes={['build']} existing={configurationRead()} onCommitted={vi.fn()} onClose={vi.fn()} />,
      )
      const banner = await screen.findByTestId('provider-connection-banner')
      expect(banner).toHaveTextContent(title)
      expect(banner).toHaveTextContent(body)
      unmount()
    }
  })
})

describe('ConfiguratorOverlay — with an auto-i-dat connection nothing changes (ADR-123, KAN-982)', () => {
  it('shows no banner, and a detail never asked still reads «Noch nicht geladen»', async () => {
    const user = userEvent.setup()
    installFakeBackend(routes(spec({ hasProviderConnection: true, details: { ...detailsPresent, options: { state: 'notLoaded' } } })))
    open()

    await user.click(await tab('options'))
    expect(await screen.findByTestId('detail-state-options')).toHaveTextContent('Noch nicht geladen')
    expect(screen.queryByTestId('provider-connection-banner')).not.toBeInTheDocument()
  })
})
