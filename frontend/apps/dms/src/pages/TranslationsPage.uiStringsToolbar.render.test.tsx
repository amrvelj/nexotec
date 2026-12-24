// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router-dom'
import { renderWithProviders } from '../test/renderWithProviders'
import i18n from '../i18n'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, installFakeBackend, type FakeBackend, type FakeRequest } from '../test/fakeBackend'
import { TranslationsPage } from './TranslationsPage'

// KAN-1207 (UIR-04, ADR-377, ADR-430): the UI strings on the toolbar line — «Alle» with the catalogue's count and
// the user's own views, the search on the line, «Filter» on every column and «Bearbeitet» (the old switch),
// «Ansicht» and refresh. The server pages the keys and filters only the area and «bearbeitet»: while a filter is set
// the remaining pages load, as for a sort, and the browser narrows the whole result.

// jsdom has no layout: every row is drawn — or, where a test sets `virtualWindow.rows`, only that many, as a short
// screen would, so the grid does not ask for the next page by itself.
const virtualWindow = vi.hoisted(() => ({ rows: Number.POSITIVE_INFINITY }))
vi.mock('@tanstack/react-virtual', () => ({
  useVirtualizer: ({ count, estimateSize }: { count: number; estimateSize: () => number }) => {
    const size = estimateSize()
    return {
      getVirtualItems: () =>
        Array.from({ length: Math.min(count, virtualWindow.rows) }, (_, index) => ({ index, key: index, start: index * size, size })),
      getTotalSize: () => count * size,
      measure: () => {},
    }
  },
}))

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
const all = () => document.querySelector<HTMLElement>('[data-view-tab="all"]')!
const LIST = /^\/platform\/ui-translations$/

type Lang = 'de' | 'fr' | 'it' | 'en'
const value = (namespace: string, key: string, language: Lang, text: string, source = 'bundle_seed') => ({
  id: `${namespace}.${key}-${language}`, namespace, key, language, value: text, seedValue: text, source, version: 1,
  updatedAt: '2026-10-31T10:00:00Z', updatedBy: null,
})
const entry = (namespace: string, key: string, de: string, fr: string, edited = false) => ({
  namespace, key, de: value(namespace, key, 'de', de, edited ? 'platform' : 'bundle_seed'), fr: value(namespace, key, 'fr', fr),
  it: value(namespace, key, 'it', `${de} (it)`), en: value(namespace, key, 'en', `${de} (en)`),
})
// The grid asks for the next page within ten rows of the end: the first page holds twelve, so only a sort or a
// filter asks for the second.
const PAGE_1 = [
  entry('common', 'save', 'Speichern', 'Enregistrer'),
  entry('common', 'cancel', 'Abbrechen', 'Annuler'),
  ...Array.from({ length: 10 }, (_, i) => entry('common', `filler${i}`, `Text ${i}`, `Texte ${i}`)),
]
const PAGE_2 = [entry('shell', 'nav.business', 'Betrieb', 'Entreprise', true)]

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
    {
      method: 'GET',
      match: LIST,
      handler: (req: FakeRequest) => {
        // The server's own narrowing: the area and «bearbeitet»; two pages unless narrowed.
        const namespace = req.params.get('namespace')
        const edited = req.params.get('edited') === 'true'
        const narrowed = [...PAGE_1, ...PAGE_2].filter((e) => (!namespace || e.namespace === namespace) && (!edited || e.de.source === 'platform'))
        if (namespace || edited) return { items: narrowed, nextCursor: null, total: narrowed.length, totalIsEstimate: false }
        if (req.params.get('limit') === '1') return { items: PAGE_1.slice(0, 1), nextCursor: 'x', total: 13, totalIsEstimate: false }
        return req.params.get('cursor') === 'page-2'
          ? { items: PAGE_2, nextCursor: null, total: 13, totalIsEstimate: false }
          : { items: PAGE_1, nextCursor: 'page-2', total: 13, totalIsEstimate: false }
      },
    },
    { method: 'GET', match: /^\/platform\/ui-translations\/namespaces$/, handler: () => ({ items: ['common', 'shell'] }) },
    { method: 'GET', match: /^\/platform\/ui-translations\/missing$/, handler: () => ({ items: [] }) },
  ])
}

function renderPage(route = '/platform/translations') {
  return renderWithProviders(
    <Routes>
      <Route path="/platform/translations" element={<><TranslationsPage /><LocationProbe /></>} />
    </Routes>,
    { route },
  )
}
const table = () => screen.findByRole('table', { name: 'UI-Texte' })
const secondPageAsked = (backend: FakeBackend) => backend.callsTo(LIST, 'GET').some((c) => c.params.get('cursor') === 'page-2')

afterEach(() => {
  cleanup()
  window.localStorage.clear()
  virtualWindow.rows = Number.POSITIVE_INFINITY
})

describe('UI-Texte on the toolbar line (KAN-1207)', () => {
  it('«Alle» with the catalogue\'s count, current; the search on the line; the old switches and «Spalten» are gone', async () => {
    serve()
    renderPage()
    await within(await table()).findByText('common.save')

    await waitFor(() => expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('translations.views.all'), shown: '13' })))
    expect(all()).toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelector('[data-grid-toolbar] input')).toHaveAttribute('placeholder', t('translations.search.placeholder'))
    expect(screen.queryByRole('checkbox', { name: 'Nur bearbeitete' })).toBeNull()
    expect(screen.queryByRole('textbox', { name: 'Bereich' })).toBeNull()
  })

  it('a language filter loads the remaining pages and narrows the whole result in the browser', async () => {
    const user = userEvent.setup()
    virtualWindow.rows = 1
    const backend = serve()
    renderPage()
    const grid = await table()
    await within(grid).findByText('common.save')
    expect(secondPageAsked(backend)).toBe(false)

    await user.click(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('translations.languages.fr') }) }))
    const dialog = await screen.findByRole('dialog')
    await user.type(within(dialog).getByRole('textbox'), 'Entre')
    // The one key that matches is on the second page: it is read, and the first page's keys leave.
    await waitFor(() => expect(secondPageAsked(backend)).toBe(true))
    expect(await within(grid).findByText('shell.nav.business')).toBeInTheDocument()
    await waitFor(() => expect(within(grid).queryByText('common.save')).toBeNull())
    // «Alle» keeps counting the catalogue, and is no longer current.
    expect(all()).toHaveAttribute('aria-label', t('common.gridToolbar.viewWithCount', { label: t('translations.views.all'), shown: '13' }))
    await waitFor(() => expect(all()).toHaveAttribute('aria-pressed', 'false'))
  })

  it('the area and «Bearbeitet» are sent to the server, which narrows first', async () => {
    const backend = serve()
    const filters = JSON.stringify([
      { id: 'a', fieldId: 'namespace', type: 'select', condition: 'is', value: 'shell' },
      { id: 'b', fieldId: 'edited', type: 'select', condition: 'is', value: 'yes' },
    ])
    renderPage(`/platform/translations?filters=${encodeURIComponent(filters)}`)
    expect(await within(await table()).findByText('shell.nav.business')).toBeInTheDocument()
    await waitFor(() =>
      expect(backend.callsTo(LIST, 'GET').some((c) => c.params.get('namespace') === 'shell' && c.params.get('edited') === 'true')).toBe(true),
    )
    expect(within(await table()).queryByText('common.save')).toBeNull()
  })

  it('an own view whose filter the grid does not offer is no tab\'s (ADR-102)', async () => {
    window.localStorage.setItem(
      'dms.preferences.views.platform.translations.uiStrings',
      JSON.stringify({ schemaVersion: 1, views: [{ id: 'v-old', name: 'Alt', snapshot: { filters: [{ id: 'p', fieldId: 'retired', type: 'text', condition: 'equals', value: 'x' }] } }] }),
    )
    const user = userEvent.setup()
    serve()
    renderPage()
    await within(await table()).findByText('common.save')

    await user.click(screen.getByRole('button', { name: /^Alt/ }))
    await waitFor(() =>
      expect(Array.from(document.querySelectorAll('[data-view-tab]')).filter((el) => el.getAttribute('aria-pressed') === 'true')).toEqual([]),
    )
  })

  it('refresh reads the keys again', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderPage()
    await within(await table()).findByText('common.save')
    const before = backend.callsTo(LIST, 'GET').length

    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(backend.callsTo(LIST, 'GET').length).toBeGreaterThan(before))
  })
})
