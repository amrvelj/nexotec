// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'
import i18n from '../i18n'
import { renderWithProviders } from '../test/renderWithProviders'
import { ALL_ENTITLEMENTS, installFakeBackend } from '../test/fakeBackend'
import { StockListPage } from '../modules/stock/pages/StockListPage'
import { DmsShell } from './DmsShell'

// KAN-924 — the browser tab said «frontend» on every page, and the stock
// list's breadcrumb («Inventory», «Inventaire», «Lager») disagreed with its
// heading («Stock», «Lagerbestand»). The tab now names the screen (the
// breadcrumb's last segment) and «Nexotec», in the UI language, and the
// breadcrumb says what the heading says.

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

const LANGUAGES = ['de', 'fr', 'it', 'en'] as const
const STOCK = { de: 'Lagerbestand', fr: 'Stock', it: 'Magazzino', en: 'Stock' } as const

function renderShell(uiLanguage: (typeof LANGUAGES)[number], page: 'stock' | 'dashboard') {
  Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: 1920 })
  installFakeBackend([
    {
      method: 'GET',
      match: /\/me\/preferences\/ui$/,
      handler: () => ({ payload: { schemaVersion: 1, sidebarCollapsed: false, uiLanguage, density: 'default' } }),
    },
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: {
          id: 'user-1', dealershipId: 'd-1', firstName: 'Test', lastName: 'Advisor', email: 'advisor@example.ch',
          phone: null, role: 'sales', accessRoles: ['sales', 'inventory'], isDealerManager: false, employmentStatus: 'active',
          authIdentityId: 'auth-1', status: 'active', version: 1,
          createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
        },
        activeDealership: { id: 'd-1', legalName: 'Garage Nord AG' },
        memberships: [{ id: 'd-1', legalName: 'Garage Nord AG' }],
        entitlements: ALL_ENTITLEMENTS,
      }),
    },
    { match: /^\/inventory\/stock-items$/, handler: () => ({ items: [], nextCursor: null, total: 0, totalIsEstimate: false }) },
  ])
  return renderWithProviders(<DmsShell>{page === 'stock' ? <StockListPage /> : <div />}</DmsShell>, { route: page === 'stock' ? '/stock' : '/' })
}

afterEach(async () => {
  await i18n.changeLanguage('de')
  document.title = ''
})

describe('the browser tab names the screen and «Nexotec» (KAN-924)', () => {
  for (const lng of LANGUAGES) {
    it(`the stock list: breadcrumb, heading and tab agree (${lng})`, async () => {
      renderShell(lng, 'stock')
      await waitFor(() => expect(document.title).toBe(`${STOCK[lng]} · Nexotec`))
      expect(await screen.findByRole('heading', { level: 2, name: STOCK[lng] })).toBeInTheDocument()
      const segments = Array.from(document.querySelectorAll('[data-breadcrumb-segment]')).map((s) => s.textContent?.replace(/^\//, '').trim())
      expect(segments[segments.length - 1]).toBe(STOCK[lng])
    })

    it(`the dashboard, whose breadcrumb is only its root (${lng})`, async () => {
      renderShell(lng, 'dashboard')
      await waitFor(() => expect(i18n.language).toBe(lng))
      await waitFor(() => expect(document.title).toBe(`${i18n.t('shell.nav.dashboard')} · Nexotec`))
    })
  }
})
