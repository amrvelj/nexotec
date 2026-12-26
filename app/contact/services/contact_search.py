"""The contact list and the duplicate-check typeahead (split from contact.py,
KAN-617): search predicates, the list's filters and its contact-map batch.
"""

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import ColumnElement, and_, case, false, func, or_, select, tuple_
from sqlalchemy.orm import Session, aliased, load_only, with_expression
from sqlalchemy.sql.base import ExecutableOption

from app.contact.models.contact import (
    AddressType,
    Contact,
    ContactAddress,
    ContactEmail,
    ContactGroupAssignment,
    ContactLifecycleStatus,
    ContactPhone,
    ContactRole,
    ContactType,
    Language,
)
from app.contact.schemas.contact import (
    CalendarPeriod,
)
from app.contact.services.contact_common import _DUPLICATE_CHECK_LIMIT, _MIN_PHONE_SEARCH_DIGITS, logger
from app.contact.services.contact_grid import names_merged
from app.contact.services.roles import CUSTOMER_LIFECYCLE_STATUSES, holds_role
from app.core.blind_index import uid_search_keys
from app.core.config import get_settings
from app.core.list_query import ListQuery, filter_clauses
from app.core.pagination import SortPageParams, count_capped, paginate_query_sorted
from app.core.relative_dates import start_of_current_period, start_of_day_days_ago
from app.core.sorting import SortField, build_page_for_sort, decode_cursor_for_sort, sort_field_nullable
from app.core.text_collation import sort_by_text
from app.core.validators import normalise_phone


def _search_predicate(group_id: uuid.UUID, q: str):
    """The FR-01 "one search box" predicate, shared by list and duplicate
    check; the list adds the town (`_town_predicate`, KAN-1676). Group-wide since WP-3 PR-2 (ADR-014) — search operates across
    every dealership in the group, not just one.

    Covers company_name and contact_number, which the pre-Phase-B version
    did not: a business contact could not be found by its own name, and no
    search reached the number staff actually quote (D-06). Phone matching
    goes through the normalised column so '079 123 45 67' finds a number
    stored as '+41791234567'. A whole UID finds its business contact through
    the blind index (KAN-819). A person is found by the whole name too, in
    either order, with or without a comma (KAN-1332): «Regula Ärni» is in
    neither name column alone.
    """

    pattern = f"%{q}%"
    conditions: list[ColumnElement[bool]] = [
        Contact.first_name.ilike(pattern),
        Contact.last_name.ilike(pattern),
        Contact.company_name.ilike(pattern),
        Contact.contact_number.ilike(pattern),
        Contact.id.in_(
            select(ContactEmail.contact_id).where(
                ContactEmail.group_id == group_id,
                ContactEmail.email_address.ilike(pattern),
            )
        ),
    ]
    name_words = q.replace(",", " ").split()
    if len(name_words) > 1:
        whole_name = " ".join(name_words)
        conditions += [
            (Contact.first_name + " " + Contact.last_name).icontains(whole_name, autoescape=True),
            (Contact.last_name + " " + Contact.first_name).icontains(whole_name, autoescape=True),
        ]
    # KAN-819: a whole UID in any common spelling (CHE-123.456.789,
    # CHE123456789, with or without MWST/TVA/IVA) finds the business contact
    # holding it — one indexed equality on the keyed blind index, since
    # `tax_id` itself is encrypted. A part of a UID finds nothing by it.
    # During a key rotation a stored key may still be the previous key's
    # (KAN-828): both are asked for.
    uid_keys = uid_search_keys(q)
    if uid_keys:
        conditions.append(Contact.tax_id_search_key.in_(uid_keys))
    phone_digits = normalise_phone(q)
    if len(phone_digits) >= _MIN_PHONE_SEARCH_DIGITS:
        conditions.append(
            Contact.id.in_(
                select(ContactPhone.contact_id).where(
                    ContactPhone.group_id == group_id,
                    ContactPhone.phone_normalised.like(f"%{phone_digits}%"),
                )
            )
        )
    return or_(*conditions)


# The most words a typed town is read as («La Tour de Peilz»): bounds the split points of a long search.
_MAX_TOWN_WORDS = 4


def _without_commas(value: Any) -> Any:
    """A stored text as `_town_predicate` reads the typed one: each comma a space, «Müller, Söhne» «Müller Söhne»."""
    return func.replace(func.replace(value, ",", " "), "  ", " ")


def _shown_domicile() -> ColumnElement[bool]:
    """Whether this `ContactAddress` is the one the column «Ort» shows. The rule of `grid_address_locality`
    (`models/contact.py`) asked of an address, not of a contact: usable, and no usable one comes before it.
    Postgres answers it in one pass; the column would be worked out once for each resident of the town."""
    other = aliased(ContactAddress)
    usable = [
        (row.address_type == AddressType.DOMICILE) & row.valid_to.is_(None) & row.do_not_use.is_(False)
        for row in (ContactAddress, other)
    ]
    comes_before = or_(
        and_(other.is_primary, ~ContactAddress.is_primary),
        and_(
            other.is_primary == ContactAddress.is_primary,
            tuple_(other.created_at, other.id) < tuple_(ContactAddress.created_at, ContactAddress.id),
        ),
    )
    earlier = select(other.id).where(other.contact_id == ContactAddress.contact_id, usable[1], comes_before)
    return and_(usable[0], ~earlier.correlate(ContactAddress).exists())


def _town_predicate(group_id: uuid.UUID, q: str) -> ColumnElement[bool]:
    """KAN-1676: a contact by its town, and by name and town together in either
    order. The list's alone: the duplicate check would report everybody from
    one town.

    The town is what the column «Ort» shows, `grid_address_locality`: the
    usable domicile address (ADR-067), never the frozen mirror on `contact`.
    A name or a town may have several words, so each split point is tried,
    with one part against the names and the other against the town.

    One subquery that does not depend on the outer row: asked of every
    contact, the column made the search three to seven times slower at
    200'000 contacts.
    """

    words = q.replace(",", " ").split()
    if not words:
        return false()
    town = _without_commas(ContactAddress.address_locality)
    company = _without_commas(Contact.company_name)
    # «Hans Meier Hans» holds the first name, the last name and the whole name in either order.
    person = _without_commas(func.concat_ws(" ", Contact.first_name, Contact.last_name, Contact.first_name))

    def _name_and_town(name_words: list[str], town_words: list[str]) -> ColumnElement[bool]:
        name = " ".join(name_words)
        return and_(
            town.icontains(" ".join(town_words), autoescape=True),
            or_(person.icontains(name, autoescape=True), company.icontains(name, autoescape=True)),
        )

    matches: list[ColumnElement[bool]] = [town.icontains(" ".join(words), autoescape=True)]
    for size in range(1, min(len(words) - 1, _MAX_TOWN_WORDS) + 1):
        matches += [_name_and_town(words[:-size], words[-size:]), _name_and_town(words[size:], words[:size])]
    found = (
        select(Contact.id)
        .join(ContactAddress, ContactAddress.contact_id == Contact.id)
        .where(
            ContactAddress.group_id == group_id,
            # Implied by `matches`: it spares most addresses the trial of every split point.
            or_(*(ContactAddress.address_locality.icontains(word, autoescape=True) for word in {words[0], words[-1]})),
            or_(*matches),
            _shown_domicile(),
        )
        .correlate(None)
    )
    return Contact.id.in_(found)


def _start_of_day_days_ago(days: int, now: dt.datetime | None = None) -> dt.datetime:
    """KAN-474's boundary, now `app.core.relative_dates` (KAN-461)."""
    return start_of_day_days_ago(days, now)


def _start_of_current_period(period: CalendarPeriod, now: dt.datetime | None = None) -> dt.datetime:
    """The grid's «heute», «diese Woche», «dieser Monat», «dieses Jahr» (U-09,
    KAN-474), resolved by `app.core.relative_dates` (KAN-461)."""
    return start_of_current_period(period.value, now)


def _carries_contact_group(group_id: uuid.UUID, value_code: str):
    return (
        select(ContactGroupAssignment.id)
        .where(
            ContactGroupAssignment.contact_id == Contact.id,
            ContactGroupAssignment.group_id == group_id,
            ContactGroupAssignment.value_code == value_code,
        )
        .exists()
    )


def list_contacts(
    db: Session,
    *,
    group_id: uuid.UUID,
    q: str | None,
    lifecycle_status: ContactLifecycleStatus | None,
    contact_type: ContactType | None = None,
    language: Language | None = None,
    canton: str | None = None,
    updated_since,
    query: ListQuery,
    include_merged: bool = False,
    advisor_user_id: uuid.UUID | None = None,
    unassigned: bool = False,
    updated_more_than_days_ago: int | None = None,
    updated_in_last_days: int | None = None,
    updated_since_start_of: CalendarPeriod | None = None,
    lifecycle_status_not: ContactLifecycleStatus | None = None,
    contact_type_not: ContactType | None = None,
    language_not: Language | None = None,
    canton_not: str | None = None,
    advisor_user_id_not: uuid.UUID | None = None,
    assigned: bool = False,
    contact_group: str | None = None,
    contact_group_not: str | None = None,
    role: ContactRole | None = None,
    role_not: ContactRole | None = None,
    town_hits_last: bool = False,
) -> tuple[list[Contact], str | None, int, bool]:
    """`advisor_user_id` narrows to one advisor's contacts; `unassigned` to
    those with none — the queue FR-A-37 names, which a leaver's hand-over
    to nobody fills (KAN-200). Both together is an empty page.

    `updated_more_than_days_ago=N` keeps contacts last changed before the
    start of the calendar day N days ago in the session time zone — the
    grid's relative «more than N days ago», resolved here against the
    server's clock (U-09, KAN-458). `updated_in_last_days=N` keeps the
    complement — changed since that same midnight — so the two partition the
    list; `updated_since_start_of` keeps those changed since the current
    day, week, month or year began there (KAN-474). `updated_since` stays the
    absolute lower bound for incremental sync.

    The `…_not` parameters are the grid's «ist nicht» (KAN-476): a contact
    with no value for the field (no language, no primary domicile canton,
    no advisor) is kept, since it is not that value; `assigned` keeps those
    with an advisor. A merged contact stays hidden as without them.

    `contact_group` keeps the contacts carrying that group (KAN-466);
    `contact_group_not` those that do not — a contact with no group at all
    included.

    `role` keeps the contacts holding that role today, `role_not` those
    that do not (KAN-464). Prospect / active / inactive and the advisor are
    the customer role's (Q1, `services/roles.py`): those lifecycle filters
    and the unassigned queue match only contacts holding it, and their «ist
    nicht» keeps a contact without it, which has no such value (ADR-102).

    KAN-461 PR-2: `query` carries the grid's predicates and sort over the
    column registry (`services/contact_grid.py`), ANDed with the parameters
    above, which keep working unchanged for one release (Anto, 2026-11-20).
    A merged contact stays hidden unless `include_merged`, the legacy
    `lifecycle_status`, or a `lifecycleStatus` predicate names merged.

    `town_hits_last` (KAN-1676; the request named no sort) puts the hits by
    town after all others: ⌘K and the pickers show the first 5 to 10 only, and
    the people of Frick would push a Mr Frick out."""

    scope = Contact.group_id == group_id
    stmt = select(Contact).where(scope, *filter_clauses(query.filters))
    if advisor_user_id is not None:
        stmt = stmt.where(Contact.advisor_id == advisor_user_id)
    if unassigned:
        # FR-A-37's queue is the contacts nobody advises; a supplier has no advisor to give.
        stmt = stmt.where(Contact.advisor_id.is_(None), holds_role(ContactRole.CUSTOMER))
    sort_fields = query.sort_fields
    loaded: list[ExecutableOption] = []
    if q:
        without_town = _search_predicate(group_id, q)
        stmt = stmt.where(or_(without_town, _town_predicate(group_id, q)))
        if town_hits_last:
            rank = case((without_town, 0), else_=1).label("grid_search_rank")
            sort_fields = [SortField(api_name="searchRank", column=rank, direction="asc", nullable=False), *sort_fields]
            # Carried in the row, so the next cursor holds the value the row was ordered by.
            loaded = [with_expression(Contact.grid_search_rank, rank)]
    if lifecycle_status is not None:
        stmt = stmt.where(Contact.lifecycle_status == lifecycle_status)
        if lifecycle_status in CUSTOMER_LIFECYCLE_STATUSES:
            stmt = stmt.where(holds_role(ContactRole.CUSTOMER))
    elif not include_merged and not names_merged(query.filters):
        # A merged record is a tombstone pointing at its survivor. Showing it
        # in normal search results is how staff end up re-opening the record
        # they just merged away, so it is hidden unless explicitly asked for
        # (or explicitly filtered to, via lifecycle_status=merged).
        stmt = stmt.where(Contact.lifecycle_status != ContactLifecycleStatus.MERGED)
    if contact_type is not None:
        stmt = stmt.where(Contact.contact_type == contact_type)
    if language is not None:
        stmt = stmt.where(Contact.language == language)
    if canton is not None:
        # ADR-067 (WP-3 PR-5): canton is a fact of the primary domicile
        # ContactAddress row now, not the (frozen, read-only-mirror)
        # Contact.address_canton flat column. NOTE: this predicate is a
        # raw is_primary match — it deliberately does NOT apply the
        # `_is_usable_row` filter or the oldest-usable fallback that the
        # `address` projection (and `has_usable_domicile_address`) use, so
        # it can diverge for legacy / bulk-imported rows. Aligning it needs
        # the fallback replicated SQL-side — tracked as its own ticket.
        stmt = stmt.where(
            Contact.id.in_(
                select(ContactAddress.contact_id).where(
                    ContactAddress.group_id == group_id,
                    ContactAddress.address_type == AddressType.DOMICILE,
                    ContactAddress.is_primary.is_(True),
                    ContactAddress.address_canton == canton,
                )
            )
        )
    if lifecycle_status_not is not None:
        if lifecycle_status_not in CUSTOMER_LIFECYCLE_STATUSES:
            stmt = stmt.where(
                or_(Contact.lifecycle_status != lifecycle_status_not, ~holds_role(ContactRole.CUSTOMER))
            )
        else:
            stmt = stmt.where(Contact.lifecycle_status != lifecycle_status_not)
    if role is not None:
        stmt = stmt.where(holds_role(role))
    if role_not is not None:
        stmt = stmt.where(~holds_role(role_not))
    if contact_type_not is not None:
        stmt = stmt.where(Contact.contact_type != contact_type_not)
    if language_not is not None:
        stmt = stmt.where(Contact.language.is_distinct_from(language_not))
    if canton_not is not None:
        # The same raw is_primary domicile match as `canton` above, negated.
        stmt = stmt.where(
            Contact.id.not_in(
                select(ContactAddress.contact_id).where(
                    ContactAddress.group_id == group_id,
                    ContactAddress.address_type == AddressType.DOMICILE,
                    ContactAddress.is_primary.is_(True),
                    ContactAddress.address_canton == canton_not,
                )
            )
        )
    if advisor_user_id_not is not None:
        stmt = stmt.where(Contact.advisor_id.is_distinct_from(advisor_user_id_not))
    if assigned:
        stmt = stmt.where(Contact.advisor_id.is_not(None))
    if contact_group is not None:
        stmt = stmt.where(_carries_contact_group(group_id, contact_group))
    if contact_group_not is not None:
        stmt = stmt.where(~_carries_contact_group(group_id, contact_group_not))
    if updated_since is not None:
        stmt = stmt.where(Contact.updated_at >= updated_since)
    if updated_more_than_days_ago is not None:
        stmt = stmt.where(Contact.updated_at < _start_of_day_days_ago(updated_more_than_days_ago))
    if updated_in_last_days is not None:
        stmt = stmt.where(Contact.updated_at >= _start_of_day_days_ago(updated_in_last_days))
    if updated_since_start_of is not None:
        stmt = stmt.where(Contact.updated_at >= _start_of_current_period(updated_since_start_of))
    # Counted before pagination is applied (no ORDER BY/LIMIT/cursor yet) —
    # see count_capped for why this can never turn into a full table scan.
    total, total_is_estimate = count_capped(db, stmt, threshold=get_settings().count_exact_threshold)
    params = SortPageParams(
        limit=query.limit, cursor=decode_cursor_for_sort(query.cursor, sort_fields), sort_fields=sort_fields
    )
    stmt = paginate_query_sorted(stmt, model=Contact, params=params)
    try:
        rows = list(db.scalars(stmt.options(*loaded)).all())
    except LookupError:
        # A stored column value that no longer matches any current Python
        # enum member (KAN-60: a legacy preferred_channel value a rename
        # migration missed) fails during SQLAlchemy's bulk row hydration —
        # before any per-row Python code runs, so a normal try/except around
        # row-by-row processing can't isolate it; ALL rows in the page fail
        # together, not just the offending one. Recover by fetching just
        # this page's ids (a bare uuid column, which can never fail to
        # decode) and re-hydrating each contact individually, skipping —
        # and logging — whichever single row still doesn't decode. One
        # corrupt contact must never be able to take the whole list down
        # for every other contact at the same dealer.
        db.rollback()
        id_stmt = stmt.with_only_columns(Contact.id)
        ids = list(db.scalars(id_stmt).all())
        rows = []
        for contact_id in ids:
            try:
                contact = db.scalar(select(Contact).options(*loaded).where(Contact.id == contact_id))
            except LookupError:
                db.rollback()
                logger.error(
                    "contact %s has a column value that no longer decodes against its enum — "
                    "omitted from this list page rather than failing the whole request",
                    contact_id,
                )
                continue
            if contact is not None:
                rows.append(contact)
    items, next_cursor = build_page_for_sort(rows, params)
    return items, next_cursor, total, total_is_estimate


def businesses_holding_role(
    db: Session, *, group_id: uuid.UUID, role: ContactRole, limit: int, cursor: str | None
) -> tuple[list[Contact], str | None, int, bool]:
    """A page of the business contacts of the caller's own group that hold `role` today, by
    company name (the word sort of every list); a merged contact is left out — its survivor
    stands for it. Returns the page, the next cursor, and the count as `list_contacts` gives it
    (exact below the threshold). The cursor is this function's own: a caller hands back what
    it was given and never builds one. Only the columns a label needs are loaded — a whole
    row would decrypt `tax_id`. An unreadable cursor is 400 `cursor_invalid`."""

    sort_fields = [
        SortField(
            api_name="companyName",
            column=Contact.company_name,
            direction="asc",
            nullable=sort_field_nullable(Contact.company_name),
        )
    ]
    params = SortPageParams(limit=limit, cursor=decode_cursor_for_sort(cursor, sort_fields), sort_fields=sort_fields)
    stmt = (
        select(Contact)
        .options(load_only(Contact.company_name, Contact.first_name, Contact.last_name))
        .where(
            Contact.group_id == group_id,
            Contact.contact_type == ContactType.BUSINESS,
            Contact.lifecycle_status != ContactLifecycleStatus.MERGED,
            holds_role(role),
        )
    )
    total, total_is_estimate = count_capped(db, stmt, threshold=get_settings().count_exact_threshold)
    rows = list(db.scalars(paginate_query_sorted(stmt, model=Contact, params=params)).all())
    items, next_cursor = build_page_for_sort(rows, params)
    return items, next_cursor, total, total_is_estimate


def _primary_contact_maps(db: Session, contact_ids):
    """Primary phone/email per contact, in two queries rather than 2N."""

    phones: dict[uuid.UUID, str] = {}
    emails: dict[uuid.UUID, str] = {}
    if not contact_ids:
        return phones, emails
    for phone_row in db.scalars(select(ContactPhone).where(ContactPhone.contact_id.in_(contact_ids))).all():
        if phone_row.is_primary or phone_row.contact_id not in phones:
            phones[phone_row.contact_id] = phone_row.phone_e164
    for email_row in db.scalars(select(ContactEmail).where(ContactEmail.contact_id.in_(contact_ids))).all():
        if email_row.is_primary or email_row.contact_id not in emails:
            emails[email_row.contact_id] = email_row.email_address
    return phones, emails


def duplicate_check(db: Session, *, group_id: uuid.UUID, q: str) -> list[dict[str, Any]]:
    """Advisory typeahead (Swiss addendum Round 2 #5) — never a blocking gate
    on create. A dealership sometimes has a legitimate reason to create a
    near-identical record; FR-09 merge exists for the rest. Group-wide since
    WP-3 PR-2 (ADR-014, PRD-Contacts FR-04).

    Returns plain dicts rather than Contact rows because a candidate is not
    a contact: it carries a match reason and the primary contact details,
    and it must render for a *business* contact too. The old version typed
    first_name/last_name as required, so a company among the candidates blew
    up serialisation — duplicate detection failed exactly when it found a
    company (D-07).
    """

    candidates = list(
        db.scalars(
            select(Contact)
            .where(
                Contact.group_id == group_id,
                Contact.lifecycle_status != ContactLifecycleStatus.MERGED,
                _search_predicate(group_id, q),
            )
            .limit(_DUPLICATE_CHECK_LIMIT * 3)
        ).all()
    )
    if not candidates:
        return []

    phones, emails = _primary_contact_maps(db, [c.id for c in candidates])
    needle = q.strip().lower()
    needle_digits = normalise_phone(q)
    needle_uid_keys = uid_search_keys(q)

    exact_email_ids = {
        row.contact_id
        for row in db.scalars(
            select(ContactEmail).where(
                ContactEmail.group_id == group_id,
                func.lower(ContactEmail.email_address) == needle,
            )
        ).all()
    }
    exact_phone_ids = set()
    if len(needle_digits) >= 7:
        exact_phone_ids = {
            row.contact_id
            for row in db.scalars(
                select(ContactPhone).where(
                    ContactPhone.group_id == group_id,
                    ContactPhone.phone_normalised == needle_digits,
                )
            ).all()
        }

    results = []
    for contact in candidates:
        is_exact = (
            contact.id in exact_email_ids
            or contact.id in exact_phone_ids
            # KAN-819: the same UID is the same company.
            or (contact.tax_id_search_key is not None and contact.tax_id_search_key in needle_uid_keys)
        )
        results.append(
            {
                "id": contact.id,
                "contact_number": contact.contact_number,
                "contact_type": contact.contact_type,
                "first_name": contact.first_name,
                "last_name": contact.last_name,
                "company_name": contact.company_name,
                "primary_phone": phones.get(contact.id),
                "primary_email": emails.get(contact.id),
                "lifecycle_status": contact.lifecycle_status,
                "match": "exact" if is_exact else "similar",
            }
        )

    # Exact matches first, each group by name under the collation (KAN-769): `sort` is stable.
    results = sort_by_text(db, results, key=lambda r: r["last_name"] or r["company_name"] or "")
    results.sort(key=lambda r: r["match"] != "exact")
    return results[:_DUPLICATE_CHECK_LIMIT]
