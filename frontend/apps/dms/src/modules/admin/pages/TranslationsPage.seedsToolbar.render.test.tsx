// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router-dom'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { mirrorKey } from '../../../test/SignedIn'
import i18n from '../../../i18n'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeBackend } from '../../../test/fakeBackend'
import { TranslationsPage } from './TranslationsPage'

// KAN-1207 (UIR-04, ADR-377): the standard-text templates on the toolbar line — «Alle» with the templates the search
// leaves and the user's own views, the search on the line, «Filter» on every column (the category, which the old
// picker held, among them), «Ansicht» and refresh. The library is read whole and filtered in the browser (ADR-338).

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

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const all = () => document.querySelector<HTMLElement>('[data-view-tab="all"]')!
const LIST = /^\/platform\/standard-text-seeds$/

type Lang = 'de' | 'fr' | 'it' | 'en'
const seed = (language: Lang, title: string) => ({
  id: `${title}-${language}`, language, title, body: 'Text', shippedTitle: title, shippedBody: 'Text', edited: false, active: true,
  version: 1, updatedAt: '2026-10-31T10:00:00Z', updatedBy: null,
})
const template = (code: string, category: string, appliesTo: string, slot: string, de: string) => ({
  code, category, appliesTo, slot, de: seed('de', de), fr: seed('fr', `${de} (fr)`), it: seed('it', `${de} (it)`), en: seed('en', `${de} (en)`),
})
const ITEMS = [
  template('offer.footer.validity', 'document', 'offer', 'footer', 'Gültigkeit der Offerte'),
  template('email.offer_sent', 'email', 'offer', 'body', 'Offerte versandt'),
  template('sms.vehicle_ready', 'sms', 'vehicle_ready', 'body', 'Fahrzeug abholbereit'),
]

function LocationProbe() {
  return <span data-testid="location">{useLocation().search}</span>
}

function serve(): FakeBackend {
  return installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'u-1', firstName: 'Pia', lastName: 'Plattform', email: 'pia@nexotec.ch', accessRoles: ['platform_admin'], isDealerManager: false },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: ALL_GATED_CAPABILITIES,
      }),
    },
    { method: 'GET', match: LIST, handler: () => ({ items: ITEMS }) },
  ])
}

function renderPage(route = '/platform/content/translations?source=standardTexts') {
  return renderWithProviders(
    <Routes>
      <Route path="/platform/content/translations" element={<><TranslationsPage /><LocationProbe /></>} />
    </Routes>,
    { route },
  )
}
const table = () => screen.findByRole('table', { name: t('translations.seeds.gridLabel') })

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('Standardtext-Vorlagen on the toolbar line (KAN-1207)', () => {
  it('«Alle» with the templates, current; the search on the line; the old category picker and «Spalten» are gone', async () => {
    serve()
    renderPage()
    await within(await table()).findByText('offer.footer.validity')

    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('translations.seeds.views.all'), shown: '3' })))
    expect(all()).toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelector('[data-grid-toolbar] input')).toHaveAttribute('placeholder', t('translations.seeds.search.placeholder'))
    expect(screen.queryByRole('textbox', { name: 'Kategorie' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Spalten' })).toBeNull()
  })

  it('the category filters in the browser, without asking the API again; «Alle» keeps counting', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderPage()
    const grid = await table()
    await within(grid).findByText('offer.footer.validity')
    const reads = backend.callsTo(LIST, 'GET').length

    await user.click(screen.getByRole('button', { name: t('common.gridToolbar.filter') }))
    await user.click(await screen.findByRole('button', { name: new RegExp(`^${t('translations.seeds.columns.category')}`) }))
    await user.click(await screen.findByLabelText(t('standardTexts.category.email')))
    await waitFor(() => expect(within(grid).queryByText('offer.footer.validity')).toBeNull())
    expect(within(grid).getByText('email.offer_sent')).toBeInTheDocument()
    expect(within(grid).queryByText('sms.vehicle_ready')).toBeNull()
    expect(backend.callsTo(LIST, 'GET').length).toBe(reads)
    expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('translations.seeds.views.all'), shown: '3' }))
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('filters='))
  })

  it('a language heading filters the titles in the browser', async () => {
    const user = userEvent.setup()
    serve()
    renderPage()
    const grid = await table()
    await within(grid).findByText('offer.footer.validity')

    await user.click(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('translations.languages.de') }) }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox'), 'abholbereit')
    await waitFor(() => expect(within(grid).queryByText('offer.footer.validity')).toBeNull())
    expect(within(grid).getByText('sms.vehicle_ready')).toBeInTheDocument()
  })

  it('an own view whose filter the grid does not offer is no tab\'s (ADR-102)', async () => {
    window.localStorage.setItem(
      mirrorKey('dms.preferences.views.platform.translations.standardTextSeeds', 'u-1'),
      JSON.stringify({ schemaVersion: 1, views: [{ id: 'v-old', name: 'Alt', snapshot: { filters: [{ id: 'p', fieldId: 'retired', type: 'text', condition: 'equals', value: 'x' }] } }] }),
    )
    const user = userEvent.setup()
    serve()
    renderPage()
    await within(await table()).findByText('offer.footer.validity')

    await user.click(screen.getByRole('button', { name: /^Alt/ }))
    await waitFor(() =>
      expect(Array.from(document.querySelectorAll('[data-view-tab]')).filter((el) => el.getAttribute('aria-pressed') === 'true')).toEqual([]),
    )
  })

  it('refresh reads the templates again', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderPage()
    await within(await table()).findByText('offer.footer.validity')
    const before = backend.callsTo(LIST, 'GET').length

    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(backend.callsTo(LIST, 'GET').length).toBeGreaterThan(before))
  })
})
