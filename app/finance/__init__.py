"""Finance — the books (ADR-272): the ledger, the engine that books every fact by its
Auftragsart, the sub-ledgers and processes, and their API. One of the thirteen bounded
contexts (CLAUDE.md), the one above `sales` and `aftersales`.

Four inner layers, lowest first, held by an import-linter `layers` contract (ADR-288 (1);
FIN1-01, KAN-1183):

- `ledger` — the ledger core: journal, accounts, periods, tax codes, and the one clock
  (`ledger.clock`, ADR-336 (17)). Only the ledger core writes the journal tables.
- `engine` — the inbox, the selection and the posting rules.
- `processes` — the sub-ledgers and processes: receivables and dunning, payables, bank and
  cash, assets, valuation, the VAT return, closing.
- `api` — the HTTP routes.

Another context reaches Finance only through `app.finance.public`.
"""
