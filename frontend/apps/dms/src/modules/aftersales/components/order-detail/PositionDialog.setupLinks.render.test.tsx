// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../../i18n'
import { renderWithProviders } from '../../../../test/renderWithProviders'
import { BETRIEBS_ADMIN_SESSION, installFakeBackend } from '../../../../test/fakeBackend'
import { PositionDialog } from './PositionDialog'
import { JOB_ID, ORDER_ID, order, proposal } from '../../test/serviceOrderFixtures'

// KAN-950 (E2E 2026-12-03): «Für diesen Betrieb ist keine aktive Arbeitskategorie erfasst.» and «Kein
// aktives Paket im Servicekatalog.» named no place to fix it — a dead end. The planner links to
// «Planer-Ressourcen»; the position dialog now links to «Stundenansätze» (where labour categories are
// kept) and to «Servicekatalog» the same way.

const t = (key: string) => i18n.t(key)

function install({ betriebsAdmin = true }: { betriebsAdmin?: boolean } = {}) {
  installFakeBackend([
    // The links lead into Verwaltung: shown to the Betriebs-Admin only (KAN-987).
    ...(betriebsAdmin ? [BETRIEBS_ADMIN_SESSION] : []),
    { method: 'GET', match: /^\/dealerships\/dealership-1\/labour-rate-categories$/, handler: () => ({ today: '2026-11-26', items: [] }) },
    { method: 'GET', match: /^\/dealerships\/dealership-1$/, handler: () => ({ id: 'dealership-1', vatRate: '8.10' }) },
    { method: 'GET', match: /\/labour-rate-proposal$/, handler: () => proposal() },
    { method: 'GET', match: /^\/dealerships\/dealership-1\/aftersales\/service-packages$/, handler: () => ({ items: [] }) },
    { method: 'POST', match: /\/positions$/, handler: () => order() },
  ])
}

function renderDialog() {
  renderWithProviders(
    <PositionDialog opened order={{ id: ORDER_ID, version: 3 }} jobId={JOB_ID} position={null} onClose={() => {}} onSaved={() => {}} onReload={() => {}} />,
  )
}

describe('the position dialog names where its missing master data is kept (KAN-950)', () => {
  it('no labour category: a link to «Stundenansätze»', async () => {
    install()
    renderDialog()
    expect(await screen.findByText(t('serviceOrder.positionDialog.noCategories'), { exact: false })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: t('serviceOrder.positionDialog.openLabourRates') })).toHaveAttribute(
      'href',
      '/administration/workshop/labour-rates',
    )
  })

  it('no active package: a link to «Servicekatalog»', async () => {
    const user = userEvent.setup()
    install()
    renderDialog()
    await user.click(screen.getByRole('radio', { name: t('serviceOrder.positionDialog.kinds.package') }))
    expect(await screen.findByText(t('serviceOrder.positionDialog.noPackages'), { exact: false })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: t('serviceOrder.positionDialog.openServiceCatalogue') })).toHaveAttribute(
      'href',
      '/administration/workshop/service-catalogue',
    )
  })

  // KAN-987 (Anto, 2026-12-15, option B): without the Betriebs-Admin flag the sentence stays, the link into
  // Verwaltung is not rendered.
  it('without the Betriebs-Admin flag: the sentences stay, neither link is rendered', async () => {
    const user = userEvent.setup()
    install({ betriebsAdmin: false })
    renderDialog()
    expect(await screen.findByText(t('serviceOrder.positionDialog.noCategories'), { exact: false })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: t('serviceOrder.positionDialog.openLabourRates') })).not.toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: t('serviceOrder.positionDialog.kinds.package') }))
    expect(await screen.findByText(t('serviceOrder.positionDialog.noPackages'), { exact: false })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: t('serviceOrder.positionDialog.openServiceCatalogue') })).not.toBeInTheDocument()
    expect(document.querySelector('a[href^="/administration"]')).toBeNull()
  })
})
