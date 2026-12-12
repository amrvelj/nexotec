---
paths:
  - "app/parts/**"
  - "tests/parts/**"
  - "tests/parts_support.py"
  - "tests/aftersales_slice2_checks.py"
  - "tests/architecture/test_aftersales_slice2_checks.py"
  - "alembic/versions/parts/**"
  - "tests/architecture/test_parts_*.py"
  - "tests/architecture/test_every_purchase_is_a_purchase_order.py"
  - "tests/architecture/test_the_limit_is_one_function.py"
---
<!-- Maintainer note. ADR-257 to ADR-262, ADR-266, ADR-267, ADR-273, ADR-275, ADR-279 (KAN-963,
2026-12-04/05). Summarises the Aftersales PRD page «Build slice 2 - parts, and the limit»
(version 1.1 of 2026-12-05) https://app.notion.com/p/42b3e79334dd81feb743de0899e0f593 — binding;
read the section behind a line before building against it. Its thirteen tickets (section 8):
KAN-963, 964, 1006, 965, 1007, 966, 967, 1008, 968, 969, 1005, 1009, 1010, built in the order of
«Depends on». Settings, master data and the starting sets: `parts-admin.md`.
Last verified 2026-12-07 against KAN-963 PR 10's branch (main@ddd3bdaf merged in); the purchase
line added 2026-12-12 with KAN-1006 PR-1 (ADR-356). -->

# Parts (the article, the shelf, the parts store)

- **Slice 2 is the whole road of a part:** onto the order, bought or taken from the shelf, to the
  car, onto the bill, back to the supplier. Left out (section 2): cash and counter sale (rulings
  194, 218), the price file import, a file import of an existing shelf, supplier interfaces — do
  not build them in.
- **Its checks are 101 to 223 (section 7), each with an owner in the index**
  `tests/aftersales_slice2_checks.py` (ruling 214): the tickets that own a check and, once built,
  the tests that prove each ticket's share. `test_aftersales_slice2_checks.py` fails on a check
  without an owner, an uncollected proof (KAN-1057), and a ticket marked built that leaves a check
  it owns unproven. **A pull request that builds a rule adds its proof there**; checks 152, 153 and
  198 belong to every ticket with a screen or a quantity field.
- **Who owns what (ADR-257).** Article, article group, unit, reasons, the supplier's parts data,
  stock, movement, hold, purchase order, delivery, return and the count are `parts`' — tables
  `parts_*`, each mapped by a class of `app.parts` (`test_parts_tables_are_parts.py`; a name cannot
  say what a table is — that is the reviewer's). The article position, the answer, the limit, the
  part request and the events on the order are `aftersales`'.
- **Parts never reads the order** (decision 92; `test_parts_never_reads_the_order.py`): no import of
  `app.aftersales`, `reconciliation.py` included — ADR-107's exemption is closed for this pair;
  integrity between the two is Aftersales' reconciliation, which reads down.
- **Effects travel one way (ADR-273).** What changes on the order reaches Parts by a **call of the
  order** through `parts.public` — Parts first (idempotency key, compensating call) or decided, then
  carried out (an instruction row in the order's transaction, carried out after its commit); every
  call names the line's purpose reference and a sequence that only rises. **Parts consumes no
  Aftersales event** and `app/worker.py` hands it none (same test). Parts states facts in the past
  tense; Aftersales consumes them.
- **What a share is for (ADR-275 (3)):** the opaque line reference, the order number, and the car
  by the three-column pattern (vehicle id, plate label, `labelRefreshedAt`), refreshed from
  Vehicle's facts — Vehicle lies below Parts, so this is no read of the order. A document sent to
  a supplier is a snapshot.
- **The switch «Parts» is not the area (ADR-258, ADR-279; rulings 190, 195, 215).** Every route
  served from `app.parts` carries the gate `aftersales`; none carries `parts` alone. The second
  gate `parts` licenses **starting** shelf work (the stock article's own data, a new hold, a line
  taken from the shelf, goods receipt for the shelf, correction, the count, «Ins Lager nehmen»,
  the stock lists, the organised parts store) — those routers are listed in
  `test_sales_routers_carry_entitlement_gate.py` as they land (`api/article_shelf.py` so far).
  **Finishing** — book out, take a booking back, «Teile klären» for a share that exists — needs
  `aftersales` alone; KAN-1007 brings those routes and names them in that test as its one
  exception (it has none yet). The service refuses a new share from the shelf while the module is
  off. Stock rows, the journal and open holds stay stored. Settings are keys `parts.*` declared with module
  `aftersales`.
- **One rule for every field** (section 3.1; `services/field_rules.py`): quantity, price, coming
  date and «far above» refuse behind the screen with a reason; the caller reads P4 and P5 and the
  unit and passes them in. Use them — never a second check of the same thing; Aftersales gets
  them through `parts.public` when its first date field needs P4. «Far above» is strictly above
  factor × measure (ADR-261 (4)); **each screen measures against its own figure** — a delivery
  against what is ordered, a position against what the job needs, a count or correction against
  the shelf (ruling 200) — and **against zero the factor asks nothing** (ruling 201). A
  level that may be zero (minimum, target) is not a quantity.
- **Every purchase is a purchase order** (decision 101, ADR-259), also the one nobody sees.
  `test_every_purchase_is_a_purchase_order.py` holds a closed list: **every new `parts_*` table is
  entered there** as the purchase order, as bound to one (reached from it by NOT NULL foreign keys),
  or with the sentence why it records no purchase.
  **The limit is one function in Aftersales** (ruling 188): `test_the_limit_is_one_function.py` binds
  O8/O9 to `app/aftersales/services/addition_limit.py`; nothing in `parts` works it out. Both tests
  say what they cannot prove before KAN-1006 and KAN-968.
- **A part bought for an order (KAN-1006 PR-1; ADR-356).** `parts_purchase_order` (numbered from
  Platform's range «Teilebestellung», TB-…) → `_line` (article, quantity, net price, deposit,
  expected date) → `parts_purchase_share` per purpose (`parts_purpose`: the order's opaque line
  reference, order number, car; `last_sequence`), the surplus of an arrival in
  `parts_part_without_order`, every order/arrival/take-back/new date in the append-only
  `parts_purchase_movement` (value exact at seven decimals; no price = «cost unknown», never 0).
  The order's calls, Parts first, commit on the session handed in: `order_for_purposes`,
  `mark_arrived`, `take_back_arrival` (a whole arrival; partial with the tickets that move pieces
  on), `change_expected_date` — each under `locks.lock_purposes`, replaying its idempotency key,
  answering `Superseded` to a sequence not above the last; reads `shares_of`, `purchase_places`.
  Facts: `parts.purchase_share.arrived|arrival_taken_back|expected_date_changed` (Aftersales),
  `parts.goods.received|receipt_taken_back` (Finance, ADR-277; document number = the purchase
  order's until goods receipts are numbered with deliveries, KAN-967); a share's facts carry its
  rising `shareVersion`, and decimals leave at their stored scale. A purpose names one car (409
  `parts_purchase_purpose_car_changed`); its plate (check 222) is plan step 8, unstamped until then.
  A contact merge moves purchase orders too (`supplier_references.REPOINTED`, held by a test).
- **The tallies (ADR-260; section 3.11)** live in `tests/parts/tally/`: the pieces by place
  **and reference** (purchase order, line, return) and the average price per shelf article, kept by
  the test, never read from Nexotec's movements — no model, service, SQL or table name there, and a
  reader lives nowhere else (`test_tally_reads_no_movements.py`). Compared after every action, to
  the Rappen. **Every ticket of the slice extends them:** an action per thing a user can do (it
  tells both tallies), the reader for Nexotec's own figures, a door in `pieces.DOORS` for a new way
  in or out of the house. The third, of money (`money.py`, ADR-274 (6)), runs since KAN-1006 PR-1
  against Nexotec for parts bought for orders (`tally/purchases.py`, reader
  `NexotecPurchases` over `parts.public.purchase_places`); the shelf still runs on
  `reference_shelf.py` until KAN-965. Articles ticked «in the house» (ruling 192) stand outside them.
- **What the shelf stores (ADR-260 (6)):** the running average and the unit value a booking left
  with at `Numeric(20,10)`, half-up; a take-back returns at that stored value; the Rappen only at the
  edge. An average at four decimals or fewer, or a booking's cost at the Rappen, drifts past check
  199 and the tally stops it (ten is the architect's margin; six also hold) — never loosen the tally.
- **Numbers (ADR-261).** Quantity `Numeric(12,3)`, a decimal string on the wire; a unit without
  «takes decimals» takes whole numbers. Price per unit `Numeric(12,4)` as typed; purchase prices are
  always net, list and hand prices keep the basis of P7 (ruling 189) and a client sending the other
  basis is refused, never relabelled. Prices are append-only rows per article, location and kind
  (the architect's choice; decision 107 itself says a new price changes no existing line). The
  article is the aggregate (one version); «asked once» is a 409 with the figures until the request
  confirms. Search (decision 141): one folded `search_text`, plain `LIKE`.
- **The article (ADR-267 (6); section 3.1).** `parts_article`: our number once per Betrieb on
  `number_key` (no case, dashes, spaces — decision 204); the double (decision 94) is 409
  `parts_article_double` until `confirmDouble`; supplier numbers are part of it, naming
  `parts_supplier` (`suppliers.ensure_supplier_row`). The list is the grid standard
  (`article_grid.py`: a new column is a registry column or excluded with its reason). Lock
  order for every Parts writer: `locks.py`. A unit or group in use is not deleted.
- **The article per location (ADR-267 (2), (6)).** `parts_location` is the only Parts table
  holding a location's id (`test_parts_names_a_location_once.py`; nightly `parts.location_labels`,
  gauge `parts.location`); shelf rows `parts_article_location` and prices point at it. A stock
  article has per location a storage place (check 197; the search reads it), minimum and target
  (`check_level`: zero allowed; target not below minimum; a field not named is left alone) and a
  preferred supplier (a contact merge re-points it). «List price old» (P3, per location) is worked
  out on read — `isListPriceOld` and the chip `list_price_old`, no column — and ends with a new list
  price or «Listenpreis bestätigen» (ruling 220: the price in force entered again, same amount and
  basis, today's date and name).
- **Links and merge (ADR-267 (o)–(s); decision 121, ruling 205).** `replaced_by_article_id` (no circle)
  and `parts_article_alternative` (a pair stored once, read both ways, owned by the save naming it; a save sends changes, never a list) —
  `article_links.py`. `article_merge.py`: the chosen article keeps its fields and prices in force; it
  takes the other's supplier numbers, shelf rows (needs the switch «Parts») and links, never closing
  a successor circle; price rows never move (`GET …/price-history` reads them through `merged_into`);
  the other is inactive, unlisted, unchangeable (409 `parts_article_merged`); its numbers and its
  double name the survivor; fact `parts.article.merged`.
- **Rights (ADR-262, ADR-267; Anto, 2026-12-04, ruling 204).** `parts_purchase_prices` («see
  purchase prices and cost»): aftersales, parts, auditor, manager. `parts_articles` («change
  articles and prices», and what Parts keeps about a supplier): read aftersales, parts, auditor,
  manager; write parts, manager. `parts_master_data` (groups, units, reasons): the manager writes.
  The technician is on none; purchase price and cost travel in one nested block that is null
  without the right, and a sales price worked out from the purchase price is left out with it. The advisor still creates an article on demand, marked «new, not checked»
  (ruling 198).
- **Supplier (ADR-262, ADR-267; section 3.2).** A **business** contact holding the role
  «supplier» (ruling 199; `contact.public.supplier_contact` / `list_supplier_businesses`, paged —
  the cursor is Contact's). What Parts keeps about it is `parts_supplier`, one row per Betrieb and
  contact, made the first time something is stored (409 `parts_supplier_role_required` without
  the role, `parts_supplier_business_required` for a private person) — **the only Parts table
  holding the contact's id** (`test_parts_names_a_contact_once.py`; three-column pattern once;
  nightly `parts.supplier_labels`, gauge `parts.supplier`); every other Parts table names a
  supplier by a foreign key to this row. Every write takes the contact's lock first
  (`locks.lock_supplier_contact`; several: sorted); `parts.contact_merged` takes the duplicate's
  and the survivor's (the end of the merge chain, read again once both are held), then re-points the
  row or — where the survivor has one — keeps the survivor's values, fills its blanks and
  deletes the duplicate's (`test_kan963_supplier_races.py`). A contact that lost the role keeps
  its row, read-only, and leaves the list. The shop's address is http(s) without a login in it.
  API names: `accountNumber` («Unsere Kundennummer»: no API name says «customer», ADR-210),
  `deliveryTimes`, `orderCutoff` («delivery note» is the Lieferschein). API
  `/v1/dealerships/{id}/parts/suppliers` behind `aftersales` alone; `If-Match: 0` creates. The
  contact's role and Stock's purchase dialog are not Parts' to change.
