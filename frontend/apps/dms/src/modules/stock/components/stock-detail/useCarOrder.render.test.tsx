// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, fireEvent, screen } from '@testing-library/react'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { installFakeBackend } from '../../../../test/fakeBackend'
import { CarHistory } from './CarHistory'
import { useCarOrder } from './useCarOrder'

// KAN-1265 PR 9a-2: «Bestellung speichern» adds entries to the car's «Verlauf», so the Verlauf on the
// page is read again at once. The harness only marks queries stale on a write (it refetches nothing),
// so a second history read here comes from the order's own save.

afterEach(() => cleanup())

// One entry, so the Verlauf is drawn (an empty one shows nothing).
const INTAKE = {
  id: 's1', occurredAt: '2026-10-30T10:00:00Z', kind: 'intake', actorId: 'u-peter', actorLabel: 'Peter Keller',
  params: {
    intakeKind: 'manual', purchaseDate: null, supplierLabel: null, costBasis: null, reason: null, fromCondition: null,
    toCondition: null, channel: null, fromVin: null, toVin: null, configurationLabel: null, supplierIsVatRegistered: null,
    notionalInputTaxAmount: null, notionalInputTaxApplicable: null, fromPrice: null, toPrice: null, publishedOn: null, photoCount: null,
  },
}

function SaveOrder() {
  const save = useCarOrder({ id: 's1', version: 4 })
  return <button onClick={() => void save({ orderDate: '2026-11-03' })}>save</button>
}

describe('useCarOrder', () => {
  it('reads the Verlauf again once the order is saved', async () => {
    let historyReads = 0
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/inventory\/stock-items\/s1\/history$/, handler: () => { historyReads += 1; return { items: [INTAKE] } } },
      { method: 'PATCH', match: /^\/inventory\/stock-items\/s1\/order$/, handler: () => ({ id: 's1', version: 5 }) },
    ])
    renderWithProviders(
      <>
        <CarHistory stockItemId="s1" locale="de-CH" />
        <SaveOrder />
      </>,
    )
    await screen.findByTestId('car-history')
    await expect.poll(() => historyReads).toBe(1)

    fireEvent.click(screen.getByRole('button', { name: 'save' }))

    await expect.poll(() => backend.calls.filter((c) => c.method === 'PATCH').length).toBe(1)
    const patch = backend.calls.find((c) => c.method === 'PATCH')!
    expect(patch.headers.get('If-Match')).toBe('4')
    await expect.poll(() => historyReads).toBe(2)
  })
})
