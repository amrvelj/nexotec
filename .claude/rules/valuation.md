---
paths:
  - "app/valuation/**"
  - "alembic/versions/valuation/**"
  - "tests/valuation/test_valuation*.py"
  - "tests/cross_context/test_backfill_valuation_contract_carry.py"
  - "tests/valuation_carry_support.py"
  - "scripts/backfill_valuation_contract_carry.py"
  - "frontend/apps/dms/src/**/*aluation*"
  - "frontend/apps/dms/src/modules/valuation/**"
  - "frontend/packages/ui-kit/src/components/Valuation*Badge.tsx"
  - "tests/valuation/test_kan*.py"
  - "frontend/apps/dms/src/modules/admin/components/listSection/**"
---
<!-- Maintainer note. PRD-Vehicles (FR-V-09, FR-V-17); ADR-029, ADR-048 as amended, ADR-066, ADR-070, ADR-270.
KAN-615 (2026-11-13) cut it to the invariants; what the confirmation, Sales and Stock do with a
valuation is valuation-trade-in.md and valuation-trade-in-contract.md. Last verified against main@e3ef324 (2026-12-21). -->

# Valuations

- **`valuation` is its own bounded context** — "a dated commercial opinion, not a vehicle fact";
  the PRD's audit and retention rules for it are not implemented yet. Not under `vehicle` or
  `sales`.
- **Single writer.** Sales' `trade_in_valuation_id` and Stock's `valuation_ref_*` are read-only
  references to the same record.
- **Tenant-private even within a group** (ADR-029): a sister dealership never sees another's.
- **A standalone application**: creatable with no contact, no offer and no vehicle in the
  register; it carries a **validity period** (1 to 365 whole days, 30 unless said: `MIN_`/`MAX_VALIDITY_DAYS`, KAN-1652). Licensed with `sales` (router-level gate, 404), then the Betrieb's
  read setting for Bewertungen (`require_module_read(ReadModule.VALUATIONS)`, 403 for a role it
  closes; ADR-348); a role reading Bewertungen, Lager and Verkauf all «ohne Preise» gets the valuation's
  figures as null (one of them with prices shows them: the looser setting decides) (`VALUATION_FIGURE`; ADR-370, `platform-read-access.md`).
- The configuration label is a three-column copy refreshed nightly by `valuation.configuration_labels`
  (`services/configuration_label.py`), the Betrieb's own valuations only, no version bump (ADR-304).
- **A vehicle carries a LIST of valuations** (ADR-048 as amended, ADR-066): the newest is current;
  older ones stay readable and are never edited or deleted (only `used_at` changes, and a contact
  is set once on a valuation naming none: by «Kontakt zuordnen» while unused and no open contract carries it, or by the signing,
  which hands the contract's buyer over — KAN-928, `valuation-trade-in-contract.md`). «Neu
  bewerten» creates a new row whose `supersedesValuationId` names the old one (no read marks the
  old one superseded yet). A manual figure is **marked manual everywhere it renders**. Stock reads a car's
  list through `valuation.public.list_valuations_for_car`, one hop down (ADR-270).
- **A valuation follows a contact merge** (KAN-945): `valuation.contact_merged` moves every
  valuation naming the duplicate to the end of the survivor's merge chain, with its label and
  `contact_label_refreshed_at` (audited `valuation_contact_merged`; figures, status and carry rows
  untouched). «Kontakt zuordnen» and the consumer serialise on valuation's advisory lock
  `valuation.contact:<id>` (`services/contact_merge.py`); reconciliation reports a valuation still
  naming a contact merged longer ago than outbox lag.
- **Status `draft → valid → expired`** (plus `used`) is **derived on read** from `is_draft`,
  `valid_until` and `used_at` — never stored, never repaired by a nightly job.
- **A valuation names its car** (Anto, KAN-574): a VIN (or a pre-1981 chassis number), a make and
  a model — each defaulted from the configuration when one is sent (a field sent wins, ADR-070),
  typed otherwise — else 422 `valuation_names_no_car`; rows written before keep what they had.
  A VIN typed beside a configuration without one is stored on the valuation; the configuration
  stays without it (KAN-449 option A, kept by Anto on KAN-574, 2026-11-11).
- **ADR-070** — a configuration never writes vehicle-mdm; created **with** one (`record` mode
  only), a valuation defaults its vehicle fields from it, references only the record the
  configuration already links and creates none; `valuation.created` carries `configurationId`, so
  Vehicle keeps it. **Its VIN is the configuration's** (Anto, KAN-449): a different `vin` beside a
  configuration that names a car is 422 `vin_differs_from_configuration` (compared normalised);
  the dialog shows it read-only. A configuration with no VIN links no car, so a VIN typed beside
  it links none. **No valuation and no trade-in creates a vehicle-mdm record**: created without a
  configuration, the valuation stores the VIN and only *links* the record vehicle-mdm holds
  (`vehicle.public.match_vehicle`, a read). A pre-1981 chassis number never finds or links one.
- **The auto-i-dat figure is fetched, never typed** (Anto, KAN-552: «Wert auto-i-dat» is the
  Eintauschpreis, Einkaufs- and Verkaufspreis beside it; valuation calls are not rationed). «Bewertung
  von auto-i-dat holen» shows only for a configuration with a catalogue variant and the strict
  `valuation` capability (the probed `bewertung` row; never probed is not granted). It reads the car
  through `vehicle.public.get_provider_valuation_input`, asks `vehiclevaluation` then
  `residualvalue_table` under one correlation id, and stores a `ValuationProviderQuote`
  (tenant-private, written once). The valuation's `source` is **derived**: `auto_i_dat` with the
  quote's trade-in price when no other figure is sent, `manual` for the advisor's own figure with
  the quote beside it; a typed `auto_i_dat` without a quote, a quote of another configuration, or
  of another first registration or mileage is refused. Provider refusals are delivered as the
  provider worded them (ADR-044); 409 `not_entitled` = nothing sent (no granted `bewertung` row), 409
  `provider_refused` = its own 403 (KAN-933). Nothing asks the provider on opening a valuation. **Not
  verified against a real answer:** whether `vehicleExchangePrice` already includes the km
  correction (mock and fake transport only).
- **Provider quotes: no maximum age; unused ones go after ten years** (Anto, KAN-599 A): a quote a
  valuation references stays with it; an unreferenced one is deleted 10 years after `fetchedAt` by the
  daily `valuation.provider_quotes.purge_unused`, one audit row each (`provider_quote_retention.py`).
- **«Als verwendet markieren»** (`mark_used_by_hand`) repairs a missed stamp: only when a signed
  contract of the same dealership (cancelled included) carries the valuation, **whatever its
  status, expired included**; else `no_signed_contract`. `mark_used` is the one place that sets
  `used_at`, `revert_use` the one that clears it.
- **«Verwendung aufheben»** (Anto, KAN-253 option C; If-Match, a mandatory reason) clears a stamp
  no signed contract of the dealership stands behind. **The dealer manager only** (matrix row
  «Valuation use correction», `valuation_use_reversal`). Refused while a signed contract carries
  it (cancelled included), when it is not stamped, for a stamp younger than the nightly check's
  one-hour grace (a confirmation stamps before it signs), and **while a pending contract of the
  dealership carries it** (Anto, KAN-520: its confirmation would find the stamp set and sign over
  a cleared one) — one read of the carry rows, pending before its contract commits
  (`tests/valuation/test_valuation_revert_use.py`). Audited and published as
  `valuation.valuation.use_reverted`, like the compensation.
- **The valuation screens:** «Neu bewerten» is the detail's primary; the alternative, also in the
  grid's row menu (`valuationRowMenu.tsx`, ADR-061), is «Offerte aus dieser Bewertung erstellen»
  (Anto, KAN-569): a draft offer with the valuation's contact (none otherwise) and the valuation
  as trade-in, then the workspace — a draft valuation allowed; an expired or used one, or one
  naming no car, or a chassis number without its configuration, disabled with the reason; hidden without the `sales_offers` write; a refused
  later step keeps the screen, names the offer made, and a retry continues it.
  «Kontakt zuordnen» (overflow and row menu; If-Match, audited) gives a walk-in's valuation its contact —
  409 `valuation_has_contact` / `valuation_used` / `open_contract_carries_it` (an open contract brings its
  buyer at signing — Anto, option 1; the read's `hasPendingContract` disables it first), do-not-contact
  and merged refused as on the offer — and at creation, by the same function (`services/valuation.py::attachable_contact`,
  under the contact's lock; KAN-1557), said at the create dialog's contact.
  `ValuationCreateDialog` marks VIN, make and model required; its submit is never held back — it says
  what is missing and sends nothing (KAN-847). Its «Marke» is the vehicle module's `BrandField` (`vehicle-catalogue-browse.md`).
- **The Betrieb's own list «Abzüge»** (KAN-1435; FR-V-19, FR-A-67, ADR-409 (3)): `valuation_deduction_preset`, name, an
  optional amount, an order without holes; Nexotec ships no row. A valuation stores a copy of name and amount, never a
  reference: changing the list changes no valuation. One service (`services/deduction_presets.py`), two doors: the token's
  Betrieb (`/valuations/deduction-presets`, for whoever values a car) and Verwaltung's by the Betrieb's id
  (`api/deduction_presets_admin.py`, `platform-commissioning.md`). Read by who reads valuations, written by the
  Betriebs-Admin and staff (`valuation_deduction_presets`). No screen of a valuation offers the list yet (KAN-1553).
- **«Wert nach Abzügen»**, never «Nettowert» (Anto, KAN-948; `valueAfterDeductions.ts`): the detail's card always reads
  Rohwert, each deduction (none: «Abzüge keine»), the value after deductions, the offer; the dialog shows it above the
  offer and never copies it there. No figure (a lone «-» is none): «—», and the hint naming it is left out.
