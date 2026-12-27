// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend } from '../../../test/fakeBackend'
import { formatCurrencyChf } from '../../../shared/format'
import { SalesVersionsSection } from './SalesVersionsSection'

// FR-S-13 (KAN-928 PR-3): the versions newest first, with when, who and the price incl. VAT;
// «Vergleichen mit aktuell» shows a version read-only beside the offer as it is now, a changed
// figure marked.

const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)

const version = (n: number, gross: string, kind: 'generated' | 'confirmed' = 'generated') => ({
  id: `v${n}`,
  versionNumber: n,
  kind,
  documentId: kind === 'generated' ? `d${n}` : null,
  vehicleSnapshot: { vehicleLabel: 'VW Golf 8 GTI' },
  pricing: { grossPrice: gross, listPrice: '36000.00', accessoriesTotal: null, discountAmount: '500.00', payable: gross },
  tradeIn: null,
  createdAt: '2026-12-10T09:30:00Z',
  createdBy: 'user-1',
  createdByLabel: 'Sandra Keller',
})

const CURRENT = {
  version: 7,
  vehicleLabel: 'VW Golf 8 GTI',
  grossPrice: '34000.00',
  listPrice: '36000.00',
  accessoriesTotal: null,
  discountAmount: '2000.00',
  payable: '34000.00',
  tradeInLabel: null,
  tradeInValue: null,
}

afterEach(() => cleanup())

describe('SalesVersionsSection (FR-S-13)', () => {
  it('lists the versions newest first and compares one with the offer as it is now', async () => {
    const user = userEvent.setup()
    const backend = installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o1\/versions$/, handler: () => ({ items: [version(2, '35000.00'), version(1, '35500.00')] }) },
    ])
    renderWithProviders(<SalesVersionsSection ownerType="offer" ownerId="o1" current={CURRENT} />)

    const second = await screen.findByTestId('sales-version-2')
    const rows = screen.getAllByTestId(/^sales-version-\d$/)
    expect(rows.map((row) => row.dataset.testid)).toEqual(['sales-version-2', 'sales-version-1'])
    expect(second).toHaveTextContent(t('salesDocuments.versions.versionNumber', { n: 2 }))
    expect(second).toHaveTextContent('Sandra Keller')
    expect(second).toHaveTextContent(formatCurrencyChf(35000))
    expect(backend.callsTo(/\/versions$/, 'GET')).toHaveLength(1)

    await user.click(within(second).getByRole('button', { name: t('salesDocuments.versions.compare') }))

    const compare = await screen.findByTestId('sales-version-compare')
    const gross = within(compare).getByTestId('compare-grossPrice')
    expect(gross).toHaveTextContent(formatCurrencyChf(35000))
    expect(gross).toHaveTextContent(formatCurrencyChf(34000))
    expect(gross.dataset.differs).toBe('true')
    expect(gross).toHaveTextContent(t('salesDocuments.versions.changed'))
    expect(within(compare).getByTestId('compare-vehicle').dataset.differs).toBe('false')
    expect(within(compare).getByTestId('compare-listPrice').dataset.differs).toBe('false')
  })

  it('says how a version is made when there is none, and marks a contract’s signed one', async () => {
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/offers\/o2\/versions$/, handler: () => ({ items: [] }) },
      { method: 'GET', match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [version(2, '35000.00', 'confirmed')] }) },
    ])
    renderWithProviders(
      <>
        <SalesVersionsSection ownerType="offer" ownerId="o2" current={CURRENT} />
        <SalesVersionsSection ownerType="contract" ownerId="k1" current={CURRENT} />
      </>,
    )

    expect(await screen.findByText(t('salesDocuments.versions.empty'))).toBeInTheDocument()
    expect(await screen.findByTestId('sales-version-2')).toHaveTextContent(t('salesDocuments.versions.signed'))
  })

  it('a version that differs only in its leasing term reads as changed (review of KAN-928 PR-3)', async () => {
    const user = userEvent.setup()
    const leased = { ...version(1, '34000.00'), pricing: { ...version(1, '34000.00').pricing, discountAmount: '2000.00', leasingTermMonths: 36 } }
    installFakeBackend([{ method: 'GET', match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [leased] }) }])
    renderWithProviders(<SalesVersionsSection ownerType="contract" ownerId="k1" current={{ ...CURRENT, leasingTermMonths: 48 }} />)

    const row = await screen.findByTestId('sales-version-1')
    await user.click(within(row).getByRole('button', { name: t('salesDocuments.versions.compare') }))
    const term = await screen.findByTestId('compare-leasingTermMonths')
    expect(term.dataset.differs).toBe('true')
    expect(term).toHaveTextContent('36')
    expect(term).toHaveTextContent('48')
    expect(screen.getByTestId('compare-grossPrice').dataset.differs).toBe('false')
    expect(screen.getByText(t('salesDocuments.versions.linesNote'))).toBeInTheDocument()
  })

  it('compares the deposit and its due day (KAN-1376)', async () => {
    const user = userEvent.setup()
    const agreed = { ...version(1, '34000.00'), pricing: { ...version(1, '34000.00').pricing, depositAmount: '3000.00', depositDueDate: '2027-01-15' } }
    installFakeBackend([{ method: 'GET', match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [agreed] }) }])
    renderWithProviders(
      <SalesVersionsSection ownerType="contract" ownerId="k1" current={{ ...CURRENT, depositAmount: '5000.00', depositDueDate: '2027-01-15' }} />,
    )
    await user.click(await screen.findByRole('button', { name: t('salesDocuments.versions.compare') }))
    const amount = await screen.findByTestId('compare-depositAmount')
    expect(amount).toHaveTextContent(formatCurrencyChf(3000))
    expect(amount).toHaveTextContent(formatCurrencyChf(5000))
    expect(amount.dataset.differs).toBe('true')
    const due = screen.getByTestId('compare-depositDueDate')
    expect(due).toHaveTextContent('15.01.2027')
    expect(due.dataset.differs).toBe('false')
  })

  it('compares a contract version’s legal texts, and none on a version written before them (KAN-1329)', async () => {
    const user = userEvent.setup()
    const worded = { ...version(2, '34000.00'), terms: { warranty: { code: 'w', language: 'de', text: 'Ohne Garantie.' } } }
    installFakeBackend([
      { method: 'GET', match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [worded, { ...version(1, '34000.00'), terms: null }] }) },
    ])
    const now = [{ slot: 'warranty' as const, code: 'w12', text: 'Zwölf Monate.', chosenCode: 'w12', chosenUnavailable: false, choices: [] }]
    renderWithProviders(<SalesVersionsSection ownerType="contract" ownerId="k1" current={CURRENT} currentTerms={now} />)

    await user.click(within(await screen.findByTestId('sales-version-2')).getByRole('button', { name: t('salesDocuments.versions.compare') }))
    const row = await screen.findByTestId('compare-warranty')
    expect(row).toHaveTextContent('Ohne Garantie.')
    expect(row).toHaveTextContent('Zwölf Monate.')
    expect(row.dataset.differs).toBe('true')

    await user.click(within(screen.getByTestId('sales-version-1')).getByRole('button', { name: t('salesDocuments.versions.compare'), hidden: true }))
    expect(screen.queryByTestId('compare-warranty')).toBeNull()
  })

  it('says which document each version is, and that the signed one has none of its own (KAN-1330)', async () => {
    const user = userEvent.setup()
    installFakeBackend([
      // Numbers run apart: the signing took version 2, so the second document is version 3.
      { method: 'GET', match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [{ ...version(3, '34000.00') }, version(2, '34000.00', 'confirmed'), version(1, '34000.00')] }) },
      { method: 'GET', match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [{ id: 'd3', version: 2 }, { id: 'd1', version: 1 }] }) },
    ])
    renderWithProviders(<SalesVersionsSection ownerType="contract" ownerId="k1" current={CURRENT} />)

    expect(await screen.findByText(/Dokument 2/)).toBeInTheDocument()
    expect(screen.getByTestId('sales-version-3')).toHaveTextContent('Version 3 · Dokument 2')
    expect(screen.getByTestId('sales-version-2')).toHaveTextContent('Version 2 · unterzeichnet · ohne eigenes Dokument')
    expect(screen.getByTestId('sales-version-1')).toHaveTextContent('Version 1 · Dokument 1')

    // The note about the version's document is not said of a version that has none.
    await user.click(within(screen.getByTestId('sales-version-2')).getByRole('button', { name: t('salesDocuments.versions.compare') }))
    await screen.findByTestId('sales-version-compare')
    expect(screen.queryByText(t('salesDocuments.versions.linesNote'))).toBeNull()
  })
})
