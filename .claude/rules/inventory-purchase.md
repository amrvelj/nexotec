---
paths:
  - "app/inventory/services/purchase.py"
  - "app/inventory/services/ledger.py"
  - "app/inventory/api/stock_items.py"
  - "app/inventory/api/ledger.py"
  - "app/inventory/schemas/purchase.py"
  - "app/inventory/schemas/ledger.py"
  - "app/inventory/models/stock_item_ledger.py"
  - "tests/inventory/test_inventory_purchase*.py"
  - "tests/inventory/test_inventory_ledger.py"
  - "tests/inventory/test_kan535_chassis_number_purchase.py"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/PurchaseStorno*"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/CarPurchaseInPlace*"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/RecordCostDialog*"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/WagenbuchTab.tsx"
  - "app/inventory/services/supplier_*.py"
  - "tests/inventory/test_kan465_*.py"
  - "tests/inventory/test_kan920_purchase_price_and_landed_cost.py"
  - "app/inventory/services/pricing.py"
  - "frontend/apps/dms/src/modules/stock/components/stock-detail/DetailsTab.tsx"
  - "tests/cross_context/test_kan1261_purchase_price_basis.py"
---
<!-- Maintainer note. PRD-Stock FR-I-05; ADR-052, ADR-103; Anto's rulings on KAN-146 and KAN-572.
Moved out of inventory.md by KAN-615 (2026-11-13). Last verified against main@e3ef324 (2026-12-21). -->

# The purchase booking and «Einkauf stornieren»

- **No purchase without the Betrieb's VAT rate** (KAN-1693; Anto, 11.12.2026, KAN-929 Q3 option A): while
  `dealership.vat_rate` is empty every booking is 409 `purchase_requires_vat_rate` (`stockItemId`), whoever the
  supplier is, a stornoed car's second booking included; checked right after the Betrieb is read, before the
  supplier lock, so nothing is written. A rate of 0 is a rate. Bookings from before keep their empty amount
  (the admin's audited override fills it); the purchase draft saves without a rate.
- **A purchase is booked once** (409 `purchase_already_booked` for a second). The booking posts the
  purchase price to the Wagenbuch as an automatic `einstandspreis` (`ledger.py::post_purchase_entries`,
  key `purchase:<uuid7>`, dated the purchase date's start in Switzerland) and audits it.
  `einstandspreis` is automatic-only — no hand booking — and a hand booking may not use a
  `purchase:`/`storno:` key (422 `source_ref_reserved`).
- **The supplier is a contact** (KAN-465; Anto, 2026-11-21, A): `supplierContactId` (required; a contact of the
  group — else 422 `supplier_contact_unknown` / `_merged`; a business must hold the supplier role, else
  `supplier_role_missing`, while a private seller stays a plain contact with any role or none, KAN-1262, ADR-380 (4):
  the purchase gives the role to a business only, presets the inline create by type and names a private person «(privat)»),
  stored with `supplier_label` (three-column pattern; nightly `inventory.supplier_labels`, merge consumer
  `inventory.contact_merged`; both take Stock's advisory lock on the contact first, `supplier_lock.py`); a booking from before keeps its typed label, no contact. A booking against the
  contact's VAT prefill (`contact.public.supplier_contact`) audits `supplier_vat_status_overridden`.
  On a trade-in's car the purchase preselects the trade-in's contact (`tradeInContactId`; KAN-820, Anto
  2026-12-11 option B — an exception to «nothing preselected»), changeable; a private one gets no supplier role (KAN-1262).
  On an ordered car it preselects the order's «Bestellt bei» (`orderedFromContactId`; KAN-1265 PR 9a-2), with no
  one-click «übernehmen»; the trade-in's contact wins (prop `preselectedSupplierId`).
  The order's «Bestellt bei» (KAN-1265 PR 9a: `ordered_from_*`, `services/stock_order.py`, no role needed) is kept apart
  (a storno leaves it) and gets the same upkeep: the same lock, nightly job and merge move; one left on a merged contact is
  reported by reconciliation, never moved by the job.
- **The price is stored as typed** (ADR-380 (3), KAN-1261): from a supplier who charges VAT it is typed without VAT
  (the field says so while «Lieferant ist MWST-pflichtig» is ticked; one stored `purchasePrice`); the margin's cost basis adds it
  (KAN-1327, `services/margin.py`); Stock stores no VAT. A dealer under margin taxation is VAT-registered and prefills the tick (ADR-380 (7);
  `tests/cross_context/test_kan1261_purchase_price_basis.py`). Its label is the board's (KAN-1265 PR 10, ruling v;
  `purchasePriceLabel.ts`, also the bought car's purchase card): «Einkaufspreis» while no seller is picked, «Einkaufspreis
  exkl. MWST» from a VAT seller («Einkaufspreis laut Rechnung, ohne MWST» on a used car), «Einkaufspreis (Verkäufer ohne
  MWST)» otherwise; a trade-in's «Eintauschpreis» / «Eintauschpreis exkl. MWST».
- **«Technische Angaben» (KAN-1265 PR 12a, ADR-432; Anto, 25.12.2026, rulings bb–ee, gg, hh):** the booking takes
  `odometerKm` (0–9'999'999, the SPA's one mileage bound), `keyCount` (0–20), `tyres` (`TakeOverTyres`: the board's three) and `takeOverCondition` (free text,
  blank is none); the km and the keys are required (bb; since PR 12b, every test and `scripts/seed_test_betrieb_samples.py` send them). The
  km becomes the car's, set before promotion so `vin_assigned` hands it to Vehicle (a stornoed car booked again:
  `purchased`, `promoted: false`; KAN-1643), and a changed km is
  `commercial_changed` and restates the website listing. Below the km known before (`services/odometer_mark.py`) —
  the trade-in's valuation's (`valuation.public.valuation_mileage`), else the one recorded of the car (its km, else its
  configuration's), on every car (hh) — it is booked and marked, never refused (cc): `odometer_earlier_*` on the item
  (source `valuation` | `recorded`), audited `odometer_below_at_purchase`, «weniger als bei der Bewertung | als zuvor
  erfasst» (gg), the read's `odometerBelowEarlier` while the km stays below. Keys, tyres and the condition change later on a bought car only (`PATCH …/take-over`, If-Match,
  `stock_acquisition`; 409 `take_over_needs_purchase`), one audit row per changed field (dd; `services/take_over.py`);
  internal: no event, not on the group read or the Stock list. The storno clears them and the mark; the km stays. The
  Typenschein-Nr. is the configuration's: the SPA saves it there by the configuration PATCH before the booking (ee),
  never in the booking (rule 12); a refused save books nothing, a failed booking leaves it saved (a fact of the car).
  `GET …/stock-items/{id}/earlier-odometer` (`EarlierOdometerRead`: `km`, `source`, both null when none) is the km the
  booking compares with, for the form's hint and amber line (PR 12b, rulings ii, jj).
- **«Einkauf stornieren» reverses it** (`stock_acquisition`, If-Match, a required reason), in one
  transaction: one negated counter-entry per purchase entry not yet reversed — its `einstandspreis`, its
  «Nebenkosten» `landed_cost` line (KAN-920), a hand-booked `einstandspreis` from before — each keyed
  `storno:<the entry's id>` (a key could overflow the column),
  the purchase facts and `is_invoiceable` cleared, the car back in `pipeline` **keeping its VIN and
  `vehicle_id`** — it still blocks the VIN and is booked again without a new one (`record_purchase`
  restocks it without promoting; another VIN is 422 `purchase_vin_mismatch`) — audited with the
  reason, and `inventory.stock_item.storno` published.
- **A trade-in may go back to its contact** (Anto, KAN-572 option C): `returnedToContact: true` on
  the storno (default false; refused on any other car), audited with it; the contact context then
  reopens that contact as owner and keeper (`contact-vehicle-party.md`).
- A reserved car may be stornoed; the reservation stays. **Refused:** no booked purchase, a car that
  left stock, a contract on the car that requested its invoice (from Stock's contract projection,
  `events-stock-sales.md`).
- **The storno leaves every listing as it is** (Anto, KAN-1264, 2026-12-22, option 1; ADR-380 (6): a car not bought
  may be listed): no unpublish, no website change; the answer (`PurchaseStornoRead.listedOn`: channel codes, then
  `website`) and the audit row name where the car stays listed, and `PurchaseStornoDialog` says «Das Fahrzeug bleibt
  inseriert» in a pop-up. This replaces KAN-766's withdrawal and its `withdrawnFrom`/`stillShownOn`. A car once
  booked is never deleted, stornoed or not (`inventory-deletion.md`).
- **KAN-146's decisions, as Anto ruled them (KAN-747, 2026-11-18: A, C, A, A):** «Rechnung
  angefordert» counts as invoiced (1 A); a published car refused the storno (2 C) until KAN-766, whose withdrawal KAN-1264 replaced (above);
  `einstandspreis` stays closed to hand booking with the two keys reserved (3 A); the days in stock
  restart at the next booking (4 A). A storno and «Rechnung anfordern» can still race (no shared
  lock); Sales' reconciliation reports the result (`sales-reconciliation.md`).
- **A pre-1981 car is bought under its chassis number** (KAN-535, ADR-103 as amended; Anto,
  2026-11-13, option A). `vin` takes `NormalisedVinOrChassisNumber`; a chassis number needs the
  item's configuration to carry it (422 `chassis_number_requires_configuration`), with a first
  registration before 1981 and a make (`chassis_number_requires_pre_1981_registration`,
  `chassis_number_requires_make`), all before anything is written. Promotion resolves it through
  `vehicle.public.resolve_vehicle_mdm_by_chassis_number`: a record of `identifier_kind`
  `chassis_number`, unique by the number and `chassis_make_key` (the make, case, spaces, hyphens and
  accents ignored; `uq_vehicle_mdm_chassis_number_make`; a VIN is unique among VIN records,
  `uq_vehicle_mdm_vin`; a CHECK holds the pre-1981 date). Never found by its number alone (lookup,
  search, `match_vehicle`); the identity PATCH does not change its number (422
  `chassis_number_identity_fixed`) or move its registration past 1980 — «VIN korrigieren» corrects
  the number (Anto, 2026-11-14, `inventory-vin-correction.md`). Stock counts an ISO VIN
  once per Betrieb (`uq_stock_item_tenant_id_iso_vin_in_stock`) and a chassis-number car once by its
  record (`uq_stock_item_tenant_id_chassis_vehicle_in_stock`): two makes may share a number.
- **The purchase starts on the car's own page (ADR-380 (5); Anto, 2026-12-10; built, KAN-1263):** never from a
  search page (the row menu opens the car and runs it there), and «Fahrzeug aufnehmen» ends on that page, never
  continuing into the purchase (`inventory-screens.md`). Since KAN-1265 PR 10 it is on that page, no dialog
  (`CarPurchaseInPlace`; `inventory-car-purchase.md`). (ADR-380 (3), (4), (7): above, KAN-1261 and KAN-1262.)
