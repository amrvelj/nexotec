import type { ClockRead, MyDayRead, WorkshopJobCardRead, WorkshopJobRead, WorkshopPositionRead } from '../../../api/types'
import { ALL_ENTITLEMENTS, ALL_READABLE_MODULES } from '../../../test/fakeBackend'
import { zurichInstant, zurichToday } from '../../planning'

// KAN-814 part 4b — the technician's phone: Lea Meier, a technician, on today's Zurich day.

export const TODAY = zurichToday()
export const at = (time: string) => zurichInstant(TODAY, time)

export const LEA = 'user-lea'
export const JOB_A = 'job-a'
export const JOB_B = 'job-b'
export const POS_A = 'pos-a'
export const POS_B = 'pos-b'
export const ORDER_A = 'order-a'
export const ORDER_B = 'order-b'

export const technicianSession = {
  user: {
    id: LEA, dealershipId: 'dealership-1', firstName: 'Lea', lastName: 'Meier', email: 'lea@example.ch', phone: null,
    role: 'technician', accessRoles: ['technician'], isDealerManager: false, employmentStatus: 'active',
    authIdentityId: 'auth-lea', status: 'active', version: 1, createdAt: '2026-01-01T00:00:00Z', updatedAt: '2026-01-01T00:00:00Z',
  },
  activeDealership: { id: 'dealership-1', legalName: 'Garage Muster AG', status: 'active' },
  memberships: [{ id: 'dealership-1', legalName: 'Garage Muster AG' }],
  entitlements: ALL_ENTITLEMENTS,
  readableModules: ALL_READABLE_MODULES,
  writableCapabilities: ['workshop_clock'],
}

export function card(overrides: Partial<WorkshopJobCardRead> = {}): WorkshopJobCardRead {
  return {
    jobId: JOB_A, jobName: 'Klimaservice', jobAdditionNumber: null, serviceOrderId: ORDER_A, orderNumber: 'SA-2026-00019', orderState: 'accepted',
    vehicleId: 'car-a', vehicleLabel: 'VD 498605 · Skoda Kodiaq', plate: 'VD 498605', carHere: true,
    answerState: 'accepted', stopped: false,
    planned: [{ startsAt: at('07:30'), endsAt: at('09:30'), workplaceLabel: 'Bühne 2' }],
    myClockRunningSince: null, labourOpen: 1, labourDone: 0,
    ...overrides,
  }
}

export function clock(overrides: Partial<ClockRead> = {}): ClockRead {
  return {
    id: 'clock-1', serviceOrderId: ORDER_A, orderNumber: 'SA-2026-00019', jobId: JOB_A, jobName: 'Klimaservice', jobAdditionNumber: null,
    positionId: POS_A, positionText: 'Klimaanlage prüfen', userId: LEA, userLabel: 'Lea Meier',
    startedAt: at('08:35'), stoppedAt: null, stopCause: null, clockedMinutes: '0.00', countedMinutes: '0.00',
    ...overrides,
  }
}

export function position(overrides: Partial<WorkshopPositionRead> = {}): WorkshopPositionRead {
  return {
    id: POS_A, sortIndex: 1, kind: 'labour_time', state: 'open', text: 'Klimaanlage prüfen',
    time: { quantity: '1.5', unit: 'hours', workUnitsPerHour: null, hours: '1.50' },
    checkNeeded: false, doneAt: null, doneByLabel: null, clockedNow: [],
    clockedMinutes: '113.00', countedMinutes: '107.00',
    ...overrides,
  } as WorkshopPositionRead
}

export function job(overrides: Partial<WorkshopJobRead> = {}): WorkshopJobRead {
  return {
    serviceOrderId: ORDER_A, orderNumber: 'SA-2026-00019', orderVersion: 7, orderState: 'accepted',
    vehicleId: 'car-a', vehicleLabel: 'VD 498605 · Skoda Kodiaq', vehicleVin: 'TMBJJ7NS0K8000001', plate: 'VD 498605', carHere: true,
    jobId: JOB_A, jobName: 'Klimaservice', jobAdditionNumber: null, answerState: 'accepted', stopped: false,
    positions: [position(), position({ id: 'pos-text', kind: 'text', text: 'Pfeifen beim Bremsen vorne links', time: null })],
    myClocks: [], myRunningClock: null, failedCheck: null,
    ...overrides,
  } as WorkshopJobRead
}

export function myDay(overrides: Partial<MyDayRead> = {}): MyDayRead {
  return { runningClock: null, jobs: [card()], ...overrides }
}
