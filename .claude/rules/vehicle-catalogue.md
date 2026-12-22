---
paths:
  - "app/vehicle/api/catalogue*.py"
  - "app/vehicle/services/catalogue*.py"
  - "app/vehicle/services/energy_rating.py"
  - "app/vehicle/services/reference_codes.py"
  - "app/vehicle/services/provider.py"
  - "app/vehicle/services/provider_valuation_input.py"
  - "app/vehicle/models/catalogue*.py"
  - "app/vehicle/models/energy_rating.py"
  - "app/vehicle/models/provider.py"
  - "app/vehicle/daily_jobs.py"
  - "app/vehicle/schemas/catalogue.py"
  - "app/vehicle/schemas/spec_block.py"
  - "tests/vehicle/test_catalogue_*.py"
  - "tests/catalogue_lookup_support.py"
  - "tests/vehicle/test_vehicle_catalogue*.py"
  - "tests/vehicle/test_vehicle_energy_rating.py"
  - "tests/vehicle/test_vehicle_provider.py"
  - "tests/vehicle/test_provider_code_map_seed.py"
  - "tests/vehicle/test_seed_demo_provider_code_map.py"
  - "tests/vehicle/test_kan194_legacy_mapping_gap_code_groups.py"
  - "tests/vehicle/test_kan587_*.py"
  - "tests/vehicle/test_kan75_colour_tyre_code_map.py"
  - "tests/colour_tyre_code_map_support.py"
  - "tests/architecture/test_catalogue_browse_asks_the_provider_at_most_once.py"
  - "tests/architecture/test_no_bulk_catalogue_retrieval.py"
  - "scripts/seed_demo_provider_code_map.py"
  - "scripts/import_bfe_energy_ratings.py"
  - "frontend/apps/dms/src/modules/vehicle/**/*atalogue*"
  - "frontend/apps/dms/src/modules/vehicle/**/*atalogue*/**"
  - "frontend/apps/dms/src/i18n/locales/*/catalogueBrowse.json"
  - "frontend/apps/dms/src/modules/vehicle/components/MappingGapsQueue.tsx"
  - "tests/vehicle/test_kan98*.py"
  - "tests/vehicle/test_kan931_*.py"
  - "tests/vehicle/test_kan461_catalogue_grid.py"
---
<!-- Maintainer note (stripped before Claude sees it). Summarises ADR-013 as amended by ADR-075,
ADR-042, ADR-044, ADR-072, ADR-111, ADR-112, ADR-123 and the identAPI test agreement's single-lookup
rule (KAN-485, ADR-023 as amended), cut from vehicle.md by KAN-614. Last verified against main@e3ef324 (2026-12-21). -->

# The catalogue: master data, browse, details, codes

## What is shared and what is not (ADR-013, ADR-075)
- **Variant master data is global** (auto-i-dat's written permission): `Brand`, `ModelGroup`,
  `ModelVariant` (spec block and list price), `VariantPrice`, `TypeApproval`, the raw codes a
  variant was read from and the energy rating and per-gearbox labels a lookup stored (ADR-142) — no `tenant_id`, readable by every
  Betrieb with or without a contract. **Licensed details are tenant-partitioned**: options, option
  features and relations, colours, tyres, images (`TenantScopedMixin`). Widening the share, or
  adding another provider's master data, is a new decision — never a side effect.
- What a lookup stored is kept indefinitely and shared (Anto); the plate-lookup cache keeps its
  30-day TTL. What is never done is retrieving or storing the whole catalogue.

## Single lookups only, for every provider (identAPI test agreement; KAN-485)
- No full seed, no daily delta, no `FzKeyChanged` nor the identAPI's own changed-keys list
  `GET /vehiclecatalog/mutations/{sinceDate}` (refused by path and by method name, KAN-589),
  **no daily job reaching a vehicle-data or catalogue provider through the gateway (KAN-485)** — the demo
  provider too; the only daily provider calls are Google Business Profile's per-binding drift check and
  horizon push (KAN-798, ADR-205 amended); a connected-account grant revoker (KAN-559) is not a gateway provider. A variant enters only through identification or a browsed page;
  every variant either returns is stored through `upsert_model_variant` / `store_seen_variants`.
  `test_no_bulk_catalogue_retrieval.py` refuses `page[number]` outside the adapter and any
  catalogue query inside a loop or comprehension (none allow-listed since KAN-892). A catalogue
  lookup asks for `page[number]=0` (KAN-1021; without a page number it is declined, KAN-1014).
- **The brand tree and brand list** (KAN-892; auto-i-dat's mail, 2026-12-01; ADR-112/ADR-023
  amended) are stored once for every Betrieb (`catalogue_tree.py`, global): fetched on a user's
  open or identification, never by a job, after 30 days again; claim and store under an advisory lock, fetch with no
  transaction open; any failure ends the claim, old data serves (15 min without asking); a 403'd
  fetch is `notInContract`; an empty tree or list is never stored. `fetch_catalogue_tree`: ONE
  brand and ONE vehicle type, one request, with `modelGeneration=true` (KAN-917, Anto 2026-12-02,
  ADR-112 amended); never without a brand, `extended` or a loop (guard 5). A tree stored under an
  older request shape (`tree_shape` < `TREE_SHAPE`) is stale whatever its age, still served while
  its re-fetch fails.
- **A stored variant's end (`model_year_to`) is its own, else its generation's** (KAN-989; KAN-1283, Anto):
  a browsed row via `to_master`, an identified one from its tree by provider and FzKey (`stored_end_year`).
  Identification fetches the brand's tree first (`ensure_generation_tree`,
  KAN-1289): ≤1 request; none if fresh, unlicensed, the answer spans brands, 15 min after a failure, a day after its 403.
- A sync visit fills a variant's NULL fields and never overwrites a set one; resolving a mapping
  gap fills what the gap left NULL — on variants, provider configurations (never an advisor's value
  or an override, never a host's frozen snapshot), options, colours and tyres, per tenant.

## Browse reads the stored brand tree (ADR-112 as amended, KAN-892)
- `services/catalogue_browse.py` answers brands, model groups, a page of variants (25, ours) and
  facet values from the cache above — «Nur aktuelle Modelle» (`currentOnly`, PRD NurNeue; KAN-932) narrows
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
  with its generation (KAN-989) in the cell, the filter and the sort (`catalogue_tree.end_year`, stored as above). «Laufend» (no end of its own nor its generation's) ends in every
  year from this year on: a condition keeps it when one of those years meets it; it sorts as the latest end.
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
- The demo provider needs the real code map copied (`scripts/seed_demo_provider_code_map.py`) or
  every code is a gap. The script then resolves each open demo gap it has just mapped through
  `catalogue_admin.resolve_gap` (no actor, its reason audited; KAN-649), filling what the gap left
  NULL; re-run it after a deploy that seeds new `auto_i_dat` mappings.

## Details load once per Betrieb when the car is opened (ADR-123)
Detail states, the open's locks, «Neu laden», the energy label, tyres, options and colours:
`vehicle-catalogue-details.md`.

## Codes (ADR-044)
- Provider codes never appear in application code: canonical taxonomy + `ProviderCodeMap`, keyed
  `(provider, vehicle_kind, code_group, provider_code)` — `vehicle_kind` the raw kind, `code_group`
  the semantic list code; never a numeric CodeGrpNr (`resolve_provider_code` refuses one). The
  adapters decode nothing: colour area, axle and tyre type arrive raw and resolve through the map.
- An unmapped code of a code-mapped field becomes a `mapping_gap` (FR-C-10), never a silent
  default. **A code the provider did not send is no value and no gap** (Anto): a colour without one
  is hidden, a tyre without an axle reads «Nicht zugeordnet» (revisit with real data).
- A motorcycle's `drive` is a stroke count, not a drivetrain: sync routes it to `engine_cycle`
  by the **resolved** `vehicle_kind`, never a raw code (unmapped kind: `drivetrain`); browse shows
  motorcycles none (KAN-899). The seeded map (`7c4e9a2b6d13`, asserted by `tests/vehicle/test_provider_code_map_seed.py`)
  is the identAPI's live map — except option groups: the live API sends a word (Aussen, Innen,
  Kommunikation, Sicherheit, Pack), seeded by `fe2995ff3d36` (KAN-980, asserted in the same test file);
  that seed's numeric `Gruppe` rows are not what it sends. The spec block's reference fields are code-mapped too; `euronorm` has
  no seeded rows yet — a gap on every lookup until mapped. `category` is the **size class**
  (`vehicle_class`: micro … luxury, seeded for passenger cars by `8e2b6c4f1a97`; Anto, KAN-587); the
  type-approval class (M1, N1 …) is `homologation_class`, its own list and spec field, which no
  provider sends — entered by hand.
- Provider text (option and colour names) is stored and rendered **as delivered**, never translated;
  only our canonical reference data is translated. An option keeps the identAPI's four texts
  beside `description` (KAN-595, ADR-143: `description_de/fr/it/en`), copied by the server from the
  Betrieb's own catalogue row into a configuration option and frozen on Sales' factory-option
  lines (`label_de/fr/it/en`); screens read the UI language, the offer document its own language,
  each falling back to the delivered text — never a loud marker.
- Typenschein ↔ variant is many-to-many (`type_approval_number` indexed, not unique; use
  `find_model_variants_by_type_approval`). Keep the provider's full image URL — no proxy.

## Catalogue administration
The mapping-gap queue is `/catalogue?tab=mapping-gaps`; brands are created and renamed on
`/catalogue?tab=brands`, a tab platform staff alone see (`require_access_role()`): the code is set
once, the name edited with If-Match. `valuation` is its own context (`valuation.md`).
