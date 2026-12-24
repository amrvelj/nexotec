---
paths:
  - "app/core/list_query.py"
  - "frontend/packages/ui-kit/src/datagrid/**"
  - "frontend/apps/dms/src/pages/*ListPage*"
  - "frontend/apps/dms/src/modules/*/pages/*ListPage*"
  - "frontend/apps/dms/src/pages/listGrids*"
  - "frontend/apps/dms/src/pages/IntegrationPlatformView*"
  - "frontend/apps/dms/src/modules/stock/components/GroupStockGrid*"
  - "frontend/apps/dms/src/modules/vehicle/components/catalogue/CatalogueBrowseGrid*"
  - "frontend/apps/dms/src/*Options.ts"
  - "frontend/apps/dms/src/modules/*/*Options.ts"
  - "frontend/apps/dms/src/shared/gridSchema.ts"
  - "frontend/apps/dms/src/api/gridSchemas.json"
  - "frontend/apps/dms/src/hooks/useViewsAndFiltersLabels*"
  - "frontend/apps/dms/src/hooks/useSavedViews.ts"
  - "frontend/apps/dms/src/hooks/*ersistedPreference*"
  - "frontend/apps/dms/src/hooks/useSortInUrl*"
  - "frontend/apps/dms/src/hooks/useGridPreferences.ts"
  - "frontend/apps/dms/src/components/dataExport/ExportsGrid*"
  - "frontend/apps/dms/src/components/translations/UiStringsPanel*"
  - "frontend/apps/dms/src/components/translations/MissingTranslationsCard*"
  - "frontend/apps/dms/src/components/translations/StandardTextSeedsPanel*"
  - "frontend/apps/dms/src/pages/ReferenceDataPage*"
  - "frontend/apps/dms/src/pages/StandardTextsPage*"
  - "frontend/apps/dms/src/architecture/grid-filters*"
  - "app/**/services/*_grid.py"
  - "tests/platform/test_kan461_user_grid.py"
  - "app/core/updated_since.py"
  - "app/integration/models/connection.py"
  - "frontend/apps/dms/src/shared/useSearchParamsPatch*"
  - "frontend/apps/dms/src/architecture/url-writes-compose*"
  - "frontend/apps/dms/src/architecture/saved-view-is-applied*"
---
<!-- Maintainer note. ADR-056, ADR-058, ADR-102, ADR-179. Split out of ui-grid.md by KAN-743
(2026-11-17): what a grid with filters, views or URL state needs; every grid's rules stay there.
Last verified against main@e3ef324 (2026-12-21). -->

# Grid filters, views and URL state

- **The conditions ADR-377 (3) adds (KAN-1204):** a field's one filter may be a set (`in`: an enum's codes by commas, a
  text's values as a JSON array — a value may hold a comma; ≤ `MAX_SET_VALUES`), both bounds (`between`, inclusive; a date
  also `atLeast`/`atMost`, whole days in the session zone) or «Nur leere» (`isEmpty`: no value, or an empty text; offered
  only on a mapped column that is nullable — never on a NOT NULL one, Anto «A», nor a worked-out one unless its spec names it in
  `operators` and its builder or expression answers it, KAN-1287); a set's
  «(leer)» is its empty member (`EMPTY_SET_VALUE`, once, where «Nur leere» is offered). A bound drops a record without a
  value; `notEquals`/`isNot` keep it. A derived column's `filter_builder` is never asked for a set or a day bound (composed from its
  `equals`, `after`, `before`).
  **Served since UIR-01 PR 3e** but a text's set (`NOT_YET_SERVED`: offered only with values to tick, which no endpoint
  gives); the kit carries them (`FilterPredicate.values`, a date's bounds as ISO days, `isEmpty`; `listQueryFilter`
  sends each; ADR-397). The older `FilterBuilder` neither offers nor edits them (`builderConditionsForField`); the guard holds
  a field to what is served, the builder to it but `isEditorOnlyCondition`, and the editor to those (`editorConditionsForField`).
  The one editor is the kit's `FilterEditor` (labels `useFilterEditorLabels`; a column's own «Nur …» is
  `FilterFieldDef.emptyLabel`; a rank-sorted one, `sortsByRank`, sorts «Aufsteigend»/«Absteigend», Anto); it opens from a
  heading's sign (`DataGrid` `headingFilters`, its own Tab stop, never sorting) and «Filter» (`GridFilterPanel`; `hooks/useGridFilterLabels.ts`);
  a chip (`gridFilterChips`, `GridToolbar` `filter.chips`) edits there.
- **List-query layer** (ADR-179, `app/core/list_query.py`): one column registry per entity; `sort` and
  `filter=field:op[:value]` over it, 422 outside, served at `…/grid-schema` and generated into `src/api/gridSchemas.json` (`make generate-frontend-types`). A grid on it (Stock; Contacts since
  KAN-461 PR-2, ADR-321, its worked-out columns deferred `grid_*` expressions on `Contact`; Vehicles since PR-3,
  `vehicle/services/vehicle_grid.py`, ADR-340; the articles list, `parts/services/article_grid.py`; the rest below) takes filter fields, `sortableFields` and default visibility from the schema — never a hand list or `meta.sortField`. The workshop
  order list (KAN-848, KAN-858, `aftersales/services/order_grid.py`) does the same: filters from the schema, sent
  with `listQueryFilter`; its registry ∪ `SERVICE_ORDER_EXCLUDED_COLUMNS` is held to the model, as Stock's. Valuations too (KAN-461 PR-4a,
  `valuation/services/valuation_grid.py`): vehicle and status are deferred `grid_*` expressions, the status sorting by its
  rank (draft, valid, expired, used); the plate typed on the valuation is a default column, filtered in any spelling (Anto, 2026-12-15). Vehicles' «Kontrollschild» (KAN-1168) is the current plate in the caller's group's register, bound per request (`vehicle_grid.vehicle_columns(group_id=…)`); Stock's (KAN-1129 PR-4b, ADR-384) is Vehicle's answer bound per request (`stock_grid.stock_item_columns(read_stock_plates(…))`), never Vehicle's SQL. Users (KAN-461 PR-4b, `identity/services/user_grid.py`): its column ids predate the schema and stored layouts name them, so a column names its field in `meta.sortField`, dropped unless the schema sorts it, and takes the schema's default visibility; every column sorts and filters, the worked-out ones as deferred `grid_*` expressions on `User` (access, sites, colleagues' names), «Weitere Betriebe» bound per request to the sister Betriebe the reader may see (`user_grid.user_columns(visible_dealership_ids=…)`, KAN-199; ADR-371). The Sales list (KAN-461 PR-4c, `sales/services/deal_grid.py`): every column of the deal row, `meta.sortField` as on Users; the status a deferred `grid_*` expression read as the cell shows it, one «Offen» for an open offer and a pending contract, sorting open, confirmed, invoiced, cancelled (ADR-375); no draft listed; its queues are tabs (`salesViews.ts`), ANDed with filters.
- **Text order** (ADR-190; Anto, 2026-11-18): every `SortField` over a word column sorts under the ICU collation
  `nexotec_text_sort` (case ignored, Ä/é beside A/e, one order for every language; `app/core/text_collation.py`); a code
  or identifier column (VIN, numbers, phone, a code or key) is `info=IDENTIFIER_TEXT` and keeps byte order. A fixed
  `order_by` on a word column wraps it in `TextSortKey(column)`, and a list that is not a query's rows (a provider's answer)
  is ordered with `sort_by_text(db, items, key)` — never a `.lower()`/`casefold()` key (KAN-769;
  `test_fixed_word_sorts_use_the_collation.py`). An index behind a word sort
  is declared over `text_sort_index_key` (`test_text_sort_indexes_use_the_collation.py`), left out of autogenerate (its
  reflection drops the collation; `pg_get_indexdef` compares it), so its migration is hand-written; a test asks the database for
  the expected order (`tests/text_sort_support.text_sort_order`), never plain `sorted()`.
- **ADR-056** — grid state (search, filter, sort, tab, scope) lives in the URL, the shareable unit.
  Layout and density stay out of it: they belong on the user preference record. A grid's filters
  parameter is read by `src/shared/filtersParam.ts::parseFiltersParam` alone (KAN-1241; malformed →
  no filters, a non-predicate entry dropped; `architecture/filters-param-has-one-reader.test.ts`);
  a grid sharing its page's URL with another keeps its own keys (`sessionSort`, `connectionsQ`,
  `wagenbuchSort`; KAN-1240, KAN-1244, KAN-947). Every screen writes its URL through
  `shared/useSearchParamsPatch` (KAN-1110), so two writes in one handler compose;
  `architecture/url-writes-compose.test.ts` refuses the router's setter (its two exceptions are named there).
- Saving a view applies it: a grid keeping an applied view id sets it from `useSavedViews().saveView`'s returned id
  (`architecture/saved-view-is-applied.test.ts`, KAN-1181).
- **ADR-058** — views and filters are **one control**, labelled with the current view. A
  user-defined filter is **one predicate** (field, operator, value), never a typed expression.
  Every filter is a chip (FR-UI-06).
- **ADR-102 — a grid shows only the filters it applies:** it narrows what it reads (URL, saved
  view) with the kit's `offeredPredicates` — an unoffered field or condition is neither sent nor
  shown; a view so narrowed shows the unsaved-changes dot, no tick
  (`narrowPredicates`); toolbar: no tab (ADR-404). **A field holds one filter**, ranges included (the builder replaces it,
  offers no «duplicate»; a link or view with two keeps the first). A field offers only the
  conditions its endpoint applies exactly: inclusive `…Min`/`…Max` are «mindestens»/«höchstens», a
  select's «ist nicht» is its endpoint's exclusion, the catalogue's coded fields offer «ist» only
  (one value per field, no exclusion; KAN-892); a record without a value is kept. An N-days count is a whole number within `MIN_FILTER_DAYS`…
  `MAX_FILTER_DAYS` (the builder refuses another and holds Save back; a link or view drops it).
  `src/architecture/grid-filters-are-applied.test.ts` checks each grid's mapper against its
  endpoint; a new filterable grid adds its mapper there.
- **A short list read whole filters where it sorts, in the browser** (ADR-338, KAN-1070; T14 «Lieferanten»): its
  fields name their conditions, the kit's `filterRowsInBrowser` applies them (text as the browser sort compares, a row
  without a value kept only by an exclusion, a date only «ab» / «bis» a calendar day — `onOrAfter` / `onOrBefore`,
  inclusive, the grid's `valueOf` handing the day its cell shows in Europe/Zurich, a row without a date failing both
  (ADR-389, KAN-1106) — and any other date condition refused), and its filter function is registered in
  `BROWSER_FILTERS` of `grid-filters-are-applied.test.ts`, which runs every offered field × condition through it.
- **A paged list that sorts in the browser over every page filters there too** (ADR-430; the UI strings, KAN-1207): while
  a filter is set the remaining pages load, as for a sort, and its browser filter narrows the whole result, the authority
  for every field; what the endpoint narrows exactly (the area; «bearbeitet» only without a search, which it asks of the same row) is sent too, so it pages less. Registered as a
  browser filter, as above.
- A number filter's saved text is formatted by its `FilterFieldDef.numberFormat` (`grouped`, `chf`,
  `ungrouped` for a year), never guessed from the label; a `chf` field's value is entered through
  `ChfInput` and stored as a plain number.
- **The catalogue grid is on the layer too** (KAN-461 PR-4d, ADR-391, `vehicle/services/catalogue_grid.py`): its registry is
  over the brand's stored tree (`CatalogueTreeVersion`), served at `/v1/catalogue/variants/grid-schema`; every column
  sorts and filters but the trim and the CO₂, which the tree does not carry (KAN-892, KAN-917). The coded columns are
  bound per request to the Betrieb's code map: a facet value goes out as `field:equals:<canonical code>`, unmapped is
  422, and they sort by the canonical code. The list price sorts and filters by the tree's latest one (the cell shows a
  stored price once the car was opened); «Baujahr bis» and «Laufend»: `vehicle-catalogue-browse.md` (KAN-1257, KAN-1283). Its numbers never offer «grösser/kleiner als»: a view saved with
  «grösser als» keeps meaning «mindestens» (KAN-458); the production year stays `yearMin`/`yearMax`. A stored sort on a
  column that does not sort is narrowed away like an unoffered predicate, never sent.
- **A status-like column sorts by a rank**, never by its stored code: Providers › connections' «Status» (attention
  first) and «Umgebung» (production first) are deferred `grid_*` expressions on `IntegrationConnection`
  (`CONNECTION_STATUS_RANK`, `CONNECTION_ENVIRONMENT_RANK`; ADR-392, KAN-1243), as Valuations', Sales' and Users' status.
- `updatedSince` is declared once, in `app/core/updated_since.py`: RFC 3339 with seconds and an offset (else 422), kept
  where `updated_at` is at or after the instant; a sync resumes from its largest `updatedAt` minus a margin and drops
  duplicates by id (ADR-306 (1), KAN-1054).
