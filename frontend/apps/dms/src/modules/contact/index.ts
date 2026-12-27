// The contact module's one door (ADR-161, KAN-636). Production code outside
// src/modules/contact/ imports what it needs from here, never from a file
// inside; the router (App.tsx) lazy-loads the pages by path so each stays its
// own chunk, and tests may reach in to render what they test. A door never
// names a page (rule 4): ContactDetailContent, which the Vehicle 360, the
// valuation detail, the contract page and the offer workspace overlay, lives
// in components/. What the shell or several modules use is in src/shared/.
// architecture/module-boundaries.test.ts enforces it.
export { ContactCreateDialog } from './components/ContactCreateDialog'
// KAN-946 — the one contact picker (§ The picker): the deal's buyer and the workshop order's parties.
export { ContactPickerDialog } from './components/ContactPickerDialog'
export { ContactDetailContent } from './components/contact-detail/ContactDetailContent'
// KAN-927 — the deals grid Contact 360 shows, rendered by the Stock detail for one car.
export { OffersContractsTab, toContactDealRows } from './components/contact-detail/OffersContractsTab'
// KAN-466 — the contact groups a Betrieb offers: the contact's own pickers, and Verwaltung's switches for them.
export { contactGroupsKey, useContactGroups } from './hooks/useContactGroups'
