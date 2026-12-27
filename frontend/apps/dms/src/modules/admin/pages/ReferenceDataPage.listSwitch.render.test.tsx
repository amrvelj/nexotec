// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useLocation } from 'react-router-dom'
import { renderWithProviders } from '../../../test/renderWithProviders'
import i18n from '../../../i18n'
import { ALL_ENTITLEMENTS, installFakeBackend } from '../../../test/fakeBackend'
import { ReferenceDataPage } from './ReferenceDataPage'

// KAN-1589: switching the list dropped the search from the URL but kept it in the box, so the new list stayed
// narrowed by a search the URL no longer held (ADR-056: the URL holds what the list shows). A switch now clears
// both together.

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

const value = (listCode: string, valueCode: string, labelDe: string) => ({
  id: `${listCode}-${valueCode}`, listCode, valueCode, labelDe, labelFr: `${labelDe} (fr)`, labelIt: `${labelDe} (it)`,
  labelEn: `${labelDe} (en)`, active: true, sortOrder: 0, version: 1, createdAt: '2026-01-01T00:00:00Z',
  updatedAt: '2026-01-02T00:00:00Z', createdBy: null, updatedBy: null,
})
const LISTS: Record<string, ReturnType<typeof value>[]> = {
  fuel_type: [value('fuel_type', 'petrol', 'Benzin'), value('fuel_type', 'electric', 'Elektro')],
  body_style: [value('body_style', 'sedan', 'Limousine'), value('body_style', 'estate', 'Kombi')],
}

function serve() {
  return installFakeBackend([
    {
      method: 'GET',
      match: /\/auth\/me$/,
      handler: () => ({
        user: { id: 'u-1', firstName: 'Pia', lastName: 'Plattform', email: 'pia@nexotec.ch', accessRoles: ['platform_admin'], isDealerManager: false },
        activeDealership: { id: 'dealership-1', legalName: 'Test Motors AG' },
        memberships: [{ id: 'dealership-1', legalName: 'Test Motors AG' }],
        entitlements: ALL_ENTITLEMENTS,
        writableCapabilities: [],
      }),
    },
    {
      method: 'GET',
      match: /\/reference-data\/(fuel_type|body_style)$/,
      handler: (request) => ({ items: LISTS[request.url.pathname.split('/').pop()!] ?? [], nextCursor: null }),
    },
  ])
}

function LocationProbe() {
  return <div data-testid="location-search">{useLocation().search}</div>
}
const search = () => new URLSearchParams(screen.getByTestId('location-search').textContent ?? '')
const box = () => document.querySelector<HTMLInputElement>('[data-grid-toolbar] input')!
const table = () => screen.findByRole('table', { name: 'Werte der Referenzliste' })

afterEach(() => {
  cleanup()
  window.localStorage.clear()
})

describe('Referenzdaten: a list switch (KAN-1589)', () => {
  it('clears the search in the box and in the URL together, and the new list shows every value', async () => {
    const user = userEvent.setup()
    serve()
    renderWithProviders(
      <>
        <LocationProbe />
        <ReferenceDataPage />
      </>,
      { route: '/platform/content/reference?list=fuel_type' },
    )
    const grid = await table()
    await within(grid).findByText('petrol')

    await user.type(box(), 'elek')
    await waitFor(() => expect(search().get('q')).toBe('elek'))
    await waitFor(() => expect(within(grid).queryByText('petrol')).toBeNull())

    await user.click(screen.getByRole('textbox', { name: t('referenceData.list.pickLabel') }))
    await user.click(await screen.findByRole('option', { name: 'body_style' }))

    await waitFor(() => expect(search().get('list')).toBe('body_style'))
    expect(search().get('q')).toBeNull()
    expect(box()).toHaveValue('')
    const switched = await table()
    expect(await within(switched).findByText('sedan')).toBeInTheDocument()
    expect(within(switched).getByText('estate')).toBeInTheDocument()
    // The debounced search write that follows must not bring an old text back.
    await new Promise((resolve) => setTimeout(resolve, 300))
    expect(search().get('q')).toBeNull()
  })
})
