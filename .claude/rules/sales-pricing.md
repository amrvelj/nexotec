---
paths:
  - "app/sales/services/pricing.py"
  - "app/sales/services/deal_margin.py"
  - "app/sales/services/priced_deal.py"
  - "app/sales/services/deal_editing.py"
  - "app/sales/services/line_items.py"
  - "app/sales/services/document.py"
  - "app/sales/services/snapshot.py"
  - "app/sales/schemas/offer.py"
  - "app/sales/schemas/contract.py"
  - "app/sales/schemas/line_item.py"
  - "tests/sales/test_sales_pric*.py"
  - "tests/sales/test_sales_discount_cap.py"
  - "tests/sales/test_sales_offer_pricing_bounds.py"
  - "tests/sales/test_sales_documents.py"
  - "tests/sales/test_kan824_*.py"
  - "tests/architecture/test_no_vat_treatment_field.py"
  - "tests/architecture/test_net_line_only_where_ruled.py"
  - "frontend/apps/dms/src/modules/sales/components/PriceBuildUp.tsx"
  - "frontend/apps/dms/src/modules/sales/components/NegativeMarginNotice.tsx"
  - "frontend/apps/dms/src/modules/sales/pages/OfferWorkspace.pricing*"
---
<!-- Maintainer note. ADR-033, ADR-053, ADR-057, ADR-098, ADR-212, ADR-287, ADR-291, ADR-NEW-1327, ADR-NEW-1067, ADR-NEW-1328. Moved out of sales.md by KAN-615 (2026-11-13)
for the pricing and document files. Last verified against main@e3ef324 (2026-12-21). -->

# Vehicle-sales pricing and VAT (ADR-057, as limited by ADR-212)

- **ADR-057's presentation rule is for vehicle sales** — offers, contracts, stock prices (ADR-212,
  2026-11-24). A workshop order and later a parts document show net and gross per position and one
  VAT line per payer (`aftersales.md`); `test_net_line_only_where_ruled.py` lets only `aftersales`
  and `parts` declare a net amount, so vehicle sales cannot drift.
- **A vehicle sale has one price: gross, CHF incl. MWST**, after all discounts; no net line, no VAT breakdown on
  screen or on the contact document. **There is no `vatTreatment`**, in any context (ADR-212 keeps it):
  `test_no_vat_treatment_field.py` scans `app/` and the frontend sources, not `alembic/` or locale JSON.
- VAT is **one line on the printed document only**, at `Dealership.vat_rate` (Notion's
  `dealer_settings.vat_rate` does not exist), directly under «Verkaufspreis», before the trade-in
  and «Zu bezahlen»; no `vat_rate`, no VAT line — never a guessed rate.
- **Ruled, not built:** the VAT code of a sale comes from the customer type, with a rate per date (ADR-287,
  KAN-1011) — still no VAT mode on a vehicle, offer or contract.
- **One margin, incl. VAT** (KAN-1327; Anto, 24.12.2026; ADR-291 (8), ADR-NEW-1327): the sale price incl. MWST minus what
  was paid incl. VAT, on the car page, the Stock list, offer, contract and Sales list alike. The formula is Stock's
  `services/margin.py`; Sales calls `inventory.public.get_stock_item_cost_basis` and `margin_amount` (`pricing.py`), never a
  formula of its own. The cost is not frozen with the car: an open deal re-reads it at every build-up and when its contract
  is made (`apply_margin`). No snapshot carries the cost's parts since; an older one's are read by nothing. On screen: «Kostenbasis».
- **A deal's margin follows the car's cost, a confirmed contract's too, until «Rechnung anfordern» fixes it** (KAN-1067;
  Anto, 15.12.2026; ADR-NEW-1067): `services/deal_margin.py` re-reads the cost on Stock's `purchased`, `storno` and
  `cost_changed`, never the price, audited, no version bump. `request_invoice` reads it once more under the row lock and
  sets `margin_fixed_at`; nothing moves it after. The offer of a signed contract stands as signed (ADR-041).
  A contract signed with a figure before KAN-1327's formula keeps it (Anto, 24.12.2026): migration `7d3b9e1f4a60` fixed it
  at its signature (one confirmed while that deploy ran: `backfill_open_deal_margins.py --signed-before`).
- **The VAT line is computed on the full gross price, never on `payable`** (ADR-098): the trade-in
  pays part of the price, it does not reduce it (CHF 36,000 with a CHF 10,000 trade-in at 8.1 %
  prints CHF 2,697.50). A tax advisor confirmed it on 2026-11-03 (KAN-436). Generated documents
  keep their frozen figure.
- Of ADR-033/ADR-053 only the **fiktiver Vorsteuerabzug** (Art. 28a MWSTG) survives; margin
  taxation (Art. 24a) is out of v1. It is a purchase-side fact owned by Stock;
  Sales neither reads nor writes it, and it does not lower the margin's cost (KAN-1327).
- **Pricing bounds:** `OfferUpdate` takes `ContractUpdate`'s bounds (no negatives;
  `test_sales_offer_pricing_bounds.py`).
- **A discount never exceeds what it is taken off** (KAN-1328, ADR-NEW-1328): the total one the car and its accessories, a
  line's its line. Written, a larger one is 422 `discount_exceeds_price` (`pricing.require_discount_within`; the field holds
  it with the reason); on a deal without a price any amount is. One that stands is never refused: a price that falls later, a
  cheaper next car's too, caps it (`resolve_discount`), the typed value kept.
- **A negative margin is said, never blocked** (KAN-1328, D-A-18): `NegativeMarginNotice` on the price card and in the generate
  dialog, in words without the figure, which stays behind the closed disclosure; nothing for a role without the margin.
- **Sales rounds through `app/core/money.py`** (KAN-824, ADR-215; Anto, 2026-11-25, option A): a percent
  discount is exact, then `to_rappen` (half away from zero — a half Rappen rounds up); the printed VAT is
  `included_vat(gross, rate)`. Never a re-summed `payer_totals` total: the gross price stays as typed (ADR-057).
