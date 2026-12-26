import type { Page } from '@playwright/test'
import type { SalesContractHandoverRead, SalesContractRead } from '../src/api/types'
import { contact } from '../src/test/fixtures'
import { serveStaffSession } from './fixtures'

// KAN-1376: a pending contract as its page reads it, held in the test and changed by the page's own
// saves — the longest sales page with CHF fields that save by themselves.

const HANDOVER: SalesContractHandoverRead = {
  contractId: 'k1', deliveryDate: null, deliveryTime: null, deliveryTentative: false, version: 2, updatedAt: null,
  depositAmount: null, depositDueDate: null, depositAgreed: false, depositOverdue: false, depositAgreedAt: null, depositAgreedByLabel: null,
}

function pendingContract(depositAmount: string): SalesContractRead {
  return {
    id: 'k1', contractNumber: 'C-000043', offerNumber: 'O-000043', status: 'pending', contactId: 'cust-1', contactLabel: 'Ursula Vogt',
    vehicleSource: 'manual', vehicleLabel: 'Volkswagen ID.4 Pro', manualVehicleCondition: 'new', vehicleCondition: 'new',
    manualBasePrice: '52000.00', basePrice: '52000.00', optionsTotal: '0.00', listPrice: '52000.00', accessoriesTotal: '0.00',
    totalBeforeDiscount: '52000.00', discountType: null, discountValue: null, discountAmount: '0.00', grossPrice: '52000.00',
    margin: null, tradeInValue: null, payable: '52000.00', financing: 'leasing', leasingDownPayment: '5000.00', leasingTermMonths: 48,
    leasingKmPerYear: 15000, depositAmount, depositDueDate: null, isInvoiceable: true, isLegacy: false,
    vehicleSnapshotFrozenAt: '2026-12-09T08:05:00Z',
    containers: [
      { id: 'contact', requirement: 'required', status: 'complete' },
      { id: 'vehicle', requirement: 'required', status: 'complete' },
      { id: 'pricing', requirement: 'required', status: 'complete' },
      { id: 'trade_in', requirement: 'optional', status: 'not_started' },
    ],
    version: 3,
  } as unknown as SalesContractRead
}

/** Opens the contract with this deposit saved; the returned list grows by every change the page saves. */
export async function openPendingContract(page: Page, depositAmount = '3000.00'): Promise<Record<string, unknown>[]> {
  const saved: Record<string, unknown>[] = []
  let contract = pendingContract(depositAmount)
  await serveStaffSession(page, { writableCapabilities: ['sales_contracts', 'sales_offers'] })
  await page.route('**/v1/contacts/cust-1', (route) => route.fulfill({ json: contact({ id: 'cust-1', firstName: 'Ursula', lastName: 'Vogt' }) }))
  await page.route('**/v1/sales/contracts/k1/handover', (route) => route.fulfill({ json: HANDOVER }))
  await page.route('**/v1/sales/contracts/k1', (route) => {
    if (route.request().method() === 'PATCH') {
      const changes = route.request().postDataJSON() as Record<string, unknown>
      saved.push(changes)
      contract = { ...contract, ...changes, version: contract.version + 1 } as SalesContractRead
    }
    return route.fulfill({ json: contract })
  })
  await page.goto('/sales/contracts/k1')
  return saved
}
