---
paths:
  - "app/finance/**"
  - "app/platform/organisation/**/number_range*.py"
  - "app/inventory/**/invoicing_gate*.py"
  - "app/sales/consumers.py"
  - "alembic/versions/finance/**"
  - "tests/finance/**"
  - "tests/finance_slice1_checks.py"
  - "tests/architecture/test_finance_*.py"
---
<!-- Maintainer note. ADR-032, ADR-272, ADR-052, ADR-064, ADR-109, the ADR-050 addendum and the WP-9
page of the Build Sequence; D-A-17, D-A-27; ADR-288, ADR-314–316, ADR-326, ADR-331, ADR-335, ADR-336, ADR-339; KAN-1183
(FIN1-01 PR 1), KAN-1219. KAN-615 (2026-11-13) removed restatements of sales.md.
Last verified against main@e3ef324 (2026-12-21); /drift-audit re-checks "not built". -->

# Finance, numbering and invoicing

- **WP-9 — numbering, period lock and invoicing — is not built** (KAN-74 closed Wont Do). Read ADR-032, ADR-272 and the build slice 1
  page (ADR-335, ADR-336) before writing any of it.
- **The ground of Finance (FIN1-01 PR 1, KAN-1183; ADR-288 (1), ADR-336 (17), (24)):** four inner layers, lowest last —
  `api` · `processes` (sub-ledgers and processes) · `engine` (inbox, selection, posting rules) · `ledger` (journal,
  accounts, periods, tax codes) — held by import-linter's `layers` contract (`exhaustive`; `public` is the door, not a
  layer) beside the door contract; its own chain `alembic/versions/finance/` (branch root `4b1f0c2e9a17`, label
  `finance`). **One clock:** Finance reads the time only from `app.finance.ledger.clock` (`now()`, `today()` — the
  Swiss day), which tests set with `set_clock`; `test_finance_clock.py` refuses any other reading of the system or
  database clock under `app/finance` **and `alembic/versions/finance/`** — names resolved through what each file's
  imports bind (aliases, `from app.core import base`, relative imports), a bare SQL clock keyword in any string but a
  docstring (`server_default=sa.text("CURRENT_TIMESTAMP")`), `func.now()` and kin (KAN-1219). **Rulings of KAN-1219
  (technical, ADR-336 (17) notes):** (a) Finance's migrations are files of Finance: a database-clock default
  (`server_default=sa.func.now()` / `now()` / `CURRENT_TIMESTAMP`) is how the database's clock would reach a date of
  the books unseen, so none is written there — a backfill takes a stated literal or a value already in the rows;
  (b) `TimestampMixin`'s `created_at`/`updated_at` (`app/core/base.py`, `utcnow`) may stay on Finance's tables:
  they say when a row was written, record-keeping metadata, **never a date of the books** — no booking, document,
  value, VAT or period date is derived from them, and every such date is its own column set from
  `app.finance.ledger.clock`. **The index of checks** `tests/finance_slice1_checks.py` holds section 8's
  «Checks» column verbatim per ticket; a pull request that proves a check adds its `PROOFS` (or `SCREENSHOTS`) row,
  and a finished ticket joins `BUILT` (`test_finance_slice1_checks.py`).
- **ADR-032 — gapless, immutable document numbering per legal entity per document type**,
  allocated transactionally, never eventually consistent. Issued documents are never modified;
  corrections are credit notes. Closed accounting periods lock against everyone. The archive is
  GeBüV-compliant. **ADR-272 (superseding ADR-037, 2026-12-05) — finance is the full ledger**: every booking generated from an Auftragsart; chart of accounts, journal, VAT return, closing (ADR-282…ADR-290, ADR-292; later ADR-314–316, ADR-326, ADR-331 (screens), ADR-335/336 (build slice 1, the slice page under PRD - Finance) and ADR-339). Not built — read ADR-272 and its follow-ups before writing any of it.
- **Document numbers come from Platform's number ranges** (ADR-109):
  `platform.public.allocate_number(db, dealership_id=, document_type=…, location_id=)` **inside the
  transaction that writes the document** — a row lock on the Betrieb's range, never a commit — so a
  failed write consumes no number; the range freezes at its first number (A-RULE-3). The
  `invoice`, `credit_note` and `dunning` ranges exist and are seeded; nothing draws from them until
  WP-9. ADR-109 rules this shared transaction for number allocation alone.
- **`app/sales/services/numbering.py` is not the WP-9 kernel** — offers and contracts draw from Platform's
  ranges; Sales' old contract counter is only kept in step (ADR-NEW-1335). Do not grow it into the kernel.
- **ADR-052:** invoicing reads Stock's `is_invoiceable` through Sales' replica, never
  synchronously (`sales-contracts.md`); `request_invoice` refuses a car not bought and a legacy contract.
  `inventory/services/invoicing_gate.py::apply_finance_invoice_issued` re-asserts it on
  `finance.invoice.issued` and has no production caller until WP-9.
- When WP-9 issues invoices, the holder transfer on `finance.invoice.issued` goes through
  `app.contact.public.allocate_vehicle_party`, which closes the previous party row (ADR-064). Not
  wired today.
- Number ranges are **gapless per legal entity**, one sequence across all sites, `{location_code}`
  a label only (D-A-17, ADR-032); the **Saldosteuersatz** method is **not in v1** (D-A-27). Read the
  PRD's Number ranges and Master data sections before building either.
