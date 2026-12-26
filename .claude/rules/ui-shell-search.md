---
paths:
  - "frontend/apps/dms/src/layout/DmsShell*"
  - "frontend/packages/ui-kit/src/shell/GlobalSearch*"
  - "frontend/apps/dms/src/layout/recentRecords*"
---
<!-- Maintainer note. ADR-255, ADR-361, ADR-445; KAN-872, KAN-922, KAN-946, KAN-1332. Split out of ui-shell.md (which loads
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
  A valuation is found by its car's make or model too, a contract by its offer's number. Only ⌘K sends `draftByNumber`
  (ADR-445): a draft is found by its whole number, never on the grid. The article whose number is typed is a read
  of its own, shown first.
- **Nothing typed: the records opened last** (FR-UI-08, KAN-946, ADR-NEW-946-d): `layout/recentRecords.ts` notes the record a detail
  screen's address names in the user's `recent:<entity>` preference, ten per kind — its id, the Betrieb and when, **never a
  name, plate or number**: the row's words are read from the record when the search opens, so a record gone, merged, of
  another Betrieb or closed to the role has none. The ten newest of the active Betrieb show. A new kind with a detail
  screen is one more entry in `KINDS`. A record opened in an overlay is not noted.
