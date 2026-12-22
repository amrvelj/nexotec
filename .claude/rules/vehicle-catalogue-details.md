---
paths:
  - "app/vehicle/services/catalogue_details.py"
  - "app/vehicle/services/catalogue_sync.py"
  - "app/vehicle/models/catalogue_mirror.py"
  - "app/vehicle/services/energy_rating.py"
  - "app/integration/adapters/auto_i_dat_ident.py"
  - "app/integration/adapters/identapi_parse.py"
  - "tests/vehicle/test_catalogue_details*.py"
  - "tests/vehicle/test_kan917_*.py"
  - "tests/vehicle/test_kan977_*.py"
  - "frontend/apps/dms/src/modules/vehicle/components/configurator/detailState.ts"
  - "frontend/apps/dms/src/modules/vehicle/components/configurator/*Detail*"
---
<!-- Maintainer note. KAN-917 (the catalogue details), KAN-977, KAN-982, KAN-1013, KAN-1030; ADR-042, ADR-072, ADR-123,
ADR-141, ADR-142, ADR-251. Given its note by KAN-1044 (drift audit 2026-12-07).
Last verified against main@e3ef324 (2026-12-21). -->

# Catalogue details: what a Betrieb loads when a car is opened

The master data and codes: `vehicle-catalogue.md`; browse: `vehicle-catalogue-browse.md`.

## Details load once per Betrieb when the car is opened (ADR-123)
- `services/catalogue_details.py`: the specification read asks the Betrieb's provider for every
  detail it has not stored — colours (with the variant), options, tyres, images, energy label — each
  its own `call_capability` block, savepoint **and commit**, each ending in a `VariantDetailState`:
  `present` (also an empty answer) · `not_in_contract` (403, or the option recorded as not granted:
  nothing sent; re-asked once it goes; on screen a provider 403 (`ProviderNotEntitledError`) reads «Abfrage vom
  Anbieter abgelehnt», a recorded refusal «Nicht in Ihrem Vertrag», KAN-933) · `unavailable` (re-asked next open) · no row = never
  asked. A failure spares the car and other details. Tyres and energy label need a Typenschein
  (the colour request may link one first); else nothing is sent or stored (ADR-251), and the read
  says why: `notLoaded` with the note `type_approval_required`, derived on read, never stored —
  «Kein Typenschein» on screen, not «Noch nicht geladen» (KAN-982). A Betrieb with no enabled
  vehicle-data connection gets **one** page-level notice instead (KAN-1030, Anto option B; replaced
  KAN-1013's per-detail line): the read's `hasProviderConnection` false, every detail a plain
  `notLoaded` with no note, and the configurator's banner «Kein auto-i-dat-Zugang — Katalogdaten
  werden für diesen Betrieb nicht geladen; Einrichtung unter Integrationen» («Integrationen» a link
  only for `useMayAdministerBetrieb`) quiets every `DetailStateNotice`. The note
  `provider_connection_required` lives on only as «Energieetikette abrufen»'s `notAskedReason`.
- An advisory lock on (Betrieb, variant), per detail on the request's own connection, serialises two
  opens of the same car; the load holds no other connection; a shared-row unique violation is never
  a 500 (the loser re-reads the winner's row).
- **No automatic refresh of any kind**: «Neu laden» (`POST …/details/reload`, dealer manager or
  staff, audited) is the one refresh of every detail; «Energieetikette abrufen» (`POST
  …/details/energy-label/reload`, same gate, audited `reload_energy_label`; KAN-927, Anto D4 = A: the
  identAPI's label is the Energieetikette, FR-I-18) asks the energy label alone (`load_on_open(only=…)`), never the colour request that may link a Typenschein; it answers `EnergyLabelFetchRead` (`asked`, `notAskedReason`, the state, the current Swiss year and its class from any source, or none) and asks nothing, records nothing, without a connection, a provider key or a Typenschein. The spec query neither refetches on focus nor retries.
- The energy label is stored once for every Betrieb as that year's `ModelVariantEnergyRating`
  (`source = auto_i_dat`), filling an absence only, never over a held row (a BFE row included), and
  only when every gearbox row agrees on the class (ADR-042). A later BFE import rewrites
  value and source. **Each gearbox's own label is stored beside it** (KAN-597; Anto, option A;
  ADR-142): `vehicle_model_variant_energy_label`, one global row per (variant, year, gearbox) with
  its class and the provider's https PDF link (`label_url`), fill-if-absent, stored even for a year
  whose gearboxes disagree; `ConfigurationRead.energyLabels` carries the car's year to the seller
  (the configuration summary, wherever a host shows it), printed on no contact document.
- **Tyre rows are one per approved wheel** (KAN-596, ADR-141): key (Betrieb, variant, axle code,
  season code, size, rims), with the rim as delivered (`rims`, `rim_width`, `rim_size`,
  `rim_offset`) and `is_standard`; rows differing by gearbox alone are one row.
  `ConfigurationRead.catalogueTyreSpecs` reads the configuration's own Betrieb's rows.
- Options carry the manufacturer code beside auto-i's key; relations (`contains`, `excludes` and the rest of
  `option_relation_type`, e.g. `price_in_combination_with`, `becomes_standard_with`) are stored and shown, **never
  enforced** (ADR-072); a directed relation reads on its target's row with the source as subject, «A kostet mit
  dieser Option CHF 400» (KAN-983, Anto option 1). The colour's
  name is shown as delivered; its type is the advisor's pick from the `colour_type` /
  `interior_colour_type` lists. A failure's class name never reaches the screen
  (`DetailStateNotice`); a detail the provider refused (400/422 — `present`, note
  `ProviderRequestError`) reads as one translated line, «auto-i-dat hat die Anfrage abgelehnt;
  «Neu laden» fragt erneut», on the options, colours, tyre, images and summary notices, never as a
  clean empty load (Anto, 2026-11-11, KAN-598 option A). A colour answer with rows, none of them
  the FzKey asked (matched as a number, either spelling), is `present` with
  `ProviderAnswerOutOfScopeError` — never «variant unknown», which only a 404 is
  (KAN-917). A 200 with no row is `present` with `ProviderAnswerEmptyError`, «auto-i-dat hat zu
  dieser Variante keine Farben geliefert; «Neu laden» fragt erneut», its log naming the answer's
  members and `meta`'s counts, never a value (KAN-977); `ad364485f17b` deleted the colour states an
  empty answer had stored as «variant unknown», so each such car asks once more (as `e366d7069e30`).
