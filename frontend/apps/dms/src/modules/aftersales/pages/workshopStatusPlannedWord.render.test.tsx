// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { Route, Routes } from 'react-router-dom'
import { screen, within } from '@testing-library/react'
import i18n from '../../../i18n'
import { installFakeBackend } from '../../../test/fakeBackend'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { orderHeader } from '../test/orderPage'
import { HISTORY, ORDER_ID, order } from '../test/serviceOrderFixtures'
import { ServiceOrderDetailPage } from './ServiceOrderDetailPage'

// KAN-1901: the workshop status `planned` (the chip in the header, the list's column and its filter) and
// the progress line's step `planned` read the same server rule (`serviceOrderProgress.ts`), so they say
// one word, and in German it pairs with «Nicht eingeplant».

describe('one word for a planned order (KAN-1901)', () => {
  it.each(['de', 'fr', 'it', 'en'])('in %s the chip and the progress step say the same', (language) => {
    const t = i18n.getFixedT(language)
    expect(t('serviceOrder.workshopStatus.planned')).toBe(t('serviceOrderPage.progress.steps.planned'))
  })

  it('reads «Eingeplant» in German, beside «Nicht eingeplant»', () => {
    const t = i18n.getFixedT('de')
    expect(t('serviceOrder.workshopStatus.planned')).toBe('Eingeplant')
    expect(t('serviceOrder.workshopStatus.not_planned')).toBe('Nicht eingeplant')
  })

  it('the order page shows «Eingeplant» in the chip and the step, and the header says no «Geplant»', async () => {
    installFakeBackend([
      { method: 'GET', match: new RegExp(`^/service-orders/${ORDER_ID}$`), handler: () => order({ workshopStatus: 'planned' }) },
      { method: 'GET', match: /\/history$/, handler: () => HISTORY },
      { method: 'GET', match: /\/planning\/resources$/, handler: () => ({ items: [] }) },
    ])
    renderWithProviders(
      <Routes>
        <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
      </Routes>,
      { route: `/aftersales/orders/${ORDER_ID}` },
    )
    const header = await orderHeader()
    expect(header.getByText('Eingeplant')).toBeInTheDocument()
    expect(header.queryByText('Geplant')).toBeNull()
    const progress = within(screen.getByRole('list', { name: i18n.t('serviceOrderPage.progress.label') }))
    expect(progress.getByText('Eingeplant')).toBeInTheDocument()
  })
})
