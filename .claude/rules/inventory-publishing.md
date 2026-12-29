---
paths:
  - "app/inventory/services/listing_conditions.py"
  - "app/inventory/services/listing_identity.py"
  - "app/inventory/services/listing_withdrawal.py"
  - "app/inventory/services/publishing.py"
  - "app/inventory/services/website_listing.py"
  - "app/inventory/services/not_for_listing.py"
  - "app/inventory/services/marketplace_transmission.py"
  - "app/inventory/services/feed_window.py"
  - "app/inventory/api/publishing.py"
  - "app/integration/adapters/autoscout24.py"
  - "app/integration/services/marketplace_bodies.py"
  - "app/integration/public.py"
  - "tests/inventory/test_kan1665_*.py"
  - "tests/inventory/test_inventory_publishing.py"
  - "tests/inventory/test_kan718_*.py"
  - "tests/inventory/test_kan735_*.py"
  - "tests/reporting/test_kan225_*.py"
---

# Stock on marketplaces and the Betrieb's website

Split out of `inventory.md` (KAN-1264), which still holds the rest of Stock.

- **A car not yet bought may be listed** (ADR-380 (6); Anto, 2026-12-10; KAN-1264): the lifecycle is no listing
  condition, so an ordered car in `pipeline` takes a sale price and is published on AutoScout24 or shown on the
  website once the per-channel conditions are met. AS24i v34.0 §4.8.1 names no mandatory field a car without a VIN
  cannot fill. «Einkauf stornieren» keeps every listing (`inventory-purchase.md`). Invoicing still waits for the
  purchase (K-12, FR-I-12).
- **AutoScout24 is the one marketplace** (KAN-72 struck ADR-062's Carmarket and Autolina): AS24i
  v34.0 drives the field mapping; the «Fotos & Inserat» tab (KAN-949) and channel enum (KAN-1081) name it alone. **Full delivery:** an object no longer transmitted is **deleted**
  there with its statistics and URL: unpublishing is a confirmed destructive action.
  `at_marketplace` is what the last delivered feed holds; `transmission_status` only the last
  attempt — judge «still listed» by the former (ADR-062 as amended, `test_kan718_*`).
  **The dealer's unpublish is refused while the channel has no enabled connection** and the marketplace
  holds the listing (409 `marketplace_connection_disabled`, KAN-735); offboarding's withdrawal is not.
  **A published car's edit re-sends the feed** (KAN-957): a listing-text PATCH on a published channel and
  each photo write state `inventory.stock_item.listing_changed` `{channel}` (per published channel); the
  price's `commercial_changed` is consumed too. The consumer skips a fact a later TRANSMITTED feed already held,
  else records the feed as due (`inventory_marketplace_feed_due`, KAN-1032, ADR-307): the worker's pass
  `feed_window.send_due` sends it 30 s after the latest change, at most 5 min after the first;
  a refused delivery backs off (30 s doubling to 1 h); reconciliation reports a row unsent 15 min after its window.
- **Publishing clears «Nicht inserieren»** (KAN-1265 PR 6): `publishing.publish` (AutoScout24) and
  `website_listing.list_on_website` clear it in their own transaction, audited `not_for_listing_cleared` with the
  channel (`services/not_for_listing.py`); marking a car still listed — on AutoScout24 `state` published or
  `at_marketplace`, on the website `is_listed` — is 409 `not_for_listing_while_listed` (`channels`).
- **What a listing names about the car** (KAN-925, `services/listing_identity.py`): make, model and
  `ModellBez` from the configuration (brand, model group, variant), else the vehicle record (make,
  model, trim) — all from one source, **never a split `vehicle_label`**; the kind is the
  configuration's, else the record's catalogue variant's (unknown sends a car); colour and body are the stock
  item's, which follow the configuration (`inventory.md`), the AS24 adapter wording the body code; model year and
  equipment features are the configuration's (`vehicle.public.get_configuration_listing_facts`,
  `get_vehicle_listing_facts`, both batched). Blocking conditions are **per channel** (`marketplace_blocking_conditions`): any
  listing's, then `Marke`/`Typ` when nothing names them and, on AutoScout24, `VehicleType` for a
  motorcycle (Anto, 2026-12-03, until MotoScout24); the adapter refuses the same
  listing again in the feed. A body code of the list the AS24 file has no word for (added at run time) leaves
  `Aufbau` unmet, code `body_style_not_worded`, and the feed refuses such a car published before (KAN-1665, ADR-530;
  `listing_identity.body_style_not_worded`). The file carries `Zusatztitel`, `Bemerkungen` and
  `Zustandsbeschreibung`; `Händlerbemerkungen` never leaves. Its column order is final (§4.3):
  `Ausstattung` stays empty until KAN-925 PR-2, `Hauptbild`/`Zusatzbilder` until PR-3b.
- **The Betrieb's website is stated, never transmitted** (KAN-225, ADR-174;
  `services/website_listing.py`): `reporting`'s public projection reads only the allow-listed
  snapshot; a write that changes a public field calls `restate_if_listed` in its transaction.
