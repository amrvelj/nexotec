// The parts module's one door (ADR-161; KAN-963): «Teile». Production code outside
// src/modules/parts/ imports what it needs from here, never from a file inside; the router
// (App.tsx) lazy-loads the pages by path so each stays its own chunk. A door never names a page
// and holds re-exports only (architecture/module-boundaries.test.ts).
export { PARTS_PATH, partsTabPath } from './partsOptions'
// KAN-963: the Parts section a supplier contact's page renders (section 3.2).
export { SupplierPartsSection } from './components/SupplierPartsSection'
