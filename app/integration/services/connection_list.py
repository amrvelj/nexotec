"""The connection list (WP-6 PR-1; KAN-1239): filters, the search, the sort
and keyset paging of `GET /v1/integrations/connections`. Kept beside
`connections.py` (which holds the writes) so that file stays under the
source-size ratchet.

The search (`q`, KAN-1239) is a case-insensitive substring of the
connection's name, its provider's code or name, or the copy of its Betrieb's
name (`tenant_label`, rule 2) — LIKE wildcards in the term are matched
literally. A blank term filters nothing. It narrows the count and the pages
alike, so it combines with every sort and the cursor.
"""

import uuid

from sqlalchemy import ColumnElement, exists, or_, select
from sqlalchemy.orm import Session, aliased

from app.core.config import get_settings
from app.core.pagination import SortPageParams, count_capped, paginate_query_sorted
from app.core.sorting import build_page_for_sort
from app.integration.models.connection import ConnectionStatus, IntegrationConnection
from app.integration.models.provider import IntegrationProvider
from app.integration.services.demo_providers import connection_shown_to_dealers


def search_clause(term: str) -> ColumnElement[bool]:
    """Rows whose name, provider (code or name) or Betrieb label contains `term`."""

    provider = aliased(IntegrationProvider)
    provider_matches = exists().where(
        provider.id == IntegrationConnection.provider_id,
        or_(provider.provider_code.icontains(term, autoescape=True), provider.display_name.icontains(term, autoescape=True)),
    )
    return or_(
        IntegrationConnection.display_name.icontains(term, autoescape=True),
        IntegrationConnection.tenant_label.icontains(term, autoescape=True),
        provider_matches,
    )


def list_connections(
    db: Session,
    *,
    tenant_id: uuid.UUID | None,
    for_dealer: bool,
    provider_code: str | None,
    category: str | None,
    status: ConnectionStatus | None,
    params: SortPageParams,
    q: str | None = None,
) -> tuple[list[IntegrationConnection], str | None, int, bool]:
    stmt = select(IntegrationConnection)
    if tenant_id is not None:
        stmt = stmt.where(IntegrationConnection.tenant_id == tenant_id)
    if for_dealer:  # KAN-1637; staff filtering by a Betrieb see every connection of it
        stmt = stmt.where(connection_shown_to_dealers())
    if provider_code is not None or category is not None:
        stmt = stmt.join(IntegrationProvider, IntegrationProvider.id == IntegrationConnection.provider_id)
        if provider_code is not None:
            stmt = stmt.where(IntegrationProvider.provider_code == provider_code)
        if category is not None:
            stmt = stmt.where(IntegrationProvider.category == category)
    if status is not None:
        stmt = stmt.where(IntegrationConnection.status == status)
    if q is not None and (term := q.strip()):
        stmt = stmt.where(search_clause(term))

    total, total_is_estimate = count_capped(db, stmt, threshold=get_settings().count_exact_threshold)
    stmt = paginate_query_sorted(stmt, model=IntegrationConnection, params=params)
    rows = list(db.scalars(stmt).all())
    items, next_cursor = build_page_for_sort(rows, params)
    return items, next_cursor, total, total_is_estimate
