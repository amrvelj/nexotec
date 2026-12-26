// @vitest-environment jsdom
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest'
import { Link, Route, Routes } from 'react-router-dom'
import { cleanup, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import i18n from '../../../i18n'
import { createQueryClient } from '../../../api/queryClient'
import { renderWithProviders } from '../../../test/renderWithProviders'
import { installFakeBackend, status, type FakeRequest } from '../../../test/fakeBackend'
import type { SalesContractHandoverRead, SalesContractRead } from '../../../api/types'
import { ContractDetailPage } from './ContractDetailPage'

// KAN-1375 (HO-01, H-11): a signed contract shows the region «Übergabe»; «Übergabe am», the
// time and «voraussichtlich» are saved through the handover's own row with its own If-Match;
// a pending contract has no region.

const CONFIRMED = {
  id: 'k1',
  contractNumber: 'C-000001',
  offerNumber: 'O-000001',
  status: 'confirmed',
  version: 4,
  contactId: 'cust-1',
  contactLabel: 'Ursula Vogt',
  vehicleSource: 'stock',
  vehicleLabel: 'Seat Leon',
  grossPrice: '32000.00',
  tradeInValue: null,
  payable: null,
  margin: null,
  financing: null,
  isInvoiceable: true,
  isLegacy: false,
} as unknown as SalesContractRead

const EMPTY: SalesContractHandoverRead = {
  contractId: 'k1', deliveryDate: null, deliveryTime: null, deliveryTentative: false, version: 0, updatedAt: null,
}

function install(contract: SalesContractRead, handover: SalesContractHandoverRead, onPut: (req: FakeRequest) => unknown) {
  return installFakeBackend([
    { match: /^\/sales\/contracts\/k1$/, handler: () => contract },
    { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
    { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
    { match: /^\/sales\/contracts\/k1\/handover$/, handler: () => handover },
    { method: 'PUT', match: /^\/sales\/contracts\/k1\/handover$/, handler: onPut },
  ])
}

function renderPage() {
  renderWithProviders(
    <Routes>
      <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
    </Routes>,
    { route: '/sales/contracts/k1' },
  )
}

afterEach(() => cleanup())

describe('ContractDetailPage — the region «Übergabe» (KAN-1375)', () => {
  // Check 7 of the delivery review: the agreed day reads the same in a browser west of UTC.
  let tz: string | undefined
  beforeAll(() => {
    tz = process.env.TZ
    process.env.TZ = 'Pacific/Honolulu'
  })
  afterAll(() => {
    if (tz === undefined) delete process.env.TZ
    else process.env.TZ = tz
  })

  it('saves the day, the time and «voraussichtlich» with the handover’s own version', async () => {
    const user = userEvent.setup()
    const puts: FakeRequest[] = []
    install(CONFIRMED, EMPTY, (req) => {
      puts.push(req)
      return { ...EMPTY, deliveryDate: '2027-01-15', deliveryTime: '09:30', deliveryTentative: true, version: 1 }
    })
    renderPage()

    const region = await screen.findByRole('region', { name: i18n.t('contractDetail.handover.title') })
    expect(await within(region).findByText(i18n.t('contractDetail.handover.noDate'))).toBeTruthy()
    await user.type(within(region).getByLabelText(i18n.t('contractDetail.handover.date')), '15.01.2027')
    await user.type(within(region).getByLabelText(i18n.t('contractDetail.handover.time')), '09:30')
    await user.click(within(region).getByLabelText(i18n.t('contractDetail.handover.tentative')))
    await user.click(within(region).getByRole('button', { name: i18n.t('common.save') }))

    await waitFor(() => expect(puts).toHaveLength(1))
    expect(puts[0].headers.get('If-Match')).toBe('0')
    expect(puts[0].body).toEqual({ deliveryDate: '2027-01-15', deliveryTime: '09:30', deliveryTentative: true })
    expect(await within(region).findByText('Übergabe am 15.01.2027 um 09:30')).toBeTruthy()
  })

  it('asks for a day before a time is saved, and sends nothing', async () => {
    const user = userEvent.setup()
    const puts: FakeRequest[] = []
    install(CONFIRMED, EMPTY, (req) => {
      puts.push(req)
      return EMPTY
    })
    renderPage()

    const region = await screen.findByRole('region', { name: i18n.t('contractDetail.handover.title') })
    await user.type(await within(region).findByLabelText(i18n.t('contractDetail.handover.time')), '09:30')
    await user.click(within(region).getByRole('button', { name: i18n.t('common.save') }))
    expect(within(region).getAllByText(i18n.t('contractDetail.handover.needsDate')).length).toBeGreaterThan(0)
    expect(puts).toHaveLength(0)
  })

  it('an unreadable day or time is refused at the field and nothing is sent; an emptied one is sent as none (KAN-1045)', async () => {
    const user = userEvent.setup()
    const puts: FakeRequest[] = []
    install(CONFIRMED, { ...EMPTY, deliveryDate: '2027-01-15', deliveryTime: '09:30', version: 2 }, (req) => {
      puts.push(req)
      return { ...EMPTY, deliveryDate: '2027-01-15', version: 3 }
    })
    renderPage()

    const region = await screen.findByRole('region', { name: i18n.t('contractDetail.handover.title') })
    const date = await within(region).findByLabelText(i18n.t('contractDetail.handover.date'))
    const time = within(region).getByLabelText(i18n.t('contractDetail.handover.time'))
    const save = within(region).getByRole('button', { name: i18n.t('common.save') })
    await user.clear(date)
    await user.type(date, '31.02.2027')
    await user.click(save)
    expect(within(region).getByText(i18n.t('common.dateInput.invalid'))).toHaveAttribute('role', 'alert')
    expect(date).toHaveFocus()
    expect(date).toHaveValue('31.02.2027')

    await user.clear(date)
    await user.type(date, '15.01.2027')
    await user.clear(time)
    await user.type(time, '25:00')
    await user.click(save)
    expect(within(region).getByText(i18n.t('common.timeInput.invalid'))).toHaveAttribute('role', 'alert')
    expect(puts).toHaveLength(0)

    await user.clear(time)
    await user.click(save)
    await waitFor(() => expect(puts).toHaveLength(1))
    expect(puts[0].body).toEqual({ deliveryDate: '2027-01-15', deliveryTime: null, deliveryTentative: false })
  })

  it('says a stale save in the UI language', async () => {
    const user = userEvent.setup()
    install(CONFIRMED, { ...EMPTY, deliveryDate: '2027-01-15', version: 2 }, () =>
      status(409, { error: { code: 'conflict', message: 'stale', details: { currentVersion: 3, ifMatchVersion: 2 } } }),
    )
    renderPage()

    const region = await screen.findByRole('region', { name: i18n.t('contractDetail.handover.title') })
    expect(await within(region).findByText('Übergabe am 15.01.2027')).toBeTruthy()
    const date = within(region).getByLabelText(i18n.t('contractDetail.handover.date'))
    await user.clear(date)
    await user.type(date, '20.01.2027')
    await user.click(within(region).getByRole('button', { name: i18n.t('common.save') }))
    expect(await within(region).findByText(i18n.t('apiRefusal.staleVersion'))).toBeTruthy()
  })

  it('shows no region on a pending contract', async () => {
    install({ ...CONFIRMED, status: 'pending' } as unknown as SalesContractRead, EMPTY, () => EMPTY)
    renderPage()
    await screen.findByText('Seat Leon')
    expect(screen.queryByRole('region', { name: i18n.t('contractDetail.handover.title') })).toBeNull()
  })

  it('says a failed read, never «no date agreed»', async () => {
    installFakeBackend([
      { match: /^\/sales\/contracts\/k1$/, handler: () => CONFIRMED },
      { match: /^\/sales\/contracts\/k1\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/contracts\/k1\/versions$/, handler: () => ({ items: [] }) },
      { match: /^\/sales\/contracts\/k1\/handover$/, handler: () => status(500, { error: { code: 'internal', message: 'x', details: null } }) },
    ])
    renderPage()
    const region = await screen.findByRole('region', { name: i18n.t('contractDetail.handover.title') })
    expect(await within(region).findByText(i18n.t('contractDetail.handover.loadFailed'), {}, { timeout: 5000 })).toBeTruthy()
    expect(within(region).queryByText(i18n.t('contractDetail.handover.noDate'))).toBeNull()
    expect(within(region).queryByRole('button', { name: i18n.t('common.save') })).toBeNull()
  })
})

// The app keeps a contract it has shown for a while, so the page goes from one contract to the next
// without its loader: the search of the top bar, or the browser's «Zurück».
describe('ContractDetailPage — from one signed contract to the next', () => {
  it('leaves the day and the deposit typed at the one before behind', async () => {
    const user = userEvent.setup()
    const payable = { ...CONFIRMED, payable: '32000.00' }
    installFakeBackend([
      { match: /^\/sales\/contracts\/k1$/, handler: () => payable },
      { match: /^\/sales\/contracts\/k2$/, handler: () => ({ ...payable, id: 'k2', contractNumber: 'C-000002' }) },
      { match: /^\/sales\/contracts\/k[12]\/documents$/, handler: () => ({ items: [], nextCursor: null }) },
      { match: /^\/sales\/contracts\/k[12]\/versions$/, handler: () => ({ items: [] }) },
      { match: /^\/sales\/contracts\/k1\/handover$/, handler: () => ({ ...EMPTY, depositAgreed: false }) },
      { match: /^\/sales\/contracts\/k2\/handover$/, handler: () => ({ ...EMPTY, contractId: 'k2', depositAgreed: false }) },
    ])
    renderWithProviders(
      <>
        <Link to="/sales/contracts/k1">first</Link>
        <Link to="/sales/contracts/k2">second</Link>
        <Routes>
          <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
        </Routes>
      </>,
      { route: '/sales/contracts/k1', queryClient: createQueryClient() },
    )
    const day = () => screen.findByLabelText(i18n.t('contractDetail.handover.date'))
    const deposit = () => screen.findByLabelText(i18n.t('contractDetail.deposit.amount'))
    const open = async (link: string, number: string) => {
      await user.click(screen.getByRole('link', { name: link }))
      expect((await screen.findAllByText(new RegExp(number))).length).toBeGreaterThan(0)
    }

    await open('second', 'C-000002')
    await day()
    await open('first', 'C-000001')
    await user.type(await day(), '15.01.2031')
    await user.type(await deposit(), '5000')
    await open('second', 'C-000002')

    expect(await day()).toHaveValue('')
    expect(await deposit()).toHaveValue('')
  })
})
