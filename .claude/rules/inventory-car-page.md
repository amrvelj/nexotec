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
  between the hero and the open points (`stock_items` only, never in present mode) that sends «Übersicht»'s
  `effectivePrice` PATCH (If-Match); an odd price (`pricePlausibility.ts`: the cost basis, the list price, the purchase
  price — a fallback: under the looser setting a reader shown it is shown the cost basis too — then the valuation reference) or a reserved car asks a tick, an
  amount at or below zero or the price as it stands is said and nothing is sent. «Verkaufspreis entfernen» there asks once, then sends it null (ruling ccc). While it is open its save is the page
  body's one filled button: the box's steps go outline (the kit's `noFilledStep`, as the board draws it).
- **Cost basis and margin on the car page (KAN-1265 PR 4; both incl. VAT, KAN-1327; Anto, 24.12.2026):** the server's, never the screen's — the stock read's `costBasis`, `margin`, `marginPercent`
  (`services/margin.py`, `MARGIN_FIGURE`) and, for a typed price, `GET /v1/inventory/stock-items/{id}/margin?price=`
  (`StockItemMarginRead`; 422 for a price not above zero). «Nebenkosten» are the read's `landedCostTotal` (PR 14b-1): the car's `landed_cost` lines as the cost basis adds them, from its query, a `STOCK_FIGURE`, null for a car not bought. The hero's price box shows «Kostenbasis» and «Marge»
  (the amount alone, «CHF 4'625.34», red below zero; the percent is the price card's), «offen» while one is not known, and «intern, nie auf einem Kundendokument»; the price card
  of a bought car the margin at the typed price (debounced 300 ms; «Kostenbasis CHF …, die Marge wird gleich gerechnet»
  while it is asked) and, below the cost basis, the amber «Unter der Kostenbasis: …» — no tick, saving goes. The rows,
  the footnote and those lines (and a car not bought's «Die Marge zeigt sich …») are drawn only for a session reading
  Bestand or Verkauf «mit Preisen» (`readableModules`, `auth/useReadsWithPrices.ts`; `MARGIN_FIGURE`'s rule, the looser setting deciding; the
  manager and staff read every module with prices), and not for a bought car whose cost basis arrives withheld — never
  «offen» for a figure that exists (it is truly unknown only for a VAT-charging supplier's car with no VAT rate set) (`carMargin.ts::useMarginFiguresShown`); the server's withholding stays the authority.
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
  is under «Übersicht»'s purchase card, never for the customer (ruling bbb); re-read on every stock write (`stockItemHistoryChanged`).
- **The order of a car not yet bought (KAN-1265 PR 9a-2; Anto, 24.12.2026):** in «Übersicht»'s «Einkauf · noch
  offen» on every car not yet bought — never a trade-in's (its seller is the contract's). Rows «Bestellt bei» (linking to the contact), «Bestellt am»,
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
  «Bestellte Konfiguration» (on «Übersicht» since PR 14a; the «Konfiguration» card on «Technik & Ausstattung»): the vehicle module's `ConfigurationPaidExtras`
  draws the read's `priceLines` — the lines an offer itemises (`configuration_host.price_lines`) — the colours and the
  rims first, then the options, a credit «− CHF …», then «Listenpreis CHF … inkl. MWST»; a list in a card of the host's,
  not a second configuration card (`configurationHosts.test.ts`).
- **The purchase on the page** (PR 10–12c): `inventory-car-purchase.md`.
- **The six tabs below the top (KAN-1265 PR 14a; Anto, 21.12.2026):** «Übersicht» (the default, id `details`), «Fotos & Inserat» (`publishing`: the listings, texts with «Text vorschlagen»,
  photos), «Technik & Ausstattung» (`technical`: the configuration with its technical data and the configurator's way in, then
  the equipment summary, `CarEquipmentCard`), «Wagenbuch», «Bewertungen» (`evaluation`), «Offerten & Verträge» — in that order,
  `DetailsTab`'s `part` drawing the first and third; the ids are the old ones, so links keep working. A count follows a tab only
  where it has entries (photos, bookings, valuations, deals). «Wagenbuch» and «Bewertungen» only for a session reading Bestand or
  Verkauf «mit Preisen» (`useReadsWithPrices(...MARGIN_FIGURE_MODULES)`; «Bewertungen» also needs Bewertungen read): else no tab,
  no ledger or valuations read, and a link to one opens «Übersicht»; the purchase card's figures follow the server's withholding
  (KAN-872). A header action opens the tab its work is on (`DETAILS_ACTION_PART`: «Einkauf stornieren» «Übersicht», the
  configuration's «Technik & Ausstattung»); the open points' steps open «Fotos & Inserat» («Inserat öffnen») or the purchase or price in place.
- **«Übersicht» as drawn (KAN-1265 PR 14b; Anto, 27.12.2026, rulings ww, xx, yy):** two columns. Left «Fahrzeugdaten»
  (`CarVehicleDataCard`; the board's rows — VIN, Kontrollschild, Erstinverkehrsetzung, km, Aussenfarbe, Karosserie, Motor,
  Getriebe / Antrieb (`carSpecFacts.ts`), Letzte MFK, Standort — then Listenpreis, Bezeichnung, Fahrzeugnummer, Lagernummer,
  Standtage, Vorbesitzer, Serviceheft; the three used-car facts an Occasion's alone, KAN-1263), «Bestellte Konfiguration», «Fotos» (`CarPhotoThumbs`:
  four, the count, «Alle Fotos»; none: «Fotos hinzufügen» for publishers). The Effektivpreis is the hero's alone. Right one card
  (`CarPurchaseCard`), every role: «Einkauf · intern» (Eingekauft am, seller «(MWST-pflichtig)», price, Nebenkosten, then where
  `useMarginFiguresShown` Kostenbasis «inkl. MWST auf den Einkaufspreis» and Marge; then Vorsteuerabzug, Verrechenbar, the take-over
  facts, «Einkauf stornieren») or «Einkauf · noch offen» (a trade-in's value, the order, «Einkauf erfassen»); then «Verlauf».
- **The customer's car (PR 14b, ADR-492; rulings zz, aaa, bbb):** `CarCustomerView`, one for both: «Kundenansicht» (the list's
  session switch, a button in the page, not in an overlay) and present mode. Under the kit's `PresentationBoundary`: the customer's
  hero (colour, condition; the price struck through), three tabs (`customerTabs.ts`; any other opens «Übersicht»), «Fahrzeugdaten»
  the car's facts and «Verkaufspreis» only; the breadcrumb names the car; no header action, open point, cost, «Verlauf». A list row opens the car in it.
- **Ruled, not built (ADR-380 (12)):** the price asked against a market value, which the stock read does not carry.
