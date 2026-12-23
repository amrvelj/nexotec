---
paths:
  - "frontend/apps/dms/src/modules/stock/**"
  - "frontend/apps/dms/src/architecture/stock-intake*"
  - "frontend/packages/ui-kit/src/components/Stock*"
  - "app/inventory/services/stock_item_condition.py"
  - "tests/inventory/test_kan926_condition_change.py"
  - "app/inventory/services/stock_grid.py"
  - "tests/inventory/test_kan1129_*.py"
  - "app/inventory/services/not_for_listing.py"
  - "app/inventory/services/stock_history.py"
  - "tests/inventory/test_kan1265_*.py"
---
<!-- Maintainer note. PRD-Stock FR-I-07; ADR-055, ADR-061. Moved out of inventory.md by KAN-615
(2026-11-13); its screens in src/modules/stock/ since KAN-636 step 3. Last verified against main@e3ef324 (2026-12-21). The backend rules are inventory.md. -->

# Stock screens

- **One stock row menu** (ADR-061): `modules/stock/components/stockRowMenu.tsx::buildStockRowMenu` is the one
  definition the Stock list's ⋯ menu and the stock detail's header (primary «Vertrag erstellen»,
  alternative «Offerte erstellen», overflow) render from. Both purchase actions («Einkauf
  erfassen», «Einkauf stornieren») are always listed, the one that does not apply disabled with its
  reason (Anto); a role's unusable action is hidden; a car that left stock, or a configuration a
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
- **The VIN at purchase:** `RecordPurchaseDialog` prefills the configuration's VIN; on a car no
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
- **The car page's top (KAN-1265, ADR-380 (8)):** badges, the hero (photo, six facts, the sale price) and
  the open points under it, the kit's `OpenPointsBox` (ADR-400): «Nicht eingekauft», «Kein Verkaufspreis»,
  «Keine Fotos», «Nicht publiziert» (the listing's checks as chips in the board's words, ✓ met green, ✗ missing red, in the board's order (price, photos, colour, body, km, first registration; any other after, in the server's): the reads' `listingChecks`, whose unmet ones are exactly `blockingConditions` — `listing_conditions.listing_checks`, `marketplace_listing_checks`, the website's `listing_checks`; PR 5; on a car not
  bought it says «Inserieren geht auch vor dem Einkauf …»: KAN-1264, ADR-380 (6), no lifecycle condition) or
  «Publikation fehlgeschlagen», each with its step, never disabled; open by default, the fold kept per user
  (`detail:stock.openPoints`); none open: «Keine offenen Punkte» with «Offerte erstellen». Nothing is claimed
  before the photo and listing reads answer; a car that left stock and the present overlay show neither.
  The sale price is set in place (`CarPriceInPlace`, PR 3): «Preis ändern» and «Verkaufspreis setzen» open a card
  between the hero and the open points (`stock_items` only, never in present mode) that sends the Details tab's
  `effectivePrice` PATCH (If-Match); an odd price (`pricePlausibility.ts`: the cost basis, the list price, the purchase
  price — for a reader shown it but not the cost basis — then the valuation reference) or a reserved car asks a tick, an
  amount at or below zero or the price as it stands is said and nothing is sent. While it is open its save is the page
  body's one filled button: the box's steps go outline (the kit's `noFilledStep`, as the board draws it).
- **Cost basis and margin on the car page (KAN-1265 PR 4; ADR-254, ADR-291; Anto, 22.12.2026: without VAT, as the
  board):** the server's, never the screen's — the stock read's `costBasis`, `margin`, `marginPercent`
  (`services/margin.py`, `MARGIN_FIGURE`) and, for a typed price, `GET /v1/inventory/stock-items/{id}/margin?price=`
  (`StockItemMarginRead`; 422 for a price not above zero). The hero's price box shows «Kostenbasis» and «Marge»
  (the amount alone, «CHF 4'625.34», red below zero; the percent is the price card's), «offen» while one is not known, and «intern, nie auf einem Kundendokument»; the price card
  of a bought car the margin at the typed price (debounced 300 ms; «Kostenbasis CHF …, die Marge wird gleich gerechnet»
  while it is asked) and, below the cost basis, the amber «Unter der Kostenbasis: …» — no tick, saving goes. The rows,
  the footnote and those lines (and a car not bought's «Die Marge zeigt sich …») are drawn only for a session reading
  Bestand and Verkauf «mit Preisen» (`readableModules`, `auth/useReadsWithPrices.ts`; `MARGIN_FIGURE`'s rule; the
  manager and staff read every module with prices), and not for a bought car whose cost basis arrives withheld — never
  «offen» for a figure that exists (`carMargin.ts::useMarginFiguresShown`); the server's withholding stays the authority.
  Present mode shows none of it.
- **«Nicht inserieren» (KAN-1265 PR 6; Anto, 22.12.2026: one choice per car covering every listing, AutoScout24 and
  the website; publishing on either clears it, audited):** Stock's fact `stock_item.not_for_listing_at`/`_by`/`_by_label`
  (the name as it stood, never refreshed — ADR-386's pattern; `_by` reconciled; not on the group read, not a grid column).
  `POST /v1/inventory/stock-items/{id}/not-for-listing` marks, `DELETE` undoes (`marketplace_publishing`, If-Match on the
  stock item, answer the stock read); marking a marked car or undoing an unmarked one is a no-op (no version, no audit);
  `services/not_for_listing.py` audits `not_for_listing_marked`/`_undone`; no event (no other context reads it). What
  refuses it and what clears it: `inventory-publishing.md`. On the car page (`CarOpenPoints`, `useNotForListing`): the
  link under «Nicht publiziert»'s chips (writers only; a refusal says why); chosen, the point is gone (the board's
  `wPub`), the kit's `OpenPointsNote` «Wird nicht inseriert (name, heute|date).» with «Rückgängig» follows the box,
  before the green line when nothing else is open, and `CarBadges` shows the grey «Wird nicht inseriert». The present
  overlay shows none of it.
- **«Verlauf» (KAN-1265 PR 7; Anto, 23.12.2026: every entry, oldest first, no backfill):** `GET …/stock-items/{id}/history`
  (`services/stock_history.py`, `StockItemHistoryRead`) reads only Stock's own records — the intake from the car's creation
  stamp, then its audit rows of the kinds `SHOWN` names (purchase booked and stornoed, condition, «Nicht inserieren»
  marked/undone/cleared); other actions wait for PR 8. Kinds and facts, never sentences, never the raw before/after;
  names resolved on read (`get_group_display_labels`; a null actor reads «(System)», an unnamed one «Unbekannter Benutzer»
  — except an intake without a user, which names nobody: «Als Eintausch aufgenommen» and «Für einen Vertrag aufgenommen»
  for the cars a contract's confirmation made (`intakeKind` `trade_in`, `contract`), else «Aufgenommen» — `manual`, one
  taken in at the Stock list, as the row cannot tell the configurator from older intakes); every booking, a stornoed one too, names its supplier
  contact as Contact names it now (`contact.public.get_contact_sales_labels`; a merged one by the end of its merge chain,
  `resolve_live_contact_id`, as the purchase card; an erasure there removes it) and its cost
  basis as booked (`MARGIN_FIGURE`, the price never sent). The
  Details tab's last block (`CarHistory`, the kit's `HistoryList`/`HistoryRow`), also for a car that left stock, never
  in present mode; re-read after every stock write (`stockItemWritten`), «Nicht inserieren» and a publish.
- **Ruled, not built (ADR-380 (6), (8), (12)):** the rest of the one car page for every car (regrouped tabs,
  the price asked against a market value, which the stock read does not carry; KAN-1265's later PRs).
- **The Stock list on the new grid (KAN-1205, UIR-02; Anto, 22.12.2026):** columns in his order (car, availability,
  money; Lagernr. and Fahrzeug frozen), the automatic ones Karosserie, Listenpreis, Einkaufsdatum, Einkaufspreis,
  Kontrollschild; tabs Alle, Einkauf offen, Ohne Preis, Lange an Lager (from day 121; `stockViews.ts`) with counts; the key
  figures and totals from `GET …/stock-items/figures` (the list's search and filters; «Lagerwert» a `STOCK_FIGURE`),
  folded from «Ansicht» per user (`list:stock.keyFigures`). «Kundenansicht» (header button, session only, not in
  Gruppenbestand): a fixed customer set, cars not in the pipeline, `searchIn=vehicle`, no figures, filters, row menu or link.
  Group stock is on the same toolbar line (its Betrieb filter, its own views; ADR-404).
