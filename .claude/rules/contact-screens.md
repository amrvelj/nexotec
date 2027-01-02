---
paths:
  - "frontend/apps/dms/src/modules/contact/pages/Contact*"
  - "frontend/apps/dms/src/modules/contact/pages/contactScreens*"
  - "frontend/apps/dms/src/modules/contact/components/Contact*"
  - "frontend/apps/dms/src/modules/contact/columns/**"
  - "frontend/apps/dms/src/modules/contact/components/contactRowMenu*"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/ContactDetailContent*"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/MergeContact*"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/address*"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/Overview*"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/Contact*"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/contact*"
  - "frontend/apps/dms/src/shared/address/**"
  - "frontend/apps/dms/src/architecture/address-autocomplete-never-reaches-the-api.test.ts"
  - "tests/platform/test_kan37_address_autocomplete.py"
  - "frontend/apps/dms/src/modules/aftersales/components/ContactChooseDialog*"
---
<!-- Maintainer note. PRD-Contacts v2.2 (FR-22 as amended by KAN-468); ADR-061 (as amended
2026-10-30), ADR-101. Split out of contact.md by KAN-751 (2026-11-18) to keep it within its
budget; the backend rules stay in contact.md (the channels in contact-channels.md, KAN-1908), vehicle parties in contact-vehicle-party.md. Last verified against main@e3ef324 (2026-12-21). -->

# Contact screens

- **One row menu** (ADR-061): list and detail render their actions from `contactRowMenu`. The
  detail's primary is «Neue Offerte», its alternative «Fahrzeug verknüpfen»; for a user who does not
  read Verkauf (`useReadsScreen`) or may not write `sales_offers` (KAN-884, ADR-104), «Fahrzeug
  verknüpfen» is the primary and there is no alternative (KAN-377); «Neuer Vertrag» likewise needs
  `sales_contracts`, on the list's row menu and the empty Offerten tab too. **No
  «Bearbeiten»**: every field is edited inline (Anto, KAN-468). The list's row menu opens the
  record with «Öffnen». Fields, contact points, do-not-contact, both blocks and the merge show an editor or
  action only with `contacts`, linking a car and ending its entry only with `contact_vehicle_links`; without
  the right the values stay as text (`RepeatableRowGroup`'s `readOnly`, KAN-1649). A contact card offers `tel:` / `mailto:` links and marks the preferred
  channel.
- **Address autocomplete** (ADR-101): the create form's address block (under «Weitere Angaben») and the detail's address
  editor carry one `AddressSearchField` while the Betrieb's switch is on and the platform holds a
  Google key. A pick fills street, house number, postal code, locality and country; every field
  stays editable, line 2 is never touched, the canton stays derived (Google's
  `administrative_area_level_1` is discarded). Suggestions are restricted to the form's country,
  never persisted or logged; the picked address is written through the same POST/PATCH as a typed
  one. Off, the forms are unchanged.
- **Refusals are said in the user's language** (`ui-i18n-refusals.md`): every one carries a
  `details.reason`. A new one adds its key to `REASON_KEYS` (`shared/apiRefusal.ts`, said through
  `apiRefusalText`) and its four translations (the raising context's shard, `ui-i18n.md`) — `apiRefusal.test.ts` and
  `tests/test_frontend_knows_backend_refusals.py` fail otherwise. The merge and link surfaces
  (`MergeContactModal`, `shared/partyAllocationRefusal.ts`) map their own reasons first.
- **A new contact is one page** (KAN-1308; Anto, 22.12.2026), wherever `ContactCreateFlow` opens: «Privatperson» / «Firma»
  is a choice at its top (changing it keeps what was typed), then the salutation (a person's only, the first field:
  ADR-380 (13), KAN-1206) and name, or company, legal form and UID; phone and e-mail; correspondence language; roles. Every
  other field is under «Weitere Angaben», folded at first, opened by a refused save that names a field inside. No field
  is dropped; what is required and what is sent are the two-step form's, except that a company never sends a salutation.
- **The contact list on the new grid** (KAN-1206, UIR-03; Anto, 22.12.2026, «A» on 1–3): tabs Alle, Meine (Betreuer is me),
  Kunden (the role), Interessenten, Gesperrt (`blocks`: either block) with counts (`contactViews.ts`); columns Nr., Name,
  Rollen, Sperre, Telefon (mobile, else landline, else work: `grid_phone`; ★ when the phone is preferred), Ort, E-Mail, then
  automatic Typ, Sprache, Status, Betreuer, Tags, Geändert; what were chips (type, role) are filters on their columns; the
  search and Export / Print of ticked rows (D-25) as before.
- **One contact picker** (KAN-946): `ContactPickerDialog`, through the module's door, serves the deal's buyer, a sold car's keeper and the
  workshop order's parties (`aftersales/components/ContactChooseDialog.tsx`): number, name, postal code, locality and
  phone (as the list picks it) per row; «Keine Treffer» only once a search answered; its create path opens the Contacts module's own
  `ContactCreateDialog`. Never hand-build another picker over `GET /contacts`.
