"""KAN-1103: «Selbstkontrolle» — the person who worked on the order checks it himself, with a
reason (Anto's ruling 227 of 9.12.2026, amending ruling 43; build slice 1, section 3.6, check 33).

Somebody with a clock entry on the order (running or stopped) records a check, passed or not,
only with a reason; the check keeps that it is a self-check and the reason; the order's read
says the reader would make a self-check; the history names it; the database refuses a
self-check without its reason; who may check is unchanged; the Geschäftsführer's daily view
reads the day's self-checks through `aftersales.public.self_checks_of_day` (ADR-346)."""

from __future__ import annotations

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.aftersales.models.service_order import ServiceOrderQualityCheck
from app.aftersales.public import SelfCheckOfDay, self_checks_of_day
from app.core.auth import AccessRole
from tests.aftersales.service_order_support import headers, make_betrieb
from tests.aftersales.test_kan815_quality_check import (
    _check,
    _labour,
    _ok,
    _order,
    _read,
    _reason,
    _technician,
    _work,
)


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


@pytest.fixture()
def worked(client, db_session, betrieb) -> tuple[dict, uuid.UUID]:
    """An order whose one labour position needs the check and was done by Marco (as KAN-815's)."""

    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    return _work(client, betrieb, order, tech, _labour(order)[0]["id"]), tech


def _as(betrieb, user_id: uuid.UUID, version: int, *, manager: bool = True) -> dict[str, str]:
    return headers(betrieb, manager=manager, user_id=user_id, if_match=version)


def _self_check(client, betrieb, order: dict, user_id: uuid.UUID, *, passed: bool, reason: str | None,
                note: str | None = None):
    body: dict = {"passed": passed}
    if reason is not None:
        body["selfCheckReason"] = reason
    if note is not None:
        body["note"] = note
    return client.post(f"/v1/service-orders/{order['id']}/quality-checks", json=body,
                       headers=_as(betrieb, user_id, order["version"]))


# --- criterion 1 / check 33: a self-check needs a reason ----------------------------------------


def test_check_33_somebody_who_clocked_is_refused_without_a_reason(client, db_session, betrieb, worked):
    order, tech = worked
    for reason in (None, "", "   "):
        refused = _self_check(client, betrieb, order, tech, passed=True, reason=reason)
        assert refused.status_code == 409
        assert _reason(refused) == "service_order_checker_clocked"
        # The sentence says that a reason makes it a self-check.
        assert "self-check" in refused.json()["error"]["message"]
    assert db_session.scalars(select(ServiceOrderQualityCheck)).all() == []


def test_check_33_a_self_check_passed_with_a_reason_is_kept_and_shown(client, db_session, betrieb, worked):
    order, tech = worked
    checked = _ok(_self_check(client, betrieb, order, tech, passed=True,
                              reason="  Samstag allein in der Werkstatt  "), 201)
    check = checked["qualityChecks"][0]
    assert check["passed"] is True
    assert check["selfCheck"] is True
    assert check["selfCheckReason"] == "Samstag allein in der Werkstatt"
    assert check["checkedBy"] == str(tech)
    assert checked["workshopStatus"] == "checked"

    row = db_session.scalars(select(ServiceOrderQualityCheck)).one()
    assert row.self_check is True and row.self_check_reason == "Samstag allein in der Werkstatt"

    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))
    entry = next(e for e in history["items"] if e["action"] == "service_order_quality_checked")
    assert entry["after"]["selfCheck"] is True
    assert entry["after"]["selfCheckReason"] == "Samstag allein in der Werkstatt"


def test_check_33_a_self_check_not_passed_needs_its_note_as_well(client, db_session, betrieb, worked):
    order, tech = worked
    no_note = _self_check(client, betrieb, order, tech, passed=False, reason="Allein im Betrieb")
    assert no_note.status_code == 422
    assert _reason(no_note) == "service_order_check_note_required"

    failed = _ok(_self_check(client, betrieb, order, tech, passed=False, reason="Allein im Betrieb",
                             note="Radmuttern nicht nachgezogen"), 201)
    check = failed["qualityChecks"][0]
    assert check["passed"] is False and check["selfCheck"] is True
    assert check["note"] == "Radmuttern nicht nachgezogen"
    assert check["selfCheckReason"] == "Allein im Betrieb"
    assert failed["qualityCheckFailed"] is True


def test_the_reason_is_at_most_the_length_of_the_note(client, db_session, betrieb, worked):
    order, tech = worked
    too_long = _self_check(client, betrieb, order, tech, passed=True, reason="x" * 1001)
    assert too_long.status_code == 422


def test_somebody_who_did_not_clock_checks_as_before_and_no_reason_is_kept(client, db_session, betrieb, worked):
    order, _tech = worked
    # The desk user never clocked: the read does not ask him for a reason …
    assert order["qualityCheckSelf"] is False
    # … and a reason he sends anyway does not make his check a self-check.
    body = {"passed": True, "selfCheckReason": "nicht nötig"}
    checked = _ok(client.post(f"/v1/service-orders/{order['id']}/quality-checks", json=body,
                              headers=headers(betrieb, if_match=order["version"])), 201)
    check = checked["qualityChecks"][0]
    assert check["selfCheck"] is False and check["selfCheckReason"] is None
    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))
    entry = next(e for e in history["items"] if e["action"] == "service_order_quality_checked")
    assert "selfCheck" not in entry["after"]


# --- criterion 3: the read tells the dialog to ask for the reason --------------------------------


def test_the_read_says_the_reader_would_make_a_self_check(client, db_session, betrieb, worked):
    order, tech = worked
    as_tech = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=_as(betrieb, tech, order["version"])))
    assert as_tech["qualityCheckRefusal"] is None
    assert as_tech["qualityCheckSelf"] is True
    as_desk = _read(client, betrieb, order)
    assert as_desk["qualityCheckSelf"] is False


def test_the_read_does_not_ask_while_no_check_is_offered(client, db_session, betrieb):
    """A running clock: the check is not offered, so nobody is asked for a reason."""

    tech = _technician(client, betrieb)
    order = _order(client, db_session, betrieb)
    _ok(client.post(f"/v1/technician/positions/{_labour(order)[0]['id']}/clock", json={},
                    headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech)), 201)
    read = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=_as(betrieb, tech, order["version"])))
    assert read["qualityCheckRefusal"] == "service_order_check_work_not_done"
    assert read["qualityCheckSelf"] is False


# --- criterion 4: who may check is unchanged -------------------------------------------------------


def test_the_route_stays_the_desks_a_technician_with_a_reason_is_still_refused(client, db_session, betrieb, worked):
    order, tech = worked
    refused = client.post(
        f"/v1/service-orders/{order['id']}/quality-checks",
        json={"passed": True, "selfCheckReason": "allein"},
        headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=tech, if_match=order["version"]),
    )
    assert refused.status_code in (403, 404)
    assert db_session.scalars(select(ServiceOrderQualityCheck)).all() == []


def test_ruling_187_no_self_check_while_a_pass_holds(client, db_session, betrieb, worked):
    order, tech = worked
    order = _ok(_self_check(client, betrieb, order, tech, passed=True, reason="allein"), 201)
    again = _self_check(client, betrieb, order, tech, passed=True, reason="allein")
    assert again.status_code == 409
    assert _reason(again) == "service_order_check_passed_holds"


# --- criterion 2: the database refuses a self-check without a reason --------------------------------


def test_the_database_refuses_a_self_check_without_its_reason(client, db_session, betrieb, worked):
    order, tech = worked
    _ok(_self_check(client, betrieb, order, tech, passed=True, reason="allein"), 201)
    check_id = db_session.scalars(select(ServiceOrderQualityCheck.id)).one()
    for values in ({"self_check_reason": None}, {"self_check_reason": "   "}):
        with pytest.raises(IntegrityError):
            db_session.execute(
                update(ServiceOrderQualityCheck).where(ServiceOrderQualityCheck.id == check_id).values(**values)
            )
            db_session.flush()
        db_session.rollback()
    # … and a reason on a check that is not a self-check.
    with pytest.raises(IntegrityError):
        db_session.execute(
            update(ServiceOrderQualityCheck)
            .where(ServiceOrderQualityCheck.id == check_id)
            .values(self_check=False)
        )
        db_session.flush()
    db_session.rollback()


# --- criterion 5: the Geschäftsführer's daily view reads the day's self-checks ------------------


def test_the_days_self_checks_are_readable_through_public(client, db_session, betrieb, worked):
    order, tech = worked
    _ok(_self_check(client, betrieb, order, tech, passed=True, reason="Samstag allein"), 201)

    other = _order(client, db_session, betrieb)
    other = _work(client, betrieb, other, _technician(client, betrieb, "Lea", "Lehrling"), _labour(other)[0]["id"])
    _ok(_check(client, betrieb, other, passed=True), 201)  # by the desk: not a self-check

    checked_at = db_session.scalars(
        select(ServiceOrderQualityCheck.checked_at).where(ServiceOrderQualityCheck.self_check.is_(True))
    ).one()
    today = checked_at.astimezone(ZoneInfo("Europe/Zurich")).date()
    found: list[SelfCheckOfDay] = self_checks_of_day(db_session, dealership_id=betrieb.id, day=today)
    assert len(found) == 1
    item = found[0]
    assert item.order_number == order["orderNumber"]
    assert item.reason == "Samstag allein"
    assert item.passed is True
    assert item.checked_by == tech

    # Another day, another Betrieb: nothing.
    assert self_checks_of_day(db_session, dealership_id=betrieb.id, day=today - dt.timedelta(days=1)) == []
    assert self_checks_of_day(db_session, dealership_id=betrieb.id, day=today + dt.timedelta(days=1)) == []
    assert self_checks_of_day(db_session, dealership_id=uuid.uuid4(), day=today) == []
