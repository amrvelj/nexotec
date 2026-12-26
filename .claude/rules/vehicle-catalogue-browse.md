---
paths:
  - "app/vehicle/api/catalogue*.py"
  - "app/vehicle/services/catalogue_browse.py"
  - "app/vehicle/services/catalogue_grid.py"
  - "app/vehicle/services/catalogue_tree.py"
  - "app/vehicle/models/catalogue_tree.py"
  - "app/vehicle/schemas/catalogue.py"
  - "tests/vehicle/test_catalogue_browse*.py"
  - "tests/vehicle/test_kan461_catalogue_grid.py"
  - "tests/vehicle/test_kan98*.py"
  - "tests/vehicle/test_kan931_*.py"
  - "tests/architecture/test_catalogue_browse_asks_the_provider_at_most_once.py"
  - "frontend/apps/dms/src/modules/vehicle/**/*atalogue*"
  - "frontend/apps/dms/src/modules/vehicle/**/*atalogue*/**"
  - "frontend/apps/dms/src/modules/vehicle/brandNames*"
  - "frontend/apps/dms/src/i18n/locales/*/catalogueBrowse.json"
---
<!-- Maintainer note (stripped before Claude sees it). Split out of vehicle-catalogue.md by KAN-1303 (that file sat at
its byte budget): ADR-112 as amended, KAN-892, KAN-917, KAN-932, KAN-981, KAN-989, KAN-1257, ADR-391, KAN-1288.
Last verified against main@4d5f9bf (2026-12-22). -->

# Catalogue browse and the catalogue grid

The master data, single lookups and codes: `vehicle-catalogue.md`; details on opening a car: `vehicle-catalogue-details.md`.

## Browse reads the stored brand tree (ADR-112 as amended, KAN-892)
- `services/catalogue_browse.py` answers brands, model groups, a page of variants (25, ours) and
  facet values from the stored tree (`vehicle-catalogue.md`) — «Nur aktuelle Modelle» (`currentOnly`, PRD NurNeue; KAN-932) narrows
  all three to what is still produced (no end of its own nor its generation's, KAN-989), on by default in `build`, off in `record` (KAN-917); a model without the provider's group key is one group per name and first
  year under a key of ours (`m-…`, `derived_model_group_key`; never stored on master data): zero provider requests while
  fresh, one when absent or stale (`test_catalogue_browse_asks_the_provider_at_most_once.py`).
  **The drill-down is model → generation → filters** (Anto, 2026-12-04; KAN-981): a model group is one
  model in one generation and carries the model's name (`model`); the screen lists each model once,
  its generations as chips with «Alle»; `model` (exact name, needs the brand, else 422
  `brand_required`) scopes the page and the facets to every generation, `modelGroupKey` to
  one; `yearMin`/`yearMax` keep a version produced in some year of the range (its own start and end,
  else its model's; no end at all = still produced; no start = dropped once a year is asked); every
  number filter offers «zwischen» (ADR-102), a year sent whole.
  The filtered list, model-group list and distinct facets (refused to external clients) are retired. A shown row is stored once (`store_seen_variants`, fill-NULL, **no
  price**: the tree's latest list price is shown, `isNet` null, stored on open — Anto).
- **«Baujahr bis»** in the catalogue grid (KAN-1257, Anto 2026-12-21; ADR-391): a version with no end of its own ends
  with its generation (KAN-989) in the cell, the filter and the sort (`catalogue_tree.end_year`, stored as `vehicle-catalogue.md` says). «Laufend» (no end of its own nor its generation's) ends in every
  year from this year on: a condition keeps it when one of those years meets it; it sorts as the latest end.
- **A form field never asks the provider** (KAN-948): `GET /catalogue/brands?storedOnly=true` reads the stored list, however
  old; nothing stored → `unavailable`. `BrandField`, a make typed by hand, proposes from it and once left spells a full name
  as the catalogue does, second names included (`brandNames.ts`, a fixed list); the server rewrites nothing.
- A query without a brand or model group, a key that is no name, or an unknown kind or filter value
  is the user's 422 **before the gateway** — no breaker charge, no call-log row.
- Filters on the tree's raw codes: a canonical code via `ProviderCodeMap` (unmapped = 422; an unknown
  facet code is a gap, not offered); free text over model and version. Since KAN-461 PR-4d every grid column
  sorts and filters over the tree through the list-query layer (`catalogue_grid.py`, `sort` and `filter=`;
  ADR-391, `ui-grid-filters.md`); the older per-field `…Min`/`…Max` and coded parameters are retired (KAN-1250) —
  `filter=` is the one way, beside `q` and `yearMin`/`yearMax`. No CO₂, size class
  or euro norm (the tree has none); no «is not» on a coded field.
- **States, never errors** (Anto): no connection → `notConfigured`, a 403 or `ident_basis` not
  granted → `notInContract`, failure or timeout with nothing stored → `unavailable` — each a 200 with
  `state`. A `notInContract` answer carries `refusal {operation, licenceOption}` (KAN-767; a refused
  tree is `catalogueTree`): the query refused; the option only when recorded as not granted (title «Katalog nicht im Vertrag»), else
  none and the neutral title «Abfrage vom Anbieter abgelehnt» (Anto, 2026-11-19).
- **«Nur leere»** (KAN-1288; ADR-377 (2)): «Baujahr von» offers it — a version with no start of its own whose model has
  none shows no year. «Baujahr bis» does not: its empty end is «Laufend», which reaches every year from this year on
  and is what «Nur aktuelle Modelle» lists.
