// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { waitFor } from '@testing-library/react'
import { BreadcrumbProvider, type BreadcrumbSegment } from '@nexotec/ui-kit'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status } from '../../../test/fakeBackend'
import { ContractDetailPage } from './ContractDetailPage'
import { OfferDetailPage } from './OfferDetailPage'

// KAN-1256 (KAN-1251 follow-up): the contract's and the offer's breadcrumb never show the route's
// id — a neutral «Vertrag» / «Offerte» while the record loads, is refused or is not found; its
// number once loaded.

const t = (key: string) => i18n.t(key)
const UUID_LIKE = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i
const RAW_ID = '01a290ef-1551-703a-b410-033015b80ff2'

const PAGES = [
  {
    name: 'contract',
    path: '/sales/contracts',
    element: <ContractDetailPage />,
    fallbackKey: 'contractDetail.breadcrumbFallback',
    loaded: { id: RAW_ID, contractNumber: 'C-000007', status: 'pending', version: 1, contactId: null, vehicleSource: null, grossPrice: null },
    number: 'C-000007',
  },
  {
    name: 'offer',
    path: '/sales/offers',
    element: <OfferDetailPage />,
    fallbackKey: 'offerDetail.breadcrumbFallback',
    loaded: { id: RAW_ID, offerNumber: 'O-000007', status: 'open', version: 1, vehicleLabel: 'Seat Leon' },
    number: 'O-000007',
  },
] as const

function renderPage(page: (typeof PAGES)[number], answer: () => unknown) {
  installFakeBackend([{ method: 'GET', match: new RegExp(`^${page.path}/${RAW_ID}$`), handler: answer }])
  const calls: string[][] = []
  renderWithProviders(
    <BreadcrumbProvider value={(segments: BreadcrumbSegment[]) => calls.push(segments.map((s) => (typeof s === 'string' ? s : s.label)))}>
      <Routes>
        <Route path={`${page.path}/:id`} element={page.element} />
      </Routes>
    </BreadcrumbProvider>,
    { route: `${page.path}/${RAW_ID}` },
  )
  return calls
}

const neverIds = (calls: string[][]) => expect(calls.flat().some((segment) => UUID_LIKE.test(segment))).toBe(false)

describe.each(PAGES)('the $name page\'s breadcrumb (KAN-1256)', (page) => {
  it('while it loads: the neutral word, never the id', async () => {
    const calls = renderPage(page, () => new Promise(() => {}))

    await waitFor(() => expect(calls.at(-1)).toEqual([t('shell.nav.sales'), t(page.fallbackKey)]))
    neverIds(calls)
  })

  it('refused for the role: the neutral word, never the id', async () => {
    const calls = renderPage(page, () => status(403, { error: { code: 'forbidden', message: 'Your role may not do this.' } }))

    await waitFor(() => expect(calls.at(-1)).toEqual([t('shell.nav.sales'), t(page.fallbackKey)]))
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(calls.at(-1)).toEqual([t('shell.nav.sales'), t(page.fallbackKey)])
    neverIds(calls)
  })

  it('not found: the neutral word, never the id', async () => {
    const calls = renderPage(page, () => status(404, { error: { code: 'not_found', message: 'Not found.' } }))

    await waitFor(() => expect(calls.at(-1)).toEqual([t('shell.nav.sales'), t(page.fallbackKey)]))
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(calls.at(-1)).toEqual([t('shell.nav.sales'), t(page.fallbackKey)])
    neverIds(calls)
  })

  it('loaded: its number', async () => {
    const calls = renderPage(page, () => page.loaded)

    await waitFor(() => expect(calls.at(-1)).toEqual([t('shell.nav.sales'), page.number]))
  })

  it.each(['de', 'fr', 'it', 'en'])('«%s» has the neutral word', async (lng) => {
    await i18n.loadLanguages(lng)
    expect(i18n.exists(page.fallbackKey, { lng }), `${lng}:${page.fallbackKey}`).toBe(true)
    expect(i18n.getFixedT(lng)(page.fallbackKey)).not.toBe(page.fallbackKey)
  })
})
