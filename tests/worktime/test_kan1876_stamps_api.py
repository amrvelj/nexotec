"""KAN-1876: stamping over the API, from the phone and the PC."""

import dataclasses
import datetime as dt
import uuid

import pytest

from app.core.auth import AccessRole, Principal, get_current_principal
from app.main import app
from app.worktime.schemas.presences import WorktimeStampWrite
from tests.token_support import dealer_group_of
from tests.worktime_presence_support import MONDAY, TUESDAY, at, instant, workshop  # noqa: F401
from tests.worktime_support import add_pattern


def test_phone_in_desktop_out_is_one_presence(workshop):  # noqa: F811
    w = workshop
    before = w.ask(w.marco, "GET", "my-stamp")
    assert before == {
        "stamps": True, "open": None, "missing": [], "noticeDue": True,
        "hoursToday": [{"startsAt": "07:30:00", "endsAt": "12:00:00"}, {"startsAt": "13:00:00", "endsAt": "17:00:00"}],
    }
    came = w.stamp(w.marco, "come", source="phone")
    assert came["written"] and instant(came["state"]["open"]["startedAt"]) == at("07:28")
    w.it_is("17:05")
    shown = w.ask(w.marco, "GET", "my-stamp")["open"]
    left = w.stamp(w.marco, "go", source="desktop", presence_id=shown["id"])
    assert (left["written"], left["state"]["open"]) == (True, None)

    [day] = w.days(w.marco)["items"]
    [one] = day["presences"]
    assert (instant(one["startedAt"]), instant(one["endedAt"])) == (at("07:28"), at("17:05"))
    assert (one["startSource"], one["endSource"], one["endMissing"]) == ("phone", "desktop", False)


def test_two_taps_in_a_row_are_one_presence(workshop):  # noqa: F811
    w = workshop
    first, again = (w.stamp(w.marco, "come", source=source) for source in ("phone", "desktop"))
    assert (first["written"], again["written"]) == (True, False)
    assert first["presence"] == again["presence"]
    assert len(w.presences()) == 1


def test_open_over_midnight_is_missing_and_completed(workshop):  # noqa: F811
    """He is asked at his next «Kommen» and gives the end himself, though the day is over."""

    w = workshop
    old = w.stamp(w.marco, "come")["presence"]["id"]
    w.it_is("07:30", TUESDAY)
    came = w.stamp(w.marco, "come")
    [missing] = came["state"]["missing"]
    assert came["written"] and (missing["id"], missing["day"], missing["version"]) == (old, "2027-01-04", 1)
    [day] = w.days(w.marco)["items"]
    assert day["presences"][0]["endMissing"] and day["actualMinutes"] == 0

    day = w.correct(w.marco, old, "07:28", "17:05", version=missing["version"])
    [one] = day["presences"]
    assert (one["endMissing"], one["endSource"], day["actualMinutes"]) == (False, "entered", 577)
    [kept] = one["corrections"]
    assert (kept["oldEndedAt"], instant(kept["newEndedAt"]), kept["byName"]) == (None, at("17:05"), "Marco Rossi")
    assert w.ask(w.marco, "GET", "my-stamp")["missing"] == []


def test_a_stamp_says_which_way_from_what_device_and_nothing_of_where(workshop):  # noqa: F811
    """No location of the phone, and nobody chooses the time."""

    assert set(WorktimeStampWrite.model_fields) == {"direction", "source", "presence_id"}
    w = workshop
    good = {"direction": "come", "source": "phone"}
    for more in ({"latitude": 47.3}, {"at": "2027-01-04T07:00:00Z"}, {"source": "entered"}, {"direction": "stay"}):
        w.ask(w.marco, "POST", "my-stamp", {**good, **more}, status=422)
    assert w.presences() == []


def test_a_repeated_request_answers_the_same_stamp(workshop):  # noqa: F811
    w = workshop
    first = w.stamp(w.marco, "come", **{"Idempotency-Key": "tap-1"})
    again = w.stamp(w.marco, "come", **{"Idempotency-Key": "tap-1"})
    assert first == again and first["written"]


def test_who_does_not_stamp_has_no_button(workshop):  # noqa: F811
    w = workshop
    add_pattern(w.db, w.persons[w.marco], valid_from=MONDAY, stamps=False)
    w.db.commit()
    for who in (w.marco, w.beat):
        state = w.ask(who, "GET", "my-stamp")
        assert (state["stamps"], state["noticeDue"]) == (False, False)
        w.stamp(who, "come", status=409, reason="worktime_person_does_not_stamp")
    w.stamp(w.marco, "go", status=409, reason="worktime_not_present")


def test_the_notice_is_shown_until_it_is_closed(workshop):  # noqa: F811
    w = workshop
    assert w.stamp(w.marco, "come")["state"]["noticeDue"]
    assert not w.ask(w.marco, "POST", "my-stamp/notice")["noticeDue"]
    assert not w.ask(w.marco, "GET", "my-stamp")["noticeDue"]


def test_an_auditor_is_offered_nothing_and_writes_nothing(workshop):  # noqa: F811
    w = workshop
    w.stamp(w.marco, "come")
    state = w.ask(w.marco, "GET", "my-stamp", role=AccessRole.AUDITOR)
    assert (state["stamps"], state["open"], state["noticeDue"]) == (False, None, False)
    w.stamp(w.marco, "go", role=AccessRole.AUDITOR, status=403)
    w.ask(w.marco, "POST", "my-stamp/notice", role=AccessRole.AUDITOR, status=403)


def test_staff_have_no_stamp_and_a_support_session_stamps_for_nobody(workshop):  # noqa: F811
    w = workshop
    staff = dataclasses.replace(w.marco, is_manager=True)
    w.ask(staff, "GET", "my-stamp", role=AccessRole.PLATFORM_ADMIN, status=404)
    w.stamp(staff, "come", role=AccessRole.PLATFORM_ADMIN, status=404)
    principal = Principal(
        user_id=w.marco.user_id, tenant_id=w.id, group_id=dealer_group_of(w.id), memberships=frozenset({w.id}),
        active_location_id=None, roles=frozenset({AccessRole.TECHNICIAN}), is_dealer_manager=True,
        amr=frozenset({"pwd", "otp", "mfa"}), mfa=True, acting_for=w.marco.user_id,
    )
    app.dependency_overrides[get_current_principal] = lambda: principal
    try:
        w.ask(w.marco, "GET", "my-stamp", status=404)
        w.stamp(w.marco, "come", status=404)
        w.ask(w.marco, "POST", "my-stamp/notice", status=404)
        w.days(w.marco, status=404)
        w.add(w.marco, "07:00", status=404)
    finally:
        app.dependency_overrides.pop(get_current_principal, None)
    assert w.presences() == []


def test_somebody_elses_presence_is_not_there(workshop):  # noqa: F811
    w = workshop
    his = w.stamp(w.marco, "come")["presence"]["id"]
    for presence_id in (his, str(uuid.uuid4())):
        w.stamp(w.sandra, "go", presence_id=presence_id, status=404)


@pytest.mark.parametrize("day", [MONDAY, dt.date(2027, 1, 10)])
def test_a_tap_at_four_in_the_morning_or_on_a_sunday_is_taken(workshop, day):  # noqa: F811
    workshop.it_is("04:10", day)
    assert workshop.stamp(workshop.marco, "come")["written"]
