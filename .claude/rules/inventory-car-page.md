---
paths:
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/**"
  - "frontend/apps/dms/src/modules/stock/pages/StockDetailPage*"
  - "frontend/apps/dms/src/modules/stock/pricePlausibility*"
  - "app/inventory/services/not_for_listing.py"
  - "app/inventory/services/stock_history.py"
  - "tests/inventory/test_kan1265_*.py"
---
<!-- Maintainer note. PRD-Stock FR-I-07; ADR-380, ADR-400, ADR-411. Split out of inventory-screens.md (2026-12-24,
KAN-1265 PR 9a-2b: that file was at its budget). Last verified against main@e3ef324 (2026-12-21); the order's bullet
against d19b6a8 + PR 9a-2. The Stock list and the row menu stay in inventory-screens.md. -->

# The car page (KAN-1265)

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
  price — a fallback: under the looser setting a reader shown it is shown the cost basis too — then the valuation reference) or a reserved car asks a tick, an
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
  Bestand or Verkauf «mit Preisen» (`readableModules`, `auth/useReadsWithPrices.ts`; `MARGIN_FIGURE`'s rule, the looser setting deciding; the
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
- **«Verlauf» (KAN-1265 PR 7–8, ADR-411; Anto, 23.12.2026: every entry, oldest first, no backfill):** `GET …/stock-items/{id}/history`
  (`services/stock_history.py`) reads Stock's records: the intake, then the audit kinds `SHOWN` names, any other
  `EXCLUDED` with why; all written by `services/stock_item_audit.py` (its enum; `test_stock_history_shows_every_audited_action.py`);
  kinds and facts, never sentences. A day's photo rows of one kind and user fold
  server-side. Names resolved on read, a booking's supplier as Contact names it now, its cost basis `MARGIN_FIGURE`. `CarHistory`
  ends the Details tab, never in present mode; re-read on every stock write (`stockItemHistoryChanged`).
- **The order of a car not yet bought (KAN-1265 PR 9a-2; Anto, 24.12.2026):** the Details tab's «Einkauf · noch
  offen», outside the «Einkauf» fold, on every car not yet bought — never a trade-in's (its seller is the contract's);
  a bought car's purchase card is as before. Rows «Bestellt bei» (linking to the contact), «Bestellt am»,
  «Liefertermin» (the Stock list's column name in every language; its week: `ui-formats.md`), «—» while empty; for
  `stock_acquisition` writers «Bestellung erfassen» while all three are empty, else «Bestellung ändern», opening
  `OrderDialog` (the purchase's picker and inline create, a business preset «Lieferant»; only what changed, an
  emptied field as null, `PATCH …/order` with If-Match; no date checks). «Kostenbasis und Marge gibt es, sobald …»
  only where `useMarginFiguresShown`. «Nicht eingekauft» then says the known order facts, leaving out the unknown, and
  «Wenn der Wagen kommt: …»; a car with no order keeps its line. «Einkauf erfassen» preselects the supplier
  (`inventory-purchase.md`).
- **Catalogue pictures and «Bestellte Konfiguration» (KAN-1265 PR 9b, ADR-417; Anto, 24.12.2026, rulings r, s, t, u):**
  a car that is not used (new, demo, tagesz) with no photo of its own shows the catalogue's pictures in the hero, «n
  Katalogbilder», bought or not, until its first own photo (`useCatalogueCarPhotos`, the present mode's read; nothing
  claimed before the configuration and the catalogue answered); «Keine Fotos» stays open and no listing carries them.
  An ordered new car (not bought, not a trade-in) whose configuration costs anything on top of its variant shows
  «Bestellte Konfiguration» above the unchanged «Konfiguration» card: the vehicle module's `ConfigurationPaidExtras`
  draws the read's `priceLines` — the lines an offer itemises (`configuration_host.price_lines`) — the colours and the
  rims first, then the options, a credit «− CHF …», then «Listenpreis CHF … inkl. MWST»; a list in a card of the host's,
  not a second configuration card (`configurationHosts.test.ts`).
- **«Einkauf erfassen» on the page (KAN-1265 PR 10, ADR-429; Anto, 24.12.2026, rulings v, w, x):** no dialog — the
  open point, the row menu (here or from the Stock list) and the Details tab's purchase card open `CarPurchaseInPlace`
  under the hero, in place of the open points, the price card (hidden, its draft kept) and the tabs; only where the menu
  offers «Einkauf erfassen». The board's three parts as the kit's `ProcessParts`: «Konfiguration» (PR 11, below), «Technische
  Angaben» (PR 12b, below), «Einkauf» with today's fields, requests and refusals, its price
  label the board's (`inventory-purchase.md`). The kit's process bar (a process page, `process-pages-use-the-process-bar`):
  «Abbrechen» (asks «Eingaben verwerfen?» once something was typed, ADR-401; «Später weitermachen» with the draft, PR 13),
  «Noch offen: VIN, Lieferant, Einkaufspreis.» in the board's words and order (red «Es fehlt noch: …» on an early press,
  focusing the first field; «Alles da. Sie können den Einkauf buchen.»), «Einkauf buchen». A booking closes it; «Konfiguration
  bearbeiten» beside a VIN refusal follows the row menu's rule, and the purchase stays under the configurator; so does a
  header action run on the Details tab (kept mounted, hidden; the tab left open stays). Its title takes the focus on
  opening; closing gives it back to the opener if still there, else «Preis ändern» or the selected tab. Hidden, not unmounted, under the present overlay; inside an
  overlay layer its ✕ and Escape ask first too. Not yet: «INS WAGENBUCH», the done line, the odd price inline.
- **«Konfiguration prüfen» (KAN-1265 PR 11; Anto, 25.12.2026, rulings y, z, aa):** the purchase's first part
  (`PurchaseConfigurationPart`), on every car with a configuration: an intro by origin (ordered, naming «Bestellt bei»;
  trade-in; used), the configuration read-only — «Aussenfarbe» (unless a price line carries it), the vehicle module's
  `ConfigurationPaidExtras`, the stock list price (not on a used car, a used trade-in included; it does not follow a
  configuration change) — and
  «Konfiguration ändern», today's configurator over the page (the row menu's rule: disabled with its reason on a car a
  contract reserves, hidden for a role that may not), never inline pills or checkboxes (y). The VIN is typed here. Under it,
  what changed since the purchase opened (`purchaseConfigurationChanges.ts`: the colour, options added or dropped, the
  configuration's VIN saved anew — a VIN only typed differently is no change but refused at booking),
  «Geändert gegenüber der Bestellung|der Bewertung|der Aufnahme: …»; no stored as-ordered snapshot (z). «Konfiguration
  stimmt» is needed to book («Konfiguration bestätigen» in «Noch offen», after the VIN); it holds for the configuration's
  version and the VIN it was pressed on, so any save or another VIN takes it back (aa). It is a draft, never sent: the
  booking is audited, each configuration save by Vehicle. A car without a configuration says so, offers «Konfiguration
  zuordnen» where the row menu does, and books without it.
- **«Technische Angaben» (KAN-1265 PR 12b, ADR-432; Anto, 25.12.2026, rulings bb, cc, ee, ii, jj):** the purchase's second
  part (`PurchaseTechnicalPart`, state in `usePurchaseTechnical`), the board's fields: the km (the shared `MileageField`
  with its confirmation off — a lower km is never asked, cc; «Kilometerstand heute» on a used car not traded in, else «bei
  der Übernahme», as the board), starting empty with «Zuletzt erfasst: … km» under it (ii) and, typed lower, the amber «Weniger
  als zuvor erfasst | als bei der Bewertung (… km). Wird so gebucht und markiert.» (jj) — both from `…/earlier-odometer`, the
  booking's own comparison; the Typenschein-Nr. on a car with a configuration, prefilled from it, read-only where «Konfiguration
  ändern» is not offered or disabled; «Anzahl Schlüssel» (2), «Reifen dabei» («Sommerreifen montiert»), «Zustand bei der
  Übernahme (freiwillig)». «Noch offen» names «Kilometerstand» and «Anzahl Schlüssel» after the configuration's words; the
  tile says the km or «Kilometer, Schlüssel». A changed Typenschein-Nr. is PATCHed first, keeping «Konfiguration stimmt».
  Not yet (PR 12c): the purchase card's rows and later edit, the amber note at the car's km.
- **Ruled, not built (ADR-380 (6), (8), (12)):** the rest of the one car page for every car (regrouped tabs,
  the price asked against a market value, which the stock read does not carry; KAN-1265's later PRs).
