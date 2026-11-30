// The planning module's one door (ADR-161, KAN-636; KAN-809). Production code
// outside src/modules/planning/ imports what it needs from here, never from a
// file inside; the router (App.tsx) lazy-loads the page by path so it stays its
// own chunk, and tests may reach in to render what they test.
// architecture/module-boundaries.test.ts enforces it. The booking dialog is the
// one way to change a booking; the order's planning tab (KAN-812) opens it too.
export { BookingDialog, type PlannerOption } from './components/BookingDialog'
// KAN-812: the order's planning tab books work and slots with the planner's own time and
// warning helpers, so a time and a warning read the same on both screens.
export { shiftDay, wallClock, zurichDateTime, zurichInstant, zurichToday } from './plannerTime'
export { unconfirmedWarnings, warningText } from './warningText'
