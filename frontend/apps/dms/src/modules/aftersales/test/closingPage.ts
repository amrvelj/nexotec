import { screen, within } from '@testing-library/react'
import i18n from '../../../i18n'
import { ALL_ENTITLEMENTS, ALL_GATED_CAPABILITIES, type FakeRoute } from '../../../test/fakeBackend'
import type { BillingRead, ServiceOrderRead, StayRead } from '../../../api/types'
import { ORDER_ID, order } from './serviceOrderFixtures'

// What the tests of the page «Abschluss» (KAN-1266) share: its answers, and the page as a test reads it.

export const t = (key: string, options?: Record<string, unknown>) => i18n.t(key, options)
export const ORDER_PATH = new RegExp(`^/service-orders/${ORDER_ID}$`)
export const BILLING_PATH = new RegExp(`^/service-orders/${ORDER_ID}/billing$`)

export const me: FakeRoute = {
  method: 'GET',
  match: /\/auth\/me$/,
  handler: () => ({
    user: {
      id: 'user-1', dealershipId: 'dealership-1', firstName: 'Sandra', lastName: 'Keller', email: 'sk@example.ch', phone: null,
      role: 'service_advisor', accessRoles: ['aftersales'], isDealerManager: false, employmentStatus: 'active',
      authIdentityId: 'auth-1', status: 'active', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
    },
    activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
    memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
    entitlements: ALL_ENTITLEMENTS,
    writableCapabilities: ALL_GATED_CAPABILITIES,
  }),
}

export function billing(overrides: Partial<BillingRead> = {}): BillingRead {
  return {
    orderId: ORDER_ID,
    version: 7,
    readyForBilling: false,
    stops: [],
    warnings: [],
    times: [
      {
        positionId: 'pos-1', jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null, text: 'Bremsen', done: true, timeUnit: 'hours',
        offeredMinutes: '90.00', countedMinutes: '37.00', countedBeforeFailMinutes: null,
        proposalCountedMinutes: '45.00', proposalCountedBeforeFailMinutes: null, chosen: null,
      },
    ],
    stepMinutes: 15,
    totals: {
      net: '225.00', vatLines: [{ rate: '8.10', net: '225.00', vat: '18.23' }], vat: '18.23', total: '243.23',
      rounding: '0.02', roundedTotal: '243.25',
    },
    costCeiling: null,
    paymentTerms: { code: null, days: 30, source: 'dealership_default', locked: false, contactCode: null, orderCode: null },
    package: null,
    packageVersions: [],
    ...overrides,
  }
}

export const HERE: StayRead = {
  id: 'stay-1', arrivedAt: '2026-11-27T07:30:00Z', arrivedBy: 'user-1', arrivedByLabel: 'Sandra Keller', arrivalChannel: 'desk',
  arrivalMileage: 63100, previousMileage: 63000, mileageBelowPrevious: false, keyTag: null, parkingPlace: null, remark: null,
  departedAt: null, orders: [{ id: ORDER_ID, orderNumber: 'WA-2026-0406', state: 'ready_for_billing' }],
}
export const CLOCK = {
  id: 'clock-1', serviceOrderId: ORDER_ID, orderNumber: 'WA-2026-0406', jobId: 'job-1', jobName: 'Service', jobAdditionNumber: null,
  positionId: 'pos-1', positionText: 'Bremsen', userId: 'user-marco', userLabel: 'Marco Gerber', startedAt: '2026-11-27T08:00:00Z',
  stoppedAt: '2026-11-27T08:37:00Z', stopCause: 'by_person', clockedMinutes: '37.00', countedMinutes: '37.00', countedTimeFactor: null, corrections: [],
}
/** The work is done and no position needs a check. */
export const doneOrder = (overrides: Partial<ServiceOrderRead> = {}) =>
  order({ version: 7, stay: HERE, workshopStatus: 'work_done', qualityCheckRefusal: 'service_order_check_not_needed', ...overrides })
export const readyOrder = (overrides: Partial<ServiceOrderRead> = {}) =>
  doneOrder({ version: 9, state: 'ready_for_billing', workshopStatus: 'ready_for_pickup', qualityCheckRefusal: 'service_order_frozen', ...overrides })
/** Every labour position's time is chosen: nothing is left to do on the page. */
export const chosenTimes = (): BillingRead['times'] => [
  { ...billing().times[0], chosen: { choice: 'offered', minutes: '90.00', chosenAt: '2026-12-01T10:00:00Z', chosenBy: 'user-1' } },
]
export const NOT_CHOSEN = { reason: 'service_order_billing_time_not_chosen', message: 'x', jobIds: [], positionIds: ['pos-1'] }

/** The process bar, once the billing is there. */
export const bar = async () => {
  await screen.findByTestId('order-closing')
  return within(document.querySelector('[data-process-bar]') as HTMLElement)
}
export const readyButton = async () => (await bar()).getByRole('button', { name: t('serviceOrderBilling.confirm.button') })
/** One card of the page by its title. */
export const card = (title: string) => screen.findByRole('region', { name: t(title) })
export const timeGroup = async (position = 'Bremsen') => within(await screen.findByRole('group', { name: t('serviceOrderClosing.times.group', { position }) }))
export const filled = () => screen.queryAllByRole('button').filter((b) => b.getAttribute('data-variant') === 'filled')
