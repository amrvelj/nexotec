// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { mirrorKey } from '../../../test/SignedIn'
import i18n from '../../../i18n'
import { installFakeBackend, status, type FakeBackend } from '../../../test/fakeBackend'
import { StandardTextsPage } from './StandardTextsPage'

// KAN-1207 (UIR-04, ADR-377): Verwaltung › Standardtexte on the toolbar line — the six categories are its tabs,
// one for one with the tabs the library had, each counting its texts; the user's own views follow, each opening
// the category it was saved on (ADR-416); every column filters in the browser (ADR-338) from «Filter» and its
// heading; «Ansicht» holds the row height and the columns, which «Spalten» held; refresh reads the library again.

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
const tab = (id: string) => document.querySelector<HTMLElement>(`[data-view-tab="${id}"]`)!
const tabLabel = (category: string, count: number) =>
  t('common.gridToolbar.viewWithCount', { label: t(`standardTexts.category.${category}`), shown: String(count) })
const LIBRARY = /\/dealerships\/dealership-1\/standard-texts$/

const row = (overrides: Record<string, unknown>) => ({
  id: 'seed-intro-de', dealershipId: null, locationId: null, scope: 'dealership', code: 'offer.intro.standard', category: 'document',
  appliesTo: 'offer', slot: 'intro', language: 'de', title: 'Einleitung der Offerte', body: 'Vielen Dank.', source: 'platform_seed',
  overriddenFromId: null, seedChanged: false, isDefault: true, active: true, sortOrder: 10, templateApproved: false,
  providerTemplateId: null, version: 1, updatedAt: '2026-10-31T10:00:00Z', ...overrides,
})
const ITEMS = [
  row({}),
  row({ id: 'seed-footer-de', code: 'offer.footer.validity', slot: 'footer', title: 'Gültigkeit der Offerte' }),
  row({ id: 'seed-mail-de', code: 'email.offer_sent', category: 'email', slot: 'body', title: 'Offerte versandt' }),
]

function serve(): FakeBackend {
  return installFakeBackend([
    { method: 'GET', match: LIBRARY, handler: () => ({ items: ITEMS }) },
    { method: 'GET', match: /\/standard-text-registry$/, handler: () => ({ placeholders: [], targets: [] }) },
  ])
}
const table = (name = 'Dokumente') => screen.findByRole('table', { name })

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('Standardtexte on the toolbar line (KAN-1207)', () => {
  it('the six categories are the tabs, each with its count; «Dokumente» current; the old «Spalten» is gone', async () => {
    serve()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })
    await within(await table()).findByText('Einleitung der Offerte')

    await waitFor(() => expect(tab('document')).toHaveAttribute('aria-label', tabLabel('document', 2)))
    expect(tab('document')).toHaveAttribute('aria-pressed', 'true')
    expect(tab('email')).toHaveAttribute('aria-label', tabLabel('email', 1))
    for (const empty of ['sms', 'whatsapp', 'internal_note', 'workshop']) expect(tab(empty)).toHaveAttribute('aria-label', tabLabel(empty, 0))
    expect(screen.queryByRole('button', { name: 'Spalten' })).toBeNull()
    expect(screen.getByRole('button', { name: t('common.gridToolbar.view') })).toBeInTheDocument()
    // The library never searched; the line draws no search box (ADR-418).
    expect(document.querySelector('[data-grid-toolbar] input')).toBeNull()
  })

  it('a tab chooses the category; an empty one keeps the line, so another tab can be chosen', async () => {
    const user = userEvent.setup()
    serve()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })
    await within(await table()).findByText('Einleitung der Offerte')

    await user.click(tab('email'))
    expect(await within(await table('E-Mail')).findByText('Offerte versandt')).toBeInTheDocument()
    expect(tab('email')).toHaveAttribute('aria-pressed', 'true')

    await user.click(tab('sms'))
    expect(await screen.findByText(t('standardTexts.empty'))).toBeInTheDocument()
    await user.click(tab('document'))
    expect(await within(await table()).findByText('Einleitung der Offerte')).toBeInTheDocument()
  })

  it('the «Position» heading filters in the browser; the tab keeps counting every text of its category', async () => {
    const user = userEvent.setup()
    serve()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })
    const grid = await table()
    await within(grid).findByText('Einleitung der Offerte')

    await user.click(screen.getByRole('button', { name: t('common.gridFilter.headingOpen', { column: t('standardTexts.columns.slot') }) }))
    const dialog = await screen.findByRole('dialog')
    await user.click(within(dialog).getByLabelText(t('standardTexts.slot.footer')))
    await waitFor(() => expect(within(grid).queryByText('Einleitung der Offerte')).toBeNull())
    expect(within(grid).getByText('Gültigkeit der Offerte')).toBeInTheDocument()
    expect(tab('document')).toHaveAttribute('aria-label', tabLabel('document', 2))
    expect(await screen.findByRole('button', { name: t('common.gridToolbar.filterWithCount', { count: 1 }) })).toBeInTheDocument()
  })

  it('an own view opens the category it was saved on; one whose filter the grid does not offer is no tab\'s (ADR-102)', async () => {
    // Both views at once: the helper stores one, so the second is written beside it in the same record.
    window.localStorage.setItem(
      mirrorKey('dms.preferences.views.administration.standardTexts.list'),
      JSON.stringify({
        schemaVersion: 1,
        views: [
          { id: 'v-mail', name: 'Mails', snapshot: { scope: 'email', filters: [] } },
          { id: 'v-old', name: 'Alt', snapshot: { filters: [{ id: 'p', fieldId: 'retired', type: 'text', condition: 'equals', value: 'x' }] } },
        ],
      }),
    )
    const user = userEvent.setup()
    serve()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })
    await within(await table()).findByText('Einleitung der Offerte')

    await user.click(screen.getByRole('button', { name: /^Mails/ }))
    expect(await within(await table('E-Mail')).findByText('Offerte versandt')).toBeInTheDocument()
    await waitFor(() => expect(tab('v-mail')).toHaveAttribute('aria-pressed', 'true'))

    await user.click(screen.getByRole('button', { name: /^Alt/ }))
    await waitFor(() =>
      expect(Array.from(document.querySelectorAll('[data-view-tab]')).filter((el) => el.getAttribute('aria-pressed') === 'true')).toEqual([]),
    )
  })

  it('a failed read keeps the tab line and refresh, so it can be read again', async () => {
    const user = userEvent.setup()
    let fail = true
    const backend = installFakeBackend([
      { method: 'GET', match: LIBRARY, handler: () => (fail ? status(403, { code: 'forbidden', message: 'x' }) : { items: ITEMS }) },
      { method: 'GET', match: /\/standard-text-registry$/, handler: () => ({ placeholders: [], targets: [] }) },
    ])
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })
    expect(await screen.findByText(t('standardTexts.loadError'))).toBeInTheDocument()
    expect(tab('document')).toBeInTheDocument()
    // The texts were never read: the grid says so once, and never that the category has none.
    expect(screen.getAllByText(t('standardTexts.loadError'))).toHaveLength(1)
    expect(screen.queryByText(t('standardTexts.empty'))).toBeNull()

    fail = false
    const before = backend.callsTo(LIBRARY, 'GET').length
    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(backend.callsTo(LIBRARY, 'GET').length).toBeGreaterThan(before))
    expect(await within(await table()).findByText('Einleitung der Offerte')).toBeInTheDocument()
  })

  it('refresh reads the library again', async () => {
    const user = userEvent.setup()
    const backend = serve()
    renderWithProviders(<StandardTextsPage />, { route: '/administration/business/texts' })
    await within(await table()).findByText('Einleitung der Offerte')
    const before = backend.callsTo(LIBRARY, 'GET').length

    await user.click(screen.getByRole('button', { name: t('common.refresh') }))
    await waitFor(() => expect(backend.callsTo(LIBRARY, 'GET').length).toBeGreaterThan(before))
  })
})
