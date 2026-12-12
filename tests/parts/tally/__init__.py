"""The two tallies of Aftersales build slice 2, section 3.11 (KAN-963, ADR-260).

Every piece lies in exactly one place, and the value follows the pieces. The slice proves both
with a second set of books that **the test keeps itself**:

- `pieces.PieceTally` — where every piece lies;
- `average_price.AveragePriceTally` — the average purchase price of every shelf article;
- `money.MoneyTally` — what was bought equals what lies in the places, to the Rappen (KAN-1006,
  ADR-274 (6)); compared with a reader that answers `values` (`purchases.NexotecPurchases`).

Neither is read from Nexotec's movements: a tally that asked the code under test what moved
would repeat the code's own mistake. `runner.run` applies a seeded run of random actions and
compares the tallies with Nexotec's own figures after every one of them.

**How a later ticket extends them** (every later ticket of slice 2):

1. an `Action` per thing a user can do (`runner.Action`): it does the thing in Nexotec — through
   the API or the order's calls in `app.parts.public`, as a user would — and records the same thing in **every** tally it touches (`runner.compare`
   refuses a shelf level the two disagree on);
2. the `Reader` (`runner.Reader`) answers with Nexotec's own figures, taken from its state
   endpoints or `app.parts.public`, keyed by article, location, place **and reference**; never
   from a movement table (`test_tally_reads_no_movements.py` refuses Parts' models and services,
   SQL and table names in this package, and a reader anywhere else);
3. a new way for pieces to enter or leave the house is one more entry in `pieces.DOORS`, with
   the rule of the slice it comes from.
"""
