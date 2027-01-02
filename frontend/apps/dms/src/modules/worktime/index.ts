// The worktime module's one door (ADR-161; KAN-1873, «Zeit»). Production code outside
// src/modules/worktime/ imports what it needs from here, never from a file inside; the router (App.tsx)
// lazy-loads the page by path, and tests may reach in to render what they test.
// architecture/module-boundaries.test.ts enforces it. Verwaltung › Arbeitszeit is the admin module's.
export { AbsenceLabel } from './components/AbsenceLabel'
export { PhoneToday } from './components/PhoneToday'
export { StampControl } from './components/StampControl'
