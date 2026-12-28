---
paths:
  - "frontend/apps/dms/src/modules/stock/**"
  - "frontend/apps/dms/src/architecture/stock-intake*"
  - "frontend/packages/ui-kit/src/components/Stock*"
  - "app/inventory/services/stock_item_condition.py"
  - "tests/inventory/test_kan926_condition_change.py"
  - "app/inventory/services/stock_grid.py"
  - "tests/inventory/test_kan1129_*.py"
---
<!-- Maintainer note. PRD-Stock FR-I-07; ADR-055, ADR-061. Moved out of inventory.md by KAN-615
(2026-11-13); its screens in src/modules/stock/ since KAN-636 step 3. Last verified against main@e3ef324 (2026-12-21). The backend rules are inventory.md; the car page is inventory-car-page.md (split out 2026-12-24). -->

# Stock screens

- **One stock row menu** (ADR-061): `modules/stock/components/stockRowMenu.tsx::buildStockRowMenu` is the one
  definition the Stock list's ⋯ menu and the stock detail's header (primary «Vertrag erstellen»,
  alternative «Offerte erstellen», overflow) render from. Both purchase actions («Einkauf
  erfassen», «Einkauf stornieren») are always listed, the one that does not apply disabled with its
  reason (Anto); «Löschen» is last (`inventory-deletion.md`); a role's unusable action is hidden; a car that left stock, or a configuration a
  contract's reservation freezes, is disabled with its reason. The list opens the car with the
  action in the router state; the detail runs it once and drops it.
  `StockRowMenu.render.test.tsx` compares the two menus item by item.
- **One «Fahrzeug aufnehmen»** (header and empty state, `modules/stock/components/AddToPipelineButton.tsx`), no
  hand-typed form. KAN-1263 (ADR-380 (5); Anto, 22./23.12.2026): a search first (`intake/StockIntakeFindPhase`, the
  configurator's first step drawn by the host: pills «Neuwagen» / «Occasion» for `build` / `record`), then today's
  configurator, whose save reads «Weiter», then «Angaben fürs Lager» (`intake/StockIntakeFactsStep`), whose
  «Ins Lager aufnehmen» creates the car and lands on its page. Occasion: while typing, our own data only (stock
  list, vehicle register, `…/stock-items/held`), never auto-i-dat; a whole VIN or 9-digit Stammnummer is identified
  by itself, a Kontrollschild only on Enter or «Identifizieren» — each only once our own data answered «not held»
  for that text (`IdentificationPanel`'s `gate`; a failed read looks up). A car the Betrieb holds is never picked: named by its whole
  VIN, Stammnummer or Kontrollschild it is the amber card «Schon im Lager als …» with «Im Lager zeigen», not looked up, with no
  identification to start from and neither «Manuell konfigurieren» nor the catalogue under it — they would carry its VIN; a whole VIN
  waits for our answer the same way (the create's 409 `vin_already_in_stock` reads the same); found by name or part it is a plain
  line «Im Lager: S-…» with the link (Anto, 23.12.2026). No hit: «Bei uns nichts gefunden. Mit der ganzen VIN … fragen wir auto-i-dat.», plain muted text, never amber. Once «Weiter» saved, every way out asks first (ADR-401), in both
  steps (`unsavedAtHost`, `hostStep`: the configurator stays the layer's one close guard). Neuwagen: brand, then the
  catalogue's search, as before. Facts: «Letzte MFK», «Vorbesitzer», «Serviceheft lückenlos» (ticked `true`, else `null`, never `false`) for `used` only;
  «Standort» (optional, preselected with exactly one) and the remark for every car. No step offers the purchase
  or publishing; never a tab strip, never «Weiter zum Einkauf».
- **Group stock is a scope switch** (`ScopeSwitchMenu`, ADR-055); the dealership is a column, not
  sortable (it lives on platform's table). `GroupStockGrid` offers «Betrieb ist / ist nicht» in «Filter»
  on the toolbar line (its own views, saved under `inventory.stock.group`, as tabs; KAN-1205), the predicate in the URL
  beside `?scope=group`; a scope switch drops the filters either way (the grids filter on different
  fields).
- **The VIN at purchase:** the car page's purchase (`CarPurchaseInPlace`) prefills the configuration's VIN; on a car no
  contract reserves, the `configuration_vin_differs` refusal offers «Konfiguration bearbeiten» (every
  stock car, pipeline or in stock, trade-ins included); `vin_names_merged_vehicle` there ends with
  the way out — «Konfiguration bearbeiten» with the same button, «Konfiguration zuordnen» without one (KAN-736). A reserved car — a signed manual
  configuration's pipeline item — gets «Vertrag bearbeiten» on its configuration card instead,
  disabled with the reason: its contract is signed and frozen, so a wrong VIN there is corrected only
  after that contract is cancelled.
- A configured car's name shows read-only with a hint. The purchase card and the row menu carry
  «Einkauf stornieren» (`PurchaseStornoDialog`), which asks about the return only on a trade-in's
  car. «Zustand ändern» is `ChangeConditionDialog` (`stock_condition`, If-Match): only along PRD-Stock K-11's path (new → demo, new → tagesz, demo ↔ tagesz; the read's `conditionChangeTargets`, defined once as `CONDITION_CHANGES`), with a required reason, audited `condition_changed` (KAN-926, `services/stock_item_condition.py`); else 422 `condition_change_not_allowed` / `condition_unchanged`. The stock PATCH never changes a condition (422 `condition_change_needs_reason`).
- **«Kontrollschild»** (KAN-1129 PR-4b, ADR-384): on the Stock grid by itself as the width allows (KAN-1205), Vehicle's current plate in the
  caller's group, never stored — each read asks `vehicle.public.current_plates`; a sort or filter by it binds the
  registry per request to the Betrieb's plates (`stock_grid.read_stock_plates`, `stock_item_columns`). The group
  stock row shows it, unsorted like the Betrieb; the stock detail header shows it as a badge (KAN-1129 PR-4c).
- **The Stock list on the new grid (KAN-1205, UIR-02; Anto, 22.12.2026):** columns in his order (car, availability,
  money; Lagernr. and Fahrzeug frozen), the automatic ones Marge (KAN-1322), Karosserie, Listenpreis, Einkaufsdatum,
  Einkaufspreis, Kontrollschild; «Treibstoff», «Getriebe», «PS» after «Kilometerstand» in the default set (KAN-1321: Vehicle's
  facts, never stored — each fact the configuration's, else the record's catalogue variant's; «PS» the system power, else the engine's,
  Anto 24.12.2026; each read asks `vehicle.public.stock_list_facts`, a sort or filter binds them per request,
  `services/stock_car_facts.py`; the two codes filter by ticking the reference list's values); tabs Alle, Einkauf offen, Ohne Preis, Lange an Lager (from day 121; `stockViews.ts`) with counts; the key
  figures and totals from `GET …/stock-items/figures` (the list's search and filters; «Lagerwert» a `STOCK_FIGURE`, «Marge»
  with its percent a `MARGIN_FIGURE`; withheld, each goes with its column, KAN-872),
  folded from «Ansicht» per user (`list:stock.keyFigures`). «Kundenansicht» (header button, session only, not in
  Gruppenbestand): a fixed customer set, every car with a sale price, in stock or ordered (`effectivePrice:greaterThan:0`;
  KAN-1363, Anto, 24.12.2026, option C), `searchIn=vehicle`, no figures, filters or row menu; a row opens the car in
  «Kundenansicht» (KAN-1265 PR 14b).
  Group stock is on the same toolbar line (its Betrieb filter, its own views; ADR-404). «Liefertermin» shows
  the week (`ui-formats.md`), sorted and filtered by the day underneath (field `expectedDelivery`; Anto, 24.12.2026).
