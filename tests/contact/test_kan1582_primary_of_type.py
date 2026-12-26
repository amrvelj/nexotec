"""KAN-1582: one copy of the projections' per-type rule (ADR-067, PRD-Contacts FR-23 §2) —
among the usable rows of a type the flagged primary, else the oldest, else none —
`projections.primary_of_type`, read by the contact list's projections and by
`contact.public.contact_phone_to_call` (the workshop order's phone) alike."""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from types import SimpleNamespace

from app.contact.models.contact import ContactPhone, PhoneType
from app.contact.public import contact_phone_to_call
from app.contact.services import projections
from app.contact.services.projections import compute_contact_projections, primary_of_type
from tests.aftersales.service_order_support import make_betrieb, make_contact


def _row(kind: str, *, primary: bool) -> SimpleNamespace:
    return SimpleNamespace(kind=kind, is_primary=primary)


def test_the_primary_of_the_type_wins_over_an_older_row() -> None:
    older, primary = _row("mobile", primary=False), _row("mobile", primary=True)

    assert primary_of_type([older, primary], "kind", "mobile") is primary


def test_without_a_primary_the_first_row_in_created_order_is_taken() -> None:
    oldest, newer = _row("mobile", primary=False), _row("mobile", primary=False)

    assert primary_of_type([oldest, newer], "kind", "mobile") is oldest


def test_a_primary_of_another_type_is_not_taken_and_no_row_gives_none() -> None:
    work_primary = _row("work", primary=True)

    assert primary_of_type([work_primary], "kind", "mobile") is None
    assert primary_of_type([], "kind", "mobile") is None


def test_the_rule_has_one_copy_in_the_contact_context() -> None:
    """The projections, the order's phone, the message recipient and the invoice address all
    resolve a type through the helper; none keeps a copy of «primary, else the oldest»."""

    services = Path(projections.__file__).parent
    holders = sorted(
        path.name for path in services.glob("*.py") if ".is_primary)," in path.read_text(encoding="utf-8")
    )
    assert holders == ["projections.py"]
    assert Path(projections.__file__).read_text(encoding="utf-8").count(".is_primary)") == 1

    # The grid's columns and the search by town say it in SQL, from one declared order (KAN-1676).
    models = (services.parent / "models" / "contact.py").read_text(encoding="utf-8")
    assert models.count('("is_primary", True)') == 1
    assert not re.search(r"(?<!ContactPhone)\.is_primary\b", models)


def _phone(db, contact, e164: str, *, kind: PhoneType, primary: bool, created: dt.datetime,
           closed: bool = False) -> None:
    db.add(ContactPhone(
        group_id=contact.group_id, contact_id=contact.id, phone_type=kind, phone_e164=e164,
        phone_normalised=e164.lstrip("+"), is_primary=primary, created_at=created,
        valid_to=created + dt.timedelta(days=2) if closed else None,
    ))
    db.commit()


def test_the_order_phone_and_the_list_columns_resolve_the_same_rows(client, db_session) -> None:
    betrieb = make_betrieb(client, db_session)
    contact = make_contact(db_session, betrieb)
    early = dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    # A closed primary mobile is not usable; of the two usable mobiles none is flagged, so the older one.
    _phone(db_session, contact, "+41790000001", kind=PhoneType.MOBILE, primary=True, created=early, closed=True)
    _phone(db_session, contact, "+41790000002", kind=PhoneType.MOBILE, primary=False, created=early + dt.timedelta(days=1))
    _phone(db_session, contact, "+41790000003", kind=PhoneType.MOBILE, primary=False, created=early + dt.timedelta(days=2))
    _phone(db_session, contact, "+41440000001", kind=PhoneType.LANDLINE, primary=True, created=early)

    columns = compute_contact_projections(db_session, contact.id)

    assert columns["phone_mobile"] == "+41790000002"
    assert contact_phone_to_call(db_session, contact.id) == columns["phone_mobile"]
