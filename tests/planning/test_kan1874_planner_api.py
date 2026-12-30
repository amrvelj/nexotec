"""KAN-1874: the planner's day with each person's breaks, absences and plannable minutes, who is told why somebody
is away, and whom a booking at a given time could take."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import event

from app.core.auth import AccessRole, Principal, get_current_principal
from app.core.permissions import ModuleCode
from app.main import app
from app.planning.models.resource import Resource
from app.planning.services.fixed_breaks import apply_break
from app.planning.services.person_absences import apply_absence
from app.platform.organisation.models.dealership import Dealership, Location
from app.platform.organisation.services.entitlement import list_active_modules
from tests import planning_support as p
from tests.planning.test_kan809_planner_api import _base, _day, _entitle, _headers, _hours
from tests.token_support import dealer_group_of
from tests.worktime_support import absence_payload, break_payload

FULL = 510  # Lea, Monday to Friday: 07:30-12:00 and 13:00-17:00
SATURDAY = p.MONDAY + dt.timedelta(days=5)
FERIEN = {"name": "Ferien", "nameTranslations": {"fr": "Vacances"}, "colour": "green"}
WITHHELD = {"name": None, "nameTranslations": None, "colour": None}


@pytest.fixture()
def shop(client, db_session) -> p.Workshop:
    shop = p.workshop(client, db_session)
    _entitle(db_session, shop.dealership_id)
    return shop


@pytest.fixture()
def desk(client, db_session, shop) -> dict[str, str]:
    return _headers(client, db_session, shop.dealership_id, roles={AccessRole.AFTERSALES})


def _absent(db, shop, state="approved", *, who=None, day=p.MONDAY, everyone=True, **period) -> None:
    user_id = db.get(Resource, who or shop.lea).user_id
    apply_absence(
        db, dealership_id=shop.dealership_id,
        payload=absence_payload(
            user_id, state=state, everyone=everyone,
            **{"firstDay": day.isoformat(), "lastDay": day.isoformat(), **period},
        ),
    )
    db.commit()


def _break(db, shop, **fields) -> None:
    apply_break(db, dealership_id=shop.dealership_id, payload=break_payload(**fields))
    db.commit()


def _spans(items) -> list[tuple[dt.datetime, dt.datetime]]:
    return [(dt.datetime.fromisoformat(item["startsAt"]), dt.datetime.fromisoformat(item["endsAt"])) for item in items]


def _lea(client, shop, headers, date=p.MONDAY) -> dict:
    response = _day(client, shop, headers, date)
    assert response.status_code == 200, response.text
    return _hours(response.json(), shop.lea)


def _reader(client, db, shop) -> dict[str, str]:
    """A salesperson, whom the garage lets read the workshop and who writes none of it."""

    opened = client.put(
        f"/v1/dealerships/{shop.dealership_id}/read-access/sales/workshop", json={"mayRead": True, "withPrices": True},
        headers=_headers(client, db, shop.dealership_id, manager=True),
    )
    assert opened.status_code == 200, opened.text
    return _headers(client, db, shop.dealership_id, roles={AccessRole.SALES})


# --- the day --------------------------------------------------------------------------------------


def test_the_day_gives_each_persons_breaks_absences_and_plannable_minutes(client, db_session, shop, desk):
    _break(db_session, shop)  # 09:00-09:20, not working time
    _break(
        db_session, shop, name="Zvieri", startsAt="15:00:00", endsAt="15:15:00", countsAsWorkingTime=True,
        weekdays=[1, 6],
    )
    _absent(db_session, shop, part="afternoon")
    lea = _lea(client, shop, desk)
    assert _spans(lea["breaks"]) == [(p.at(9), p.at(9, 20)), (p.at(15), p.at(15, 15))]
    assert [(rest["name"], rest["countsAsWorkingTime"]) for rest in lea["breaks"]] == [("Znüni", False), ("Zvieri", True)]
    assert _spans(lea["absences"]) == [(p.at(13), p.at(17))]
    assert [(away["state"], away["label"]) for away in lea["absences"]] == [("approved", FERIEN)]
    assert lea["plannableMinutes"] == 270 - 20

    # A day off lists no break; hours nobody knows list them and have no minutes.
    off = _lea(client, shop, desk, SATURDAY)
    assert (off["hoursKnown"], off["breaks"], off["plannableMinutes"]) == (True, [], 0)
    unknown = _hours(_day(client, shop, desk).json(), shop.max)
    assert (unknown["hoursKnown"], len(unknown["breaks"]), unknown["plannableMinutes"]) == (False, 2, None)


def test_a_whole_day_away_is_the_local_day_also_when_the_clocks_change(client, db_session, shop, desk):
    sunday = dt.date(2027, 3, 28)
    _absent(db_session, shop, day=sunday)
    [away] = _spans(_lea(client, shop, desk, sunday)["absences"])
    assert away == (p.at(0, day=sunday), p.at(0, day=sunday + dt.timedelta(days=1)))
    assert away[1] - away[0] == dt.timedelta(hours=23)


def test_why_somebody_is_away_is_told_to_who_plans_and_a_request_too(client, db_session, shop, desk):
    _absent(db_session, shop, everyone=False)
    _absent(db_session, shop, "requested", part="hours", startsAt="08:00:00", endsAt="09:00:00")
    _absent(db_session, shop, "refused")
    manager = _headers(client, db_session, shop.dealership_id, manager=True)
    for headers in (desk, manager):
        absences = _lea(client, shop, headers)["absences"]
        assert sorted((away["state"], away["label"]["name"]) for away in absences) == [
            ("approved", "Ferien"), ("requested", "Ferien"),
        ]


def test_who_only_reads_the_planner_is_told_abwesend_and_no_request(client, db_session, shop, desk):
    """The garage opens the workshop to a role that writes none of it: reading the planner is not planning."""

    _absent(db_session, shop, everyone=False)
    _absent(db_session, shop, "requested")
    reader = _reader(client, db_session, shop)
    lea = _lea(client, shop, reader)
    assert [(away["state"], away["label"]) for away in lea["absences"]] == [("approved", WITHHELD)]
    assert lea["plannableMinutes"] == 0
    assert "Ferien" not in _day(client, shop, reader).text
    # A kind open to everybody is named to them as well.
    tuesday = p.MONDAY + dt.timedelta(days=1)
    _absent(db_session, shop, day=tuesday)
    assert [away["label"] for away in _lea(client, shop, reader, tuesday)["absences"]] == [FERIEN]


def test_a_person_switched_off_in_the_planner_is_planned_by_nobody(client, db_session, shop, desk):
    _absent(db_session, shop, everyone=False)
    db_session.get(Resource, shop.lea).is_active = False
    db_session.commit()
    assert [away["label"] for away in _lea(client, shop, desk)["absences"]] == [WITHHELD]


@pytest.mark.parametrize("roles", [frozenset(), frozenset({AccessRole.PLATFORM_ADMIN})], ids=["the_users", "staffs"])
def test_a_support_session_is_told_that_somebody_is_away_and_no_more(client, db_session, shop, roles):
    """No token carries `acting_for` yet, so the principal is given: it acts for the manager."""

    _absent(db_session, shop, everyone=False)
    _absent(db_session, shop, "requested", who=shop.max)
    db_session.expire_all()
    principal = Principal(
        user_id=uuid.uuid4(), tenant_id=shop.dealership_id, group_id=dealer_group_of(shop.dealership_id),
        memberships=frozenset({shop.dealership_id}), active_location_id=None, roles=roles, is_dealer_manager=True,
        entitlements=list_active_modules(db_session, shop.dealership_id),
        entitlements_version=db_session.get(Dealership, shop.dealership_id).entitlements_version,
        amr=frozenset({"pwd", "otp", "mfa"}), mfa=True, acting_for=shop.actor_id,
    )
    app.dependency_overrides[get_current_principal] = lambda: principal
    try:
        body = _day(client, shop, {}).json()
        assert [away["label"] for away in _hours(body, shop.lea)["absences"]] == [WITHHELD]
        assert _hours(body, shop.max)["absences"] == []
        assert _found(client, shop, {}) == {shop.max: (None, None)}
    finally:
        app.dependency_overrides.pop(get_current_principal, None)


def test_a_bigger_team_asks_the_database_no_more_often(client, db_session, engine, shop, desk):
    def statements() -> int:
        count = 0

        def one_more(*_):
            nonlocal count
            count += 1

        event.listen(engine, "before_cursor_execute", one_more)
        try:
            assert _day(client, shop, desk).status_code == 200 and _candidates(client, shop, desk).status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", one_more)
        return count

    alone = statements()
    for _ in range(3):
        user = p.s.manager(client, db_session, shop.dealership_id, isDealerManager=False)
        p.resource_service.create_person(
            db_session, dealership_id=shop.dealership_id, actor_id=shop.actor_id, user_id=uuid.UUID(user["id"]),
            location_id=shop.location_id,
        )
    db_session.commit()
    assert statements() == alone


# --- the candidates -------------------------------------------------------------------------------


def _candidates(client, shop, headers, starts_at=None, ends_at=None, location_id=None):
    return client.get(
        f"{_base(shop)}/candidates",
        params={
            "locationId": str(location_id or shop.location_id), "startsAt": (starts_at or p.at(8)).isoformat(),
            "endsAt": (ends_at or p.at(10)).isoformat(),
        },
        headers=headers,
    )


def _found(client, shop, headers, starts_at=None, ends_at=None) -> dict[uuid.UUID, tuple]:
    response = _candidates(client, shop, headers, starts_at, ends_at)
    assert response.status_code == 200, response.text
    return {
        uuid.UUID(item["resourceId"]): (item["requestedAbsence"], item["plannableMinutes"])
        for item in response.json()["items"]
    }


def test_the_candidates_are_the_people_a_booking_would_not_warn_about(client, db_session, shop, desk):
    _break(db_session, shop)
    response = _candidates(client, shop, desk)
    assert response.json() == {
        "items": [
            {"resourceId": str(shop.lea), "label": "Lea Meier", "requestedAbsence": False, "plannableMinutes": FULL - 20},
            {"resourceId": str(shop.max), "label": "Max Muster", "requestedAbsence": False, "plannableMinutes": None},
        ]
    }
    # Outside Lea's hours, for a part or on her day off; Max's nobody knows, which rules nobody out.
    for starts_at, ends_at in (
        (p.at(6), p.at(8)), (p.at(11), p.at(14)), (p.at(9, day=SATURDAY), p.at(10, day=SATURDAY)),
    ):
        assert _found(client, shop, desk, starts_at, ends_at).keys() == {shop.max}
    # A job she has at the time leaves her in.
    p.work(db_session, shop, starts_at=p.at(8), ends_at=p.at(10), resources=[shop.lift_1, shop.lea])
    assert shop.lea in _found(client, shop, desk)


def test_who_is_away_or_blocked_then_is_no_candidate_and_is_one_before_and_after(client, db_session, shop, desk):
    _absent(db_session, shop, part="afternoon")
    p.block(db_session, shop, starts_at=p.at(8), ends_at=p.at(9), resources=[shop.max])
    assert _found(client, shop, desk, p.at(8), p.at(9)) == {shop.lea: (False, 270)}
    assert _found(client, shop, desk, p.at(9), p.at(12)).keys() == {shop.lea, shop.max}
    assert _found(client, shop, desk, p.at(13), p.at(14)).keys() == {shop.max}


def test_a_request_leaves_the_person_in_with_a_hint_for_who_plans(client, db_session, shop, desk):
    _absent(db_session, shop, "requested", part="morning", everyone=False)
    assert _found(client, shop, desk)[shop.lea] == (True, FULL)
    assert _found(client, shop, desk, p.at(13), p.at(14))[shop.lea] == (False, FULL)
    assert _found(client, shop, _reader(client, db_session, shop)) == {shop.lea: (None, FULL), shop.max: (None, None)}
    assert "Ferien" not in _candidates(client, shop, desk).text


def test_an_inactive_person_or_location_offers_nobody(client, db_session, shop, desk):
    db_session.get(Resource, shop.max).is_active = False
    db_session.commit()
    assert _found(client, shop, desk).keys() == {shop.lea}
    db_session.get(Location, shop.location_id).is_active = False
    db_session.commit()
    assert _found(client, shop, desk) == {}


def test_a_time_up_to_midnight_does_not_touch_the_next_day(client, db_session, shop, desk):
    """Max's hours are unknown, so only an absence can rule him out."""

    tuesday = p.MONDAY + dt.timedelta(days=1)
    _absent(db_session, shop, who=shop.max, day=tuesday)
    midnight = p.at(0, day=tuesday)
    assert shop.max in _found(client, shop, desk, p.at(20), midnight)
    assert shop.max not in _found(client, shop, desk, p.at(20), midnight + dt.timedelta(minutes=15))


def test_a_time_that_is_none_is_refused(client, shop, desk):
    for starts_at, ends_at in (
        (p.at(9), p.at(9)), (p.at(9), p.at(8)), (p.at(9), p.at(9, 1) + dt.timedelta(days=7)),
        (p.at(9).replace(tzinfo=None), p.at(10)),
    ):
        refused = _candidates(client, shop, desk, starts_at, ends_at)
        assert refused.status_code == 422, refused.text
        assert refused.json()["error"]["details"]["reason"] == "planning_interval_invalid"
    assert _candidates(client, shop, desk, p.at(9), p.at(9) + dt.timedelta(days=7)).status_code == 200


def test_another_betrieb_the_module_and_the_matrix_shut_it(client, db_session, shop, desk):
    stranger = p.workshop(client, db_session)
    assert _candidates(client, stranger, desk).status_code == 404
    assert _candidates(client, shop, desk, location_id=stranger.location_id).status_code == 404
    assert _candidates(client, shop, desk, location_id=uuid.uuid4()).status_code == 404
    # The module comes first: without it the route does not exist for them.
    theirs = _headers(client, db_session, stranger.dealership_id, roles={AccessRole.AFTERSALES})
    assert _candidates(client, stranger, theirs).status_code == 404
    technician = _headers(client, db_session, shop.dealership_id, roles={AccessRole.TECHNICIAN})
    assert _candidates(client, shop, technician).status_code == 403
    assert ModuleCode.AFTERSALES in list_active_modules(db_session, shop.dealership_id)
