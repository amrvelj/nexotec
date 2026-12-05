"""Parts' advisory transaction locks, one of each per Betrieb (KAN-963). No-op on SQLite (the
fast lane, ADR-011), which serialises writers itself.

- `lock_master_data`: every write of a unit, an article group or a reason takes it first, and
  so does the copy of the starting set — a name check, a delete's «in use» check and the
  marker's «copied once» cannot race another writer of the same Betrieb. Every write of an
  article takes it too (`articles.py`): its number is free, its group and unit exist, and
  stay, until it commits.
- `lock_supplier_contact`: one per contact, whatever the Betrieb. A write of a supplier's
  parts data takes it before it reads anything, and the consumer `parts.contact_merged`
  takes the duplicate's and the survivor's before it reads a supplier row (the pattern of
  Stock's `supplier_lock.py`, KAN-465): a write that holds it first commits before the
  consumer reads, and the consumer moves or keeps its row; a consumer that holds it first
  ran after the merge committed, so a waiting write for the duplicate reads the contact
  merged and is refused, and a waiting first write for the survivor finds the moved row.
  It comes before every row lock on both sides. Whoever needs several takes them **sorted**
  (`lock_supplier_contacts`): an article save naming two suppliers, and the consumer — the
  duplicate's and the end of the survivor's merge chain, which it reads again once both are
  held; where the end has moved it gives both back and takes the new pair, sorted again
  (`consumers.py`). Two first writes for one contact wait on it too: the second finds the
  first one's row.

**The order, for every writer in Parts:** contact locks (several: sorted) → the Betrieb's
master-data lock → rows: articles' rows (several: in the order of their ids) → an article's
supplier numbers. An article write names its suppliers' contacts up front for that reason;
the consumer, which holds no master-data lock, takes every article it will touch at once
before it folds the first row, and an article's row before it reads the numbers it moves
(`supplier_references.py`; `test_kan963_article_races.py`).

**A supplier's row has no place in that order, because nobody waits for one without holding
its contact's lock.** An article save takes the article's row and then a supplier's
(`ensure_supplier_row`); the consumer takes suppliers' rows and then articles'. The two cannot
meet: whoever waits for a supplier's row holds its contact's lock, and the other waits there,
before any row. One writer locks supplier rows without the contact's lock — the nightly label
refresh (`suppliers.refresh_supplier_labels`): it takes a batch in one statement, `SKIP
LOCKED`, and asks for no other lock before it commits, so it can be waited for and never
waits. A writer that would **wait** for a supplier's row without the contact's lock — the
purchase order (KAN-1006, KAN-967) — breaks this: it takes the contact's lock first, like
everyone, or this module is rewritten with it.
"""

import hashlib
import uuid
from collections.abc import Iterable

from sqlalchemy import text
from sqlalchemy.orm import Session


def _lock(db: Session, name: str) -> None:
    if db.get_bind().dialect.name != "postgresql":
        return
    digest = hashlib.sha256(name.encode()).digest()
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": int.from_bytes(digest[:8], "big", signed=True)})


def lock_master_data(db: Session, dealership_id: uuid.UUID) -> None:
    _lock(db, f"parts.master_data:{dealership_id}")


def lock_supplier_contact(db: Session, contact_id: uuid.UUID) -> None:
    _lock(db, f"parts.supplier_contact:{contact_id}")


def lock_supplier_contacts(db: Session, contact_ids: Iterable[uuid.UUID]) -> None:
    """Several contacts' locks, **sorted** — the one order every writer that needs more than
    one takes them in, so no two of them can wait on each other."""

    for contact_id in sorted(set(contact_ids)):
        lock_supplier_contact(db, contact_id)
