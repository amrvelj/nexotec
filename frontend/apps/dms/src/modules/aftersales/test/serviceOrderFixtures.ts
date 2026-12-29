import type {
  LabourRateProposalRead,
  OrderPlanningRead,
  ServiceOrderHistoryRead,
  ServiceOrderPositionRead,
  ServiceOrderRead,
  ServiceOrderSummary,
} from '../../../api/types'

// KAN-810 — the workshop order as the API answers it (app/aftersales/schemas/service_order.py).
// Every figure is the server's; the screens only show them.

export const ORDER_ID = 'order-1'
export const JOB_ID = 'job-1'

export function summary(overrides: Partial<ServiceOrderSummary> = {}): ServiceOrderSummary {
  return {
    id: ORDER_ID,
    version: 3,
    orderNumber: 'WA-2026-0406',
    state: 'accepted',
    orderDate: '2026-11-26',
    locationId: 'loc-1',
    locationLabel: 'Aarau',
    contact: { contactId: 'contact-1', label: 'Reto Wyss' },
    vehicleId: 'vehicle-1',
    vehicleLabel: 'Mercedes-Benz GLC · W1KBMRB80MN6DTN3X',
    waitingForAnswer: false,
    // KAN-1136: a list row of an order with a group that can take an answer.
    hasAnswerableJob: true,
    createdAt: '2026-11-26T08:10:00Z',
    workshopStatus: 'planned',
    noShowRefusal: 'service_order_no_show_no_appointment',
    invoiceRecipient: { contactId: 'contact-1', label: 'Reto Wyss' },
    updatedAt: '2026-11-26T09:30:00Z',
    ...overrides,
  }
}

export const LABOUR_BY_TIME: ServiceOrderPositionRead = {
  id: 'pos-1',
  jobId: JOB_ID,
  sortIndex: 1,
  kind: 'labour_time',
  state: 'open',
  text: 'Jahresservice nach Herstellervorgabe',
  labourCategoryId: 'cat-1',
  labourCategoryLabel: 'Mechanik',
  time: { quantity: '9.00', unit: 'work_units', workUnitsPerHour: '12', hours: '0.7500' },
  unitPrice: { amount: '100.0000', entered: 'net', vatRate: '8.10', net: '100.0000', gross: '108.1000' },
  lineNet: '75.00',
  lineGross: '81.08',
  rateSource: 'category_rate',
  labourRateId: 'rate-1',
  rateValidFrom: '2026-11-01',
  pricedAt: '2026-11-26T08:12:00Z',
  pricedBy: 'user-1',
  pricedByLabel: 'Sandra Keller',
  checkNeeded: false,
}

export const TEXT_POSITION: ServiceOrderPositionRead = {
  id: 'pos-2',
  jobId: JOB_ID,
  sortIndex: 2,
  kind: 'text',
  state: 'open',
  text: 'Ersatzwagen bis 17 Uhr',
  labourCategoryId: null,
  labourCategoryLabel: null,
  time: null,
  unitPrice: null,
  lineNet: null,
  lineGross: null,
  rateSource: null,
  labourRateId: null,
  rateValidFrom: null,
  pricedAt: null,
  pricedBy: null,
  checkNeeded: false,
}

export function order(overrides: Partial<ServiceOrderRead> = {}): ServiceOrderRead {
  const built = buildOrder(overrides)
  // KAN-1136: as the server works it out — a live group not stopped — unless a test says otherwise.
  // KAN-1266: its labour is open, so no check is due yet; a frozen order takes none.
  const qualityCheckRefusal = built.state === 'draft' || built.state === 'accepted' ? 'service_order_check_work_not_done' : 'service_order_frozen'
  return { qualityCheckRefusal, ...built, hasAnswerableJob: overrides.hasAnswerableJob ?? built.jobs.some((job) => !job.stopped) }
}

/** KAN-1389: what a job needs, as the server answers a job nobody gave needs. */
const UNKNOWN_NEEDS = {
  technicianType: null,
  qualifications: [],
  workplaceType: null,
  noWorkplaceNeeded: false,
  state: 'unknown',
  source: null,
  workKind: null,
} as const satisfies ServiceOrderRead['jobs'][number]['needs']

/** KAN-1389: its needs unknown, its hours to plan the labour time sold. */
const PLAN_NEEDS = { needsState: 'unknown', hoursToPlan: { hours: '0.7500', source: 'sold' } } as const

function buildOrder(overrides: Partial<ServiceOrderRead>): ServiceOrderRead {
  return {
    ...summary(),
    invoiceRecipient: { contactId: 'contact-1', label: 'Reto Wyss' },
    driver: null,
    jobs: [
      {
        id: JOB_ID,
        sortIndex: 1,
        name: 'Jahresservice Flotte',
        billingCategory: 'customer',
        answerState: 'accepted',
        answeredAt: '2026-11-26T08:20:00Z',
        answeredBy: 'user-1',
        positions: [LABOUR_BY_TIME, TEXT_POSITION],
        amount: { net: '434.85', gross: '470.07' },
        acceptedBefore: null,
        answers: [
          {
            id: 'answer-1',
            result: 'accepted',
            channel: 'phone',
            note: null,
            amount: { net: '434.85', gross: '470.07' },
            hoursBilled: null,
            recordedAt: '2026-11-26T08:20:00Z',
            recordedBy: 'user-1',
            recordedByLabel: 'Sandra Keller',
          },
        ],
        stopped: false,
        hoursBilled: null,
        timeClocked: false,
        workWithoutAnswer: false,
        // KAN-1389: a job typed by hand, nobody gave it needs.
        needs: UNKNOWN_NEEDS,
      },
    ],
    totals: {
      accepted: [
        {
          payer: 'customer',
          net: '434.85',
          vatLines: [{ rate: '8.10', net: '434.85', vat: '35.22' }],
          vat: '35.22',
          total: '470.07',
          rounding: '-0.02',
          roundedTotal: '470.05',
        },
      ],
      open: [
        {
          payer: 'customer',
          net: '120.00',
          vatLines: [{ rate: '8.10', net: '120.00', vat: '9.72' }],
          vat: '9.72',
          total: '129.72',
          rounding: '-0.02',
          roundedTotal: '129.70',
        },
      ],
    },
    cancellation: null,
    workWithoutAnswer: false,
    stay: null,
    vehicleMileage: 166402,
    planning: planning(),
    updatedAt: '2026-11-26T08:20:00Z',
    ...overrides,
  }
}

export const HISTORY: ServiceOrderHistoryRead = {
  items: [
    {
      id: 'h-1',
      action: 'service_order_created',
      actorId: 'user-2',
      actorLabel: 'Sandra Keller',
      before: null,
      after: { orderNumber: 'WA-2026-0406', state: 'draft', contactLabel: 'Reto Wyss' },
      reason: null,
      createdAt: '2026-11-26T08:10:00Z',
    },
    {
      id: 'h-2',
      action: 'service_order_parties_changed',
      actorId: 'user-3',
      actorLabel: 'Marc Perrin',
      before: { invoiceRecipientLabel: 'Reto Wyss', state: 'draft' },
      after: { invoiceRecipientLabel: 'Pharmacie du Lac SA', state: 'draft' },
      reason: null,
      createdAt: '2026-11-26T09:30:00Z',
    },
  ],
}

export function proposal(overrides: Partial<LabourRateProposalRead> = {}): LabourRateProposalRead {
  return {
    labourCategoryId: 'cat-1',
    found: true,
    source: 'agreement',
    labourRateId: null,
    validFrom: '2026-11-01',
    unitPrice: { amount: '148.0000', entered: 'net', vatRate: '8.10', net: '148.0000', gross: '159.9880' },
    timeUnit: 'work_units',
    workUnitsPerHour: '12',
    ...overrides,
  }
}

export const LABOUR_CATEGORIES = {
  today: '2026-11-26',
  items: [
    {
      id: 'cat-1',
      name: 'Mechanik',
      nameTranslations: { fr: 'Mécanique' },
      isActive: true,
      version: 1,
      createdAt: '2026-11-01T00:00:00Z',
      rates: [],
      members: [],
    },
    {
      id: 'cat-2',
      name: 'Karosserie',
      nameTranslations: {},
      isActive: true,
      version: 1,
      createdAt: '2026-11-01T00:00:00Z',
      rates: [],
      members: [],
    },
  ],
}

/** A fixed-price labour position without a time (KAN-810 review: its time can be added on edit). */
export const LABOUR_FIXED_NO_TIME: ServiceOrderPositionRead = {
  ...LABOUR_BY_TIME,
  id: 'pos-1',
  kind: 'labour_fixed',
  text: 'Pauschale Bremsen',
  time: null,
  unitPrice: { amount: '250.0000', entered: 'net', vatRate: '8.10', net: '250.0000', gross: '270.2500' },
  lineNet: '250.00',
  lineGross: '270.25',
  rateSource: 'typed',
  labourRateId: null,
}


// KAN-812 — the order in the planner (PL3) as the server works it out.
export function planning(overrides: Partial<OrderPlanningRead> = {}): OrderPlanningRead {
  return {
    dropOff: { at: null, bookingId: null, reserved: false, resources: [] },
    pickUp: { at: null, bookingId: null, reserved: false, resources: [] },
    planned: false,
    plannedFinishAt: null,
    late: false,
    pickUpAtRisk: false,
    pickUpOverdue: false,
    replanCount: 0,
    noShow: null,
    noShowHistory: [],
    noShowPossible: false,
    noShowRefusal: 'service_order_no_show_no_appointment',
    jobs: [{ jobId: JOB_ID, hoursSold: '0.7500', hoursPlanned: '0', people: 0, bookable: true, bookings: [], ...PLAN_NEEDS }],
    ...overrides,
  }
}

/** PL3 as the screenshot of the ticket asks: the job planned on two people, the times set. */
export function plannedOnTwoPeople(): OrderPlanningRead {
  const slot = (at: string, id: string) => ({
    at,
    bookingId: id,
    reserved: true,
    resources: [{ resourceId: 'res-sandra', kind: 'person', label: 'Sandra Keller' }],
  })
  return planning({
    dropOff: slot('2026-12-01T06:30:00Z', 'slot-1'),
    pickUp: slot('2026-12-01T16:30:00Z', 'slot-2'),
    planned: true,
    plannedFinishAt: '2026-12-01T11:00:00Z',
    jobs: [
      {
        jobId: JOB_ID,
        hoursSold: '0.7500',
        hoursPlanned: '4.0000',
        people: 2,
        bookable: true,
        ...PLAN_NEEDS,
        bookings: [
          {
            bookingId: 'booking-1',
            jobId: JOB_ID,
            kind: 'work',
            status: 'booked',
            startsAt: '2026-12-01T07:00:00Z',
            endsAt: '2026-12-01T09:00:00Z',
            resources: [
              { resourceId: 'res-lift', kind: 'workplace', label: 'Lift 1' },
              { resourceId: 'res-marco', kind: 'person', label: 'Marco Bianchi' },
              { resourceId: 'res-lena', kind: 'person', label: 'Lena Hofstetter' },
            ],
            personCount: 2,
            replanCause: null,
            replanSince: null,
            started: false,
          },
        ],
      },
    ],
  })
}
