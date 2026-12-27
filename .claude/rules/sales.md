---
paths:
  - "app/sales/**"
  - "tests/sales/**"
  - "tests/architecture/test_adr_047_no_shared_transaction.py"
  - "alembic/versions/sales/**"
---
<!-- Maintainer note. PRD-Sales v2 (S-D10); ADR-041/046/047/049/050/051/052/057/063/065/083/086/088/098/109/135.
KAN-615 (2026-11-13) cut it to the invariants: screens in sales-screens.md, reconciliation in
sales-reconciliation.md; KAN-1138 (2026-12-15) moved the contract-only rules to sales-contracts.md. Last verified against main@e3ef324 (2026-12-21). -->

# Sales: offers, contracts, pricing, documents

## Events and boundaries
- **ADR-047** (rule 12); the one ruled exception is number allocation (ADR-109, below).
- **Contracts** — events (ADR-046), purchase replica (ADR-052), legacy contract (ADR-050), start,
  buyer, reopening, the purchase gate, completeness, a failed confirmation: `sales-contracts.md`.
- An offer and a contract on a stock car carry its stock number (rule 2's pair),
  copied once onto the deal, cleared with `stock_item_id`, carried to a contract and a copy; the
  car's name is Stock's, re-read at each freeze (KAN-1167). Every cross-context id on a Sales table is reconciled (`sales-reconciliation.md`).
- **A pending contract's buyer is picked through the one `offer.apply_contact_change`** both hosts
  use (the offer and the contract; `sales-contracts.md`).
- **One live contract per offer** (`offer_already_contracted`, under the offer's row lock); a
  cancelled contract frees it, a cancelled offer makes none (`offer_cancelled`, KAN-921). **An offer with a live contract is read-only** (Anto, KAN-408):
  a draft's every write, and any offer's seller-only change, cancel and document, are 409
  `offer_has_contract`; an open offer's other writes hit the reason-less status 409 first. The
  contract is edited itself while pending (ADR-083).
- **The deal row follows its deal's live entity** (`deal_projection.py`): the live contract, else
  the offer (a cancelled contract hands it back; none once deleted); a contract without an offer keeps its own row. A document re-projects it.
- **A cancelled offer reopens** (ADR-269) to `status_before_cancel` (none: draft) **or is soft-deleted**
  (`deleted_at`: every offer read, documents too, is a 404; refused once a contract exists).
- **Row locks offer → contract → deal**, after the contact's attach lock (ADR-135,
  `contact_attach_lock.py`) that a buyer attach, an offer copy, `sales.contact_merged` and any
  new write changing a deal's contact take (never a FOR SHARE read through `contact.public`,
  ADR-047). `upsert_deal_projection`
  flushes its caller's changes first, the contact merge's repointing flushes in the same order,
  and an offer's or contract's row is written or locked (`priced_deal.lock_editable`) before its
  line items.

## The responsible seller (Anto)
- `owner_user_id` + label on offer, contract and deal (rule 2): the creator by default when they
  act in the Betrieb (`platform.public.get_active_user_acting_in` — homed or an active member,
  active or invited; the contact advisor's rule too), a colleague after a hand-over, nobody once a
  leaver's deals went to the unassigned queue (open offers and pending contracts; drafts stay
  hidden). `created_by` stays who typed it (A-RULE-5). The PATCH takes `ownerUserId` (422 for
  someone who cannot act there); alone, also on an open offer without a live contract and on a
  pending contract priced without inputs. A contract takes its offer's seller only while that
  seller is active or invited, else its creator. `services/ownership.py` is Sales' ownership
  provider (`platform-users.md`, D-A-35). The labels follow a rename overnight
  (`events-worker.md`); the buyer's name and language move on open work only, signed work keeps
  its name, and an offer with a live contract of its own buyer mirrors it. `contact_locality`
  stays unfilled (ruled).

## Price and VAT (ADR-057)
One gross price (vehicle sales, ADR-212), the printed VAT line (ADR-098), the fiktiver Vorsteuerabzug, the pricing bounds
and the discount cap: `sales-pricing.md`. **There is no `vatTreatment`.**

## Contract rules
The contract's own lifecycle is `sales-contracts.md` (the split is held by `tests/test_kan1282_rule_splits_load_where_they_govern.py`); what binds offer code too:
- **A pending contract is editable, a confirmed one frozen** (ADR-083): its edits run the offer's
  own code (`PricedDeal`, `deal_editing` — the one vehicle-and-price edit), it holds the offer's
  pricing inputs and line items, and a non-pending one refuses every write. **Never give the
  contract a second copy of a pricing rule.**
- **Every offer and contract route that changes the row loads it `for_update`**: the second of two
  saves is a stale-version 409 (If-Match alone would let an edit land after signing). A trade-in save is one transaction holding that lock to its commit
  (`test_sales_trade_in_lock.py`).
- An edit publishes no event — except a deal starting to hold a configuration id, which publishes
  `sales.{offer,contract}.configuration_attached` in its own transaction (`vehicle-configurator.md`).
- **Leasing figures** (`leasing_down_payment`, `_term_months`, `_km_per_year`): offer and contract
  alike, bounds once in `LeasingFiguresUpdate`, edited through `deal_editing`, frozen with the
  contract; a term makes the deal leasing (`deal_editing.financing_of`; ADR-330).
- `TradeInRequest.contactId` is deprecated: ignored but for its 404 (Anto, KAN-562).
- **ADR-065** — a credit block stops contract confirmation, not the offer; an address-less
  contact is gated at confirmation (D-20). Do-not-contact refuses the offer, a contract straight
  from the contact, an attach and every confirmation; a merged contact every attach.

## Documents
Rendering, wording and sending: `sales-documents.md`.
- **ADR-041** — an offer, and a pending contract through the same function, freeze a
  `vehicle_snapshot`. **Path B** (FR-C-12) is the configurator, `build` only: `configurationId` prefills the
  base price, freezes the spec block and turns its price lines into factory-option lines,
  re-frozen on a new configuration version while editable; it travels to the contract and onto the
  pipeline item. **A copied offer gets a configuration of its own** (FR-C-11, copied on its own
  session and discarded if the offer write fails); the trade-in keeps the one its valuation was
  judged on and has no vehicle-mdm record. The offer document prices factory-option lines, the
  contract's only names them; a stock car's lines carry four texts
  (`test_kan665_stock_options_four_languages.py`).

## Visibility and numbers
- **ADR-049** — full commercial visibility in the dealership, the technician aside (KAN-869), unless the Betrieb sets a role to read Verkauf «ohne Preise» (ADR-348, ADR-370: the trade-in purchase price null; margin and cost basis only with Bestand «ohne Preise» too — the looser setting decides; the customer's prices and the discount stay), or closes it (403, writes too; `require_module_read(ReadModule.SALES)`, every Sales router; `platform-read-access.md`); **ADR-029** at the group boundary.
- **A draft stands in no list and no search** (KAN-1695; Anto, 27.12.2026): only whoever started it is suggested it, on a
  new offer (`services/recent_drafts.py`). 30 days after its last change (`edited_at`) it is deleted for good, unless a
  contract was ever made from it (ADR-NEW-1695-b, `services/draft_retention.py`; the database refuses any other DELETE).
- Offer and contract numbers are working business keys; the gapless legal number is the
  invoice's (ADR-032, `finance.md`). **Both come from the Betrieb's ranges** (ADR-109,
  `platform.public.allocate_number`, inside the document's transaction). **An offer takes its number when its
  draft ends** (KAN-1695, ADR-NEW-1695; `numbering.take_offer_number`, under the offer's row lock): at the generation, or
  at a contract straight from the draft. A draft, a copy too, has none (`offer_number`, `sales_deal.number` null; one
  from before keeps its own): name an offer by `offer.named`, never by the bare number. Sales' old `offer` counter is
  retired (ADR-159); the `contract` one is kept in step for old code only (ADR-443, `platform-documents.md`).
