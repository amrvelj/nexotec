---
paths:
  - "app/parts/services/master_data.py"
  - "app/parts/services/parts_settings.py"
  - "app/parts/services/starting_*.py"
  - "app/parts/services/setup_checklist.py"
  - "app/parts/models/master_data.py"
  - "app/parts/models/starting_set.py"
  - "app/parts/api/master_data.py"
  - "app/parts/consumers.py"
  - "tests/parts/test_kan963_starting_*.py"
  - "tests/parts/test_kan963_master_data_api.py"
  - "tests/parts/test_parts_settings.py"
  - "frontend/apps/dms/src/modules/admin/components/partsAdmin/**"
  - "frontend/apps/dms/src/modules/admin/components/listSection/**"
  - "frontend/apps/dms/src/modules/admin/pages/workshop/ArticleGroupsPage*"
  - "frontend/apps/dms/src/modules/admin/pages/workshop/PartsSettingsPage*"
  - "app/checklist_registry.py"
---
<!-- Maintainer note. ADR-222, ADR-258, ADR-266 (KAN-963, 2026-12-04/05). Summarises section 5 of
the Aftersales PRD page «Build slice 2 - parts, and the limit» (version 1.1 of 2026-12-05)
https://app.notion.com/p/42b3e79334dd81feb743de0899e0f593 and Dealer Administration, revision 1.3
— binding; read the section behind a line before building against it. The area itself: `parts.md`.
Last verified against main@e3ef324 (2026-12-21). -->

# Parts: settings, master data and the starting sets

- **Settings P1 to P7** (section 5): declared and read in `services/parts_settings.py`, registered
  through `parts.public.register_settings`, keys `parts.*` with module `aftersales`. P7
  `parts.prices_entered` acts as «inkl. MWST» while not set (`ACTS_AS`, ADR-380 (11), KAN-1268) — the
  one exception to «Nexotec ships no figure» — and is no setup-checklist item; P1 to P6 are quiet —
  not set means the mark, the list or the limit does not exist. One exception (section 5): «a
  delivery above what is open is always asked», whatever P5 — the delivery's own rule (KAN-967,
  KAN-1008). No number has a shipped value.
- **Each price is typed on either side** (Anto, 2026-12-21, «A»; KAN-1268): the article dialog
  (T4) gives the list price and the price by hand each a switch «netto | inkl. MWST» preset to P7,
  previews the kept figure, and sends the side per price; the server keeps P7's side
  (`article_prices._on_basis`: `core.money.Price`, `to_rappen`, half up).
- **A unit's «takes decimals» goes off only while no article in it holds a fraction** (purchase-unit
  content or a shelf minimum/target; merged articles aside) — else 409 `parts_unit_fractions_held` with
  the count `articles` (ruling 235, KAN-1018; `master_data._refuse_whole_while_fractions`, under the
  master-data lock every article write takes; the shelf's stock joins the count with KAN-965).
- **Master data** (section 5): units (`parts_unit`, «takes decimals»), article groups
  (`parts_article_group`: a markup in percent or none, «may be added without asking», «paarweise»)
  and reasons (`parts_reason`, one list per kind; an empty list means the reason is typed) — one
  service for the three (`services/master_data.py`): a name once per list ignoring case (on
  `name_key`, folded in Python — never `lower()`, which hangs on the database's ctype; the model
  keeps the key on every mapped write, so a bulk `UPDATE`, raw SQL or a migration that sets
  `name` sets `name_key` with `fold_name` itself), a decimal at its column's scale, every write
  under the Betrieb's lock (`services/locks.py`), audited, `If-Match`. API
  `/v1/dealerships/{id}/parts/{units,article-groups,reasons}` behind `aftersales` alone (plus the Workshop read gate,
  ADR-348), matrix row
  `parts_master_data`, Dealer Administration to the session guard. Migrations: chain `parts`.
- **Nexotec ships no figure** (section 5). Two starting sets, each copied on
  `platform.module_entitlement.granted` for `aftersales`, **once ever per Betrieb and set** (marker
  `parts_starting_set`, one row per `set_code`): the five units with their «takes decimals»
  (ruling 196, check 201), and seven article groups — Ersatzteile, Verschleissteile, Reifen und
  Räder, Öle und Flüssigkeiten, Batterien und Elektrik, Zubehör, Kleinmaterial — **names only: no
  markup, no tick** (a check refuses a sample with either; rulings 213, 219, check 209). An entry
  renamed or removed never comes back; a name the Betrieb already uses is left alone. One engine
  for both (`services/starting_sets.py`); a new set is a `SeedSet` there, never a second copy
  routine. Betriebe that held Aftersales before get what they lack by
  `scripts/restate_module_entitlements.py --module aftersales`.
- **The default article group** (`is_default`, one per Betrieb by a partial unique index;
  `default_chosen` when the manager set it): the first group of a Betrieb without one is it;
  `POST …/article-groups/{id}/default` moves it and marks it chosen (both rows audited, no sample
  ended; `master_data.move_default` is the one writer); the copy makes «Ersatzteile» the default
  unless one was **chosen** (a group of the Betrieb's own of that name becomes it). The default is
  deleted only as the last group — otherwise 409 `parts_article_group_is_default`, said after «in
  use». The article dialog (T4) proposes it for a new article. **Not built yet:** created on demand
  (KAN-1006), the count (KAN-1007) read `master_data.default_article_group`.
- **A copied unit or group is a sample** (`is_sample`; ruling 174, ADR-222) until the manager
  changes it or confirms it (`POST …/{units,article-groups}/{id}/confirmation`); while a sample
  it follows the Betrieb's correspondence language (KAN-841's rule; consumer of
  `platform.dealership.updated`, audit `starting_set_renamed`). Reasons have no starting set
  (ruling 202 — an empty list means the reason is typed).
- **Where they are configured (A-RULE-0; ruling 203):** two tabs of Verwaltung › «Werkstatt» —
  `/administration/workshop/article-groups` and `…/parts` (P1 to P7 through the shared
  `SettingRows`, the units, the four reason lists); `modules/admin/components/partsAdmin/`. The first article
  group is a setup-checklist item, `parts_article_groups` — a `ChecklistContribution` handed out by
  `parts.public` and registered in `app/checklist_registry.py` (ADR-266); P7 has no item since KAN-1268.
