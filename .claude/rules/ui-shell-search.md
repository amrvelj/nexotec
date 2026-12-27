---
paths:
  - "frontend/apps/dms/src/layout/DmsShell*"
  - "frontend/apps/dms/src/layout/screenSearch*"
  - "frontend/packages/ui-kit/src/shell/GlobalSearch*"
  - "frontend/apps/dms/src/layout/recentRecords*"
---
<!-- Maintainer note. ADR-255, ADR-361, ADR-445; KAN-872, KAN-910, KAN-922, KAN-946, KAN-1332. Split out of ui-shell.md (which loads
beside this file) when it crossed the rule budget (2026-12-26). -->

# The global search

- **Global search (⌘K) covers every kind** (KAN-922, ADR-255): `layout/DmsShell.tsx::buildGlobalSearch` asks
  each context's own list read in parallel — contacts, `/vehicle-mdm/search`, and, each where the session reads that
  screen (`readsScreen`), `/inventory/stock-items`, `/sales/deals`, `/valuations`, `/service-orders` and Parts' articles
  (KAN-1332) — one group per kind, each item opening its record. For all but contacts and vehicles a 403 or 404
  (closed since) drops the group; any other failure fails the search. No search endpoint or
  projection joins contexts; a new kind is one more branch there. Stock's search, own and group view (KAN-941: a sister's car
  by its vehicle record; a sister's pipeline car stays private), finds a whole VIN (KAN-1263), a Stammnummer (as `683.535.588` too) and a
  Kontrollschild through `vehicle.public.search_targets` (ids only); naming a plate's car
  is a plain read in the caller's group (ADR-361).
  A valuation is found by its car's make or model too, a contract by its offer's number. A draft offer is
  found by nothing (KAN-1695, addendum to ADR-445). The article whose number is typed is a read
  of its own, shown first. So is the contract whose number is typed (`/sales/contracts?number=`, KAN-1641, ADR-NEW-1641): a
  cancelled one gave its deal's row back to the offer, so only its own list holds the number; that offer
  (`cancelledContractNumber` set, KAN-1788) is not shown beside it. A cancelled offer or contract says «Storniert» (Anto).
- **Screens are found by name too** (KAN-910 criterion 33, ADR-463, `layout/screenSearch.ts`): the menus, tabs and sections of
  «Verwaltung» for whom the sidebar shows them, filtered by entitlement, and the «Nexotec» ones for staff — one group each
  after the records, at most five, from `shared/administrationMenus.ts`, no request. While the Betrieb is being set up
  (`pending_onboarding`) the API answers its users 404 for every record (D-A-21), so only the screens are searched.
- **Nothing typed: the records opened last** (FR-UI-08, KAN-946, ADR-479): `layout/recentRecords.ts` notes the record a detail
  screen's address names in the user's `recent:<entity>` preference, ten per kind — its id, the Betrieb and when, **never a
  name, plate or number**: the row's words are read from the record when the search opens, so a record gone, merged, of
  another Betrieb or closed to the role has none, nor has a draft offer (KAN-1695); the next older one takes its place. The ten newest of the active Betrieb show. A new kind with a detail
  screen is one more entry in `KINDS`. A record opened in an overlay is not noted.
