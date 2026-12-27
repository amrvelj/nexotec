---
paths:
  - "app/aftersales/**/contact_orders.py"
  - "app/aftersales/services/order_grid.py"
  - "tests/aftersales/test_kan1668*"
  - "frontend/apps/dms/src/modules/aftersales/components/ContactOrdersLine*"
  - "frontend/apps/dms/src/modules/aftersales/contactOrders.ts"
  - "frontend/apps/dms/src/modules/aftersales/useContactOrdersFilter.ts"
  - "frontend/apps/dms/src/modules/aftersales/pages/ServiceOrdersListPage*"
  - "frontend/apps/dms/src/modules/contact/components/contact-detail/contactOrdersLine*"
  - "frontend/apps/dms/src/i18n/locales/*/contactOrders.json"
---
<!-- Maintainer note. KAN-1668 (UIR-44). Of its own because aftersales.md is at its budget. The guide for a
new order (KAN-1361) is the next user of the line. Last verified against the branch of KAN-1668 (2026-12-27). -->

# «Werkstattaufträge: 1 offen · 6 erledigt»: a contact's orders

- **One function decides** what is open and what is done: `services/contact_orders.py::standing_of` (draft,
  accepted open; «Rechnungsbereit» done; cancelled not counted; Anto released the reading 2026-12-27). Every count
  and the list's `contactOrders` use it; a new `ServiceOrderState` fails `test_kan1668_contact_orders.py` until it
  is decided. It is not `OPEN_STATES`, which says whether an order may still be changed.
- **A contact's orders** name them as ordering party, invoice recipient or driver, once each, in the acting
  Betrieb only (ADR-014: the contact is the group's, the order the Betrieb's). They follow a merge because
  `aftersales.contact_merged` moves the orders.
- **`GET /v1/service-orders/contact-counts`** (`contactId` one to fifty, `exceptOrderId`; `api/contact_orders.py`,
  included before the order's router) answers one entry per id, 0 and 0 for one no order names, never a 404.
  `GET /v1/service-orders` takes `contactId` and `contactOrders` (400 without the contact). An id is no grid column.
- **The line** is `ContactOrdersLine`, through the module's door: the order's header (the others:
  `exceptOrderId`), the contact's page (every tab), «Neuer Auftrag» once the contact is chosen. Several contacts on
  one screen pass the same `contactIds` and share one request. No right or no workshop: no line, no request, never a
  zero. `contact` learns nothing about orders; the browser asks.
- **A number opens the list narrowed** (`useContactOrdersFilter`): the address holds it, a chip without an editor
  shows it (`GridFilterChip.editable: false`), no saved view stores it, as none stores the search text. From an
  order's header the list holds that order too: the address names a contact, not an order.
