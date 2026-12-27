---
paths:
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/CarPurchaseInPlace*"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/StockDetailContent.tsx"
  - "frontend/apps/dms/src/modules/stock/pages/StockDetailPage.purchaseInPlace*"
  - "frontend/apps/dms/src/modules/stock/pages/StockDetailPage.purchaseDraft*"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/Purchase*"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/usePurchase*"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/purchase*"
  - "frontend/apps/dms/src/i18n/locales/*/stockDetail.purchase.json"
  - "tests/inventory/test_kan1265_take_over.py"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/TakeOverFactRows.tsx"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/DetailsTab.takeOver*"
  - "frontend/apps/dms/src/modules/stock/pages/StockDetailPage.takeOver*"
  - "app/inventory/services/purchase_draft.py"
  - "app/inventory/models/stock_item_purchase_draft.py"
  - "tests/inventory/test_kan1265_purchase_draft.py"
---
<!-- Maintainer note. ADR-429, ADR-432. Split out of inventory-car-page.md (2026-12-25, KAN-1265 PR 12b: that file was
over its budget). The rest of the car page stays there; the booking itself is inventory-purchase.md. -->

# The purchase on the car page (KAN-1265)

- **«Einkauf erfassen» on the page (KAN-1265 PR 10, ADR-429; Anto, 24.12.2026, rulings v, w, x):** no dialog — the
  open point, the row menu (here or from the Stock list) and «Übersicht»'s purchase card open `CarPurchaseInPlace`
  under the hero, in place of the open points, the price card (hidden, its draft kept) and the tabs; only where the menu
  offers «Einkauf erfassen». The board's three parts as the kit's `ProcessParts`: «Konfiguration» (PR 11, below), «Technische
  Angaben» (PR 12b, below), «Einkauf» with today's fields, requests and refusals, its price
  label the board's (`inventory-purchase.md`). The kit's process bar (a process page, `process-pages-use-the-process-bar`):
  «Später weitermachen» and «Abbrechen» side by side (ss; below), the latter asking «Eingaben verwerfen?» once something was typed (ADR-401),
  «Noch offen: VIN, Lieferant, Einkaufspreis.» in the board's words and order (red «Es fehlt noch: …» on an early press,
  focusing the first field; «Alles da. Sie können den Einkauf buchen.»), «Einkauf buchen». A booking closes it; «Konfiguration
  bearbeiten» beside a VIN refusal follows the row menu's rule, and the purchase stays under the configurator; so does a
  header action run on «Übersicht» or «Technik & Ausstattung» (both kept mounted, hidden; the tab left open stays). Its title takes the focus on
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
- **The take-over on the bought car (KAN-1265 PR 12c; Anto, 26.12.2026, rulings ll, mm, nn):** «Übersicht»'s «Einkauf» card
  shows «Anzahl Schlüssel», «Reifen dabei» and «Zustand bei der Übernahme» (`TakeOverFactRows`), each edited in place on its own
  and sent alone to `PATCH …/take-over` (If-Match; one «Verlauf» line); keys outside 0–20 or empty, a condition over 2'000
  characters are said at the field, a blank condition clears it, the tyres change to another of the three (never cleared, as booked);
  read-only without `stock_acquisition`. Under «Kilometerstand»
  the amber «Weniger als zuvor erfasst | als bei der Bewertung (… km).» while the read carries `odometerBelowEarlier` — the
  server's mark, gone once the km is raised to it (mm); no «Stimmt so». Present mode shows none of it (nn).
- **The purchase draft (KAN-1265 PR 13a, ADR-456; Anto, 26.12.2026, rulings oo, pp, qq, rr):** `stock_item_purchase_draft`,
  one row per car, its own `version` (the car's never moves; the handover's pattern, KAN-1375); the car's, not the user's —
  any `stock_acquisition` writer continues it, its prices `STOCK_FIGURE`s (oo). `PUT …/purchase-draft` saves the whole form
  (a field left out empty; If-Match the draft's, 0 while none held; no change, no version), kept as typed — a half-typed VIN,
  a price at zero; the booking judges them — but a supplier only of the group (`supplier_contact.py`, no role), read back as
  Contact names it now; 409 `purchase_draft_purchase_booked`, `purchase_draft_left_stock`. `GET` (404 when none), `DELETE`
  «Entwurf verwerfen» audited `purchase_draft_discarded`, the one Verlauf trace (qq; a save is not). The booking and leaving
  stock remove it in their transaction, a refused booking keeps it (pp). Removed = the form's fields emptied (`removed_at`), never
  deleted: its counter goes on, so a stale If-Match never matches the next draft. Exported; reconciled (a held one on a car
  bought or out of stock, its Betrieb, `started_by`, the supplier, actors). The stock read's `purchaseDraft` (version, who
  began it and when, the name as it stood: rr), not the group read.
- **The draft on screen (KAN-1265 PR 13b; Anto, 26.12.2026, rulings ss, tt, uu):** «Später weitermachen» (left of «Abbrechen»,
  subtle as the offer's) saves the form, not «Konfiguration stimmt» (aa) — only on that press, never automatically (uu) — and closes;
  unchanged since it opened, it closes unsaved; a refused date is focused first.
  A typed Typenschein-Nr. is saved to the configuration first, as at booking. A car whose read names `purchaseDraft` opens the
  purchase on it, read afresh each opening and latched (a later read never unmounts it: `StockDetailContent`'s `openedOn`), the form starting from its fields (its VIN kept over the
  known one) and its header saying «Einkauf begonnen von {Name}, {Datum}.» with «Entwurf verwerfen»; leaving it unchanged asks
  nothing. The save and that discard send the version the opening started on: a colleague's save meanwhile is said, and the next press replaces theirs (Anto, 26.12.2026, vv). The open point says
  the same line above «Einkauf weiter erfassen», with «Entwurf verwerfen» for a role that may book (tt); both ask «Einkaufsentwurf
  verwerfen?» first (the kit's `DiscardQuestion`). The row menu keeps «Einkauf erfassen».
