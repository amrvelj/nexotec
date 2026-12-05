---
paths:
  - "app/parts/**"
  - "tests/parts/**"
  - "tests/parts_support.py"
  - "frontend/apps/dms/src/components/partsAdmin/**"
  - "frontend/apps/dms/src/pages/workshop/ArticleGroupsPage*"
  - "frontend/apps/dms/src/pages/workshop/PartsSettingsPage*"
  - "app/checklist_registry.py"
  - "alembic/versions/parts/**"
  - "tests/architecture/test_parts_*.py"
  - "tests/architecture/test_every_purchase_is_a_purchase_order.py"
  - "tests/architecture/test_the_limit_is_one_function.py"
---
<!-- Maintainer note. ADR-257 to ADR-262, ADR-266, ADR-267 (KAN-963, 2026-12-04/05). Summarises the Aftersales PRD page
«Build slice 2 - parts, and the limit» (version 1.0, approved by Anto 2026-12-03)
https://app.notion.com/p/42b3e79334dd81feb743de0899e0f593 — binding; read the section behind a line
before building against it. Its tickets: KAN-963 to KAN-969, built in the order of «Depends on».
Last verified against main@ba33738 (2026-12-04). -->

# Parts (the article, the shelf, the parts store)

- **Slice 2 is the whole road of a part:** onto the order, bought or taken from the shelf, to the
  car, onto the bill, back to the supplier. Left out (section 2): cash and counter sale (ruling 194),
  the price file import, the first load of a shelf, supplier interfaces — do not build them in.
  Its checks are 101 to 201 (section 7); a ticket cites its checks by number.
- **Who owns what (ADR-257).** Article, article group, unit, reasons, the supplier's parts data,
  stock, movement, hold, purchase order, delivery, return and the count are `parts`' — tables
  `parts_*`, each mapped by a class of `app.parts` (`test_parts_tables_are_parts.py`; a name cannot
  say what a table is — that is the reviewer's). The article position, the answer, the limit, the
  part request and the events on the order are `aftersales`'.
- **Parts never reads the order** (decision 92; `test_parts_never_reads_the_order.py`): no import of
  `app.aftersales`, `reconciliation.py` included — ADR-107's exemption is closed for this pair. Parts
  keeps what a hold, purchase or booking is for **as given** (opaque purpose reference, order number,
  label with the plate), never refreshed. What changes on the order arrives as an Aftersales event
  whose name `app/worker.py` hands in; integrity between the two is Aftersales' reconciliation.
- **The switch «Parts» is not the area (ADR-258; rulings 190, 195).** Every route served from
  `app.parts` carries the gate `aftersales`; the routers of the shelf and the organised parts store (section
  3.19, right column) carry `parts` as a second gate and are listed in
  `test_sales_routers_carry_entitlement_gate.py`; none carries `parts` alone. Settings are keys
  `parts.*` declared with module `aftersales`.
- **Settings P1 to P7** (section 5): declared and read in `services/parts_settings.py`, registered
  through `parts.public.register_settings`. Only P7 `parts.prices_entered` refuses while not set
  (409 `parts_prices_entry_basis_not_set`) and is a setup-checklist item; P1 to P6 are quiet —
  not set means the mark, the list or the limit does not exist. One exception (section 5): «a
  delivery above what is open is always asked», whatever P5 — the delivery's own rule (KAN-967).
  No number has a shipped value.
- **Master data** (section 5): units (`parts_unit`, «takes decimals»), article groups
  (`parts_article_group`: a markup in percent or none, «may be added without asking», «paarweise»)
  and reasons (`parts_reason`, one list per kind; an empty list means the reason is typed) — one
  service for the three (`services/master_data.py`): a name once per list ignoring case (on
  `name_key`, folded in Python — never `lower()`, which hangs on the database's ctype; the model
  keeps the key on every mapped write, so a bulk `UPDATE`, raw SQL or a migration that sets
  `name` sets `name_key` with `fold_name` itself), a decimal
  at its column's scale, every write under the Betrieb's lock (`services/locks.py`), audited,
  `If-Match`. API
  `/v1/dealerships/{id}/parts/{units,article-groups,reasons}` behind `aftersales` alone, matrix row
  `parts_master_data`, Dealer Administration to the session guard. Migrations: chain `parts`.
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
  or with the sentence why it records no purchase. Behaviour is KAN-964's.
  **The limit is one function in Aftersales** (ruling 188): `test_the_limit_is_one_function.py` binds
  O8/O9 to `app/aftersales/services/addition_limit.py`; nothing in `parts` works it out. Both tests
  say what they cannot prove before tickets 2 and 6.
- **The two tallies (ADR-260; section 3.11)** live in `tests/parts/tally/`: the pieces by place
  **and reference** (purchase order, line, return) and the average price per shelf article, kept by
  the test, never read from Nexotec's movements — no model, service, SQL or table name there, and a
  reader lives nowhere else (`test_tally_reads_no_movements.py`). Compared after every action, to
  the Rappen. **Every ticket of the slice extends them:** an action per thing a user can do (it
  tells both tallies), the reader for Nexotec's own figures, a door in `pieces.DOORS` for a new way
  in or out of the house. Until KAN-965 they run on `reference_shelf.py` only — ticket 1 has no
  stock to compare. Articles ticked «in the house» (ruling 192) stand outside both.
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
- **Rights (ADR-262, ADR-267; Anto, 2026-12-04, ruling 204).** `parts_purchase_prices` («see
  purchase prices and cost»): aftersales, parts, auditor, manager. `parts_articles` («change
  articles and prices», and what Parts keeps about a supplier): read aftersales, parts, auditor,
  manager; write parts, manager. `parts_master_data` (groups, units, reasons): the manager writes.
  The technician is on none; purchase price and cost travel in one nested block that is null
  without the right. The advisor still creates an article on demand, marked «new, not checked»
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
- **Nexotec ships no figure** (section 5): the starting set of units has names and «takes decimals»
  only. `consumers.py` copies it on `platform.module_entitlement.granted` for `aftersales`, once ever
  (marker `parts_starting_set`; ruling 196, check 201): a unit renamed or removed never comes back,
  a name the Betrieb already uses is left alone. Betriebe that held Aftersales before get it by
  `scripts/restate_module_entitlements.py --module aftersales`. **A copied unit is a sample**
  (`is_sample`; ruling 174, ADR-222) until the manager changes it or confirms it
  (`POST …/units/{id}/confirmation`); while a sample it follows the Betrieb's correspondence
  language (KAN-841's rule; consumer of `platform.dealership.updated`, audit
  `starting_set_renamed`). Article groups and reasons have no starting set (reasons: ruling
  202 — an empty list means the reason is typed).
- **Where they are configured (A-RULE-0; ruling 203):** two tabs of Verwaltung › «Werkstatt» —
  `/administration/workshop/article-groups` and `…/parts` (P1 to P7 through the shared
  `SettingRows`, the units, the four reason lists); `components/partsAdmin/`. The first article
  group is a setup-checklist item, `parts_article_groups` — a `ChecklistContribution` handed out by
  `parts.public` and registered in `app/checklist_registry.py` (ADR-266); P7's item keeps linking
  to `/administration/settings/parts`, the same rows.
