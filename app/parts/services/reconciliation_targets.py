"""What another context's nightly reconciliation checks against Parts' `parts_article` table
(rule 10; ADR-107), built here so the mapped `Article` class never leaves Parts (ADR-162).

Aftersales' order lines name a Parts article by the three-column pattern (KAN-964 PR-4). Its
`reconciliation.py` asks (KAN-1141):

- `article_not_of_dealership` — a NOT EXISTS: the id names no article of the given Betrieb
  (none at all, or another Betrieb's). Parts never deletes an article (inactive or merged, it
  stays), so a finding is a line that was written wrong or a row moved by hand.

Builders only: each reads nothing itself — the reconciliation run executes it. The EXISTS
correlates to `correlate` when it is given. Embedded in a live query it would read across out
of `test_no_cross_context_orm_query.py`'s sight, so it is confined to the reconciliation modules
(`tests/architecture/test_parts_reconciliation_targets_only_in_reconciliation.py`).
"""

from typing import Any

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import DeclarativeBase, InstrumentedAttribute

from app.parts.models.article import Article

_Column = ColumnElement[Any] | InstrumentedAttribute[Any]


def article_not_of_dealership(
    article_id: _Column, tenant_id: _Column, *, correlate: type[DeclarativeBase] | None = None
) -> ColumnElement[bool]:
    """`article_id` is set and names no article of the Betrieb `tenant_id` names."""

    query = select(Article.id).where(Article.id == article_id, Article.tenant_id == tenant_id)
    if correlate is not None:
        query = query.correlate(correlate)
    return article_id.is_not(None) & ~query.exists()
