"""KAN-1873: what platform tells worktime about people and days, through `platform.public`:
`list_people`, `list_superiors_of` and `location_non_working_days` (Auffahrt 06.05.2027)."""

import datetime as dt
import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import event, select

from app.core.auth import AccessRole
from app.core.base import utcnow
from app.platform.identity.models.dealership_membership import DealershipMembership
from app.platform.identity.models.user import User, UserRole, UserStatus
from app.platform.identity.models.user_location import UserLocation
from app.platform.organisation.models.dealership import Location
from app.platform.organisation.models.location_schedule import LocationClosure
from app.platform.public import (
    NonWorkingKind,
    PersonFacts,
    get_only_active_location_id,
    list_people,
    list_superiors_of,
    location_non_working_days,
)
from tests.identity_support import create_dealership
from tests.platform.test_kan204_locations import _create, seed_holiday_calendars


@contextmanager
def statements(db):
    seen = []
    connection = db.connection()

    def record(_conn, _cursor, statement, *_):
        seen.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(connection, "before_cursor_execute", record)


# --- people --------------------------------------------------------------------------------------


class Garage:
    def __init__(self, client, db):
        self.client, self.db = client, db
        self.id = uuid.UUID(create_dealership(client))
        self.sister = uuid.UUID(create_dealership(client))

    def user(self, first_name, last_name, *, tenant_id=None, **fields):
        row = User(
            tenant_id=tenant_id or self.id, first_name=first_name, last_name=last_name,
            email=f"{uuid.uuid4().hex}@example.ch", auth_identity_id=uuid.uuid4().hex,
            **{
                "role": UserRole.TECHNICIAN, "access_roles": [AccessRole.TECHNICIAN.value],
                "status": UserStatus.ACTIVE, **fields,
            },
        )
        self.db.add(row)
        self.db.flush()
        return row

    def member(self, user, **fields):
        row = DealershipMembership(user_id=user.id, dealership_id=self.id, **fields)
        self.db.add(row)
        self.db.flush()
        return row

    def seat_of(self, dealership_id):
        return self.db.scalar(select(Location).where(Location.tenant_id == dealership_id))

    def works_at(self, user, location):
        self.db.add(UserLocation(user_id=user.id, location_id=location.id, is_primary=True))
        self.db.flush()

    def people(self):
        return list_people(self.db, dealership_id=self.id)

    def superiors(self, user):
        return [person.id for person in list_superiors_of(self.db, dealership_id=self.id, user_id=user.id)]


@pytest.fixture()
def garage(client, db_session):
    return Garage(client, db_session)


def test_a_person_is_read_with_department_superior_and_location(garage):
    sandra = garage.user("Sandra", "Meier", role=UserRole.SERVICE_ADVISOR)
    marco = garage.user("Marco", "Rossi", department="Werkstatt", line_manager_user_id=sandra.id)
    seat = garage.seat_of(garage.id)
    garage.works_at(marco, seat)

    assert garage.people() == [
        PersonFacts(
            user_id=sandra.id, label="Sandra Meier", department=None, job_title="service_advisor",
            line_manager_user_id=None, primary_location_id=None, is_home=True,
        ),
        PersonFacts(
            user_id=marco.id, label="Marco Rossi", department="Werkstatt", job_title="technician",
            line_manager_user_id=sandra.id, primary_location_id=seat.id, is_home=True,
        ),
    ]
    # A deactivated location is nobody's place of work.
    seat.is_active = False
    garage.db.flush()
    assert [person.primary_location_id for person in garage.people()] == [None, None]


def test_who_works_here_is_active_or_invited_and_never_nexotec_staff(garage):
    garage.user("Anna", "Aktiv")
    garage.user("Ida", "Invited", status=UserStatus.INVITED)
    garage.user("Sven", "Suspended", status=UserStatus.SUSPENDED)
    garage.user("Dora", "Deactivated", status=UserStatus.DEACTIVATED)
    garage.user("Nils", "Nexotec", access_roles=[AccessRole.PLATFORM_ADMIN.value])
    garage.user("Olga", "Other", tenant_id=garage.sister)
    ended = garage.user("Eva", "Ended", tenant_id=garage.sister)
    garage.member(ended, valid_to=utcnow() - dt.timedelta(days=1))
    assert [person.label for person in garage.people()] == ["Anna Aktiv", "Ida Invited"]


def test_a_member_brings_nothing_of_their_own_betrieb(garage):
    chief = garage.user("Carla", "Chefin", tenant_id=garage.sister)
    guest = garage.user(
        "Gino", "Gast", tenant_id=garage.sister, department="Verkauf", line_manager_user_id=chief.id
    )
    garage.works_at(guest, garage.seat_of(garage.sister))
    garage.member(guest)
    [found] = garage.people()
    assert (found.user_id, found.is_home) == (guest.id, False)
    assert (found.department, found.line_manager_user_id, found.primary_location_id) == (None, None, None)


def test_the_people_are_read_in_two_statements_however_many_they_are(garage):
    seat = garage.seat_of(garage.id)
    for number in range(4):
        garage.works_at(garage.user("Person", f"Nr {number}"), seat)
    garage.db.expire_all()
    with statements(garage.db) as seen:
        assert len(garage.people()) == 4
    assert len(seen) == 2


# --- superiors -----------------------------------------------------------------------------------


def test_the_superior_decides_and_not_the_managers(garage):
    garage.user("Max", "Manager", is_dealer_manager=True)
    sandra = garage.user("Sandra", "Meier")
    marco = garage.user("Marco", "Rossi", line_manager_user_id=sandra.id)
    assert garage.superiors(marco) == [sandra.id]
    [found] = list_superiors_of(garage.db, dealership_id=garage.id, user_id=marco.id)
    assert found.label == "Sandra Meier"


def test_an_auditor_decides_nothing_so_the_managers_do(garage):
    """The role auditor writes nothing anywhere: a request sent to them alone would wait for nobody."""

    boss = garage.user("Max", "Manager", is_dealer_manager=True)
    sandra = garage.user("Sandra", "Meier", access_roles=[AccessRole.AUDITOR.value])
    marco = garage.user("Marco", "Rossi", line_manager_user_id=sandra.id)
    assert garage.superiors(marco) == [boss.id]
    sandra.access_roles = [AccessRole.AUDITOR.value, AccessRole.AFTERSALES.value]
    garage.db.flush()
    assert garage.superiors(marco) == [sandra.id]
    sandra.access_roles, sandra.is_dealer_manager = [AccessRole.AUDITOR.value], True
    garage.db.flush()
    assert garage.superiors(marco) == [sandra.id]


def test_without_a_superior_every_manager_but_the_person_decides(garage):
    boss = garage.user("Max", "Manager", is_dealer_manager=True)
    second = garage.user("Mia", "Manager", tenant_id=garage.sister)
    garage.member(second, is_dealer_manager=True)
    garage.user("Ida", "Invited", is_dealer_manager=True, status=UserStatus.INVITED)
    garage.user("Nils", "Nexotec", is_dealer_manager=True, access_roles=[AccessRole.PLATFORM_ADMIN.value])
    garage.user("Olga", "Other", is_dealer_manager=True, tenant_id=garage.sister)
    marco = garage.user("Marco", "Rossi")
    assert garage.superiors(marco) == [boss.id, second.id]
    assert garage.superiors(boss) == [second.id]


def test_the_only_manager_without_a_superior_has_nobody(garage):
    assert garage.superiors(garage.user("Max", "Manager", is_dealer_manager=True)) == []


@pytest.mark.parametrize("status", [UserStatus.INVITED, UserStatus.SUSPENDED, UserStatus.DEACTIVATED])
def test_a_superior_who_cannot_act_leaves_it_to_the_managers(garage, status):
    boss = garage.user("Max", "Manager", is_dealer_manager=True)
    sandra = garage.user("Sandra", "Meier", status=status)
    assert garage.superiors(garage.user("Marco", "Rossi", line_manager_user_id=sandra.id)) == [boss.id]


def test_nobody_is_their_own_superior(garage):
    boss = garage.user("Max", "Manager", is_dealer_manager=True)
    marco = garage.user("Marco", "Rossi")
    marco.line_manager_user_id = marco.id
    garage.db.flush()
    assert garage.superiors(marco) == [boss.id]


def test_a_members_superior_at_home_does_not_decide_here(garage):
    boss = garage.user("Max", "Manager", is_dealer_manager=True)
    chief = garage.user("Carla", "Chefin", tenant_id=garage.sister)
    guest = garage.user("Gino", "Gast", tenant_id=garage.sister, line_manager_user_id=chief.id)
    garage.member(chief)
    garage.member(guest)
    assert garage.superiors(guest) == [boss.id]


# --- non-working days ----------------------------------------------------------------------------

ASCENSION = dt.date(2027, 5, 6)
FRIDAY = dt.date(2027, 5, 7)


@pytest.fixture()
def calendars(db_session):
    return seed_holiday_calendars(db_session)


@pytest.fixture()
def betrieb(client, db_session, calendars):
    return create_dealership(client)


def _location(client, betrieb, code, canton) -> uuid.UUID:
    return uuid.UUID(_create(client, betrieb, code=code, addressCanton=canton)["id"])


def _closed(db, location_id, starts_on, ends_on, reason="Betriebsferien"):
    row = LocationClosure(location_id=location_id, starts_on=starts_on, ends_on=ends_on, reason=reason)
    db.add(row)
    db.flush()
    return row


def _days(db, betrieb, location_ids, first, last):
    return location_non_working_days(
        db, dealership_id=uuid.UUID(betrieb), location_ids=location_ids, first_day=first, last_day=last
    )


def test_ascension_day_is_named_in_four_languages(client, db_session, betrieb):
    zurich = _location(client, betrieb, "zh", "ZH")
    [found] = _days(db_session, betrieb, [zurich], ASCENSION, FRIDAY)[zurich]
    assert (found.day, found.kind, found.part, found.closure_id) == (
        ASCENSION, NonWorkingKind.PUBLIC_HOLIDAY, "whole", None
    )
    assert found.name == found.names["de"] == "Auffahrt"
    assert found.names == {"de": "Auffahrt", "fr": "Ascension", "it": "Ascensione", "en": "Ascension Day"}


def test_betriebsferien_are_whole_days_within_the_range_beside_a_public_holiday(client, db_session, betrieb):
    zurich = _location(client, betrieb, "zh", "ZH")
    closure = _closed(db_session, zurich, dt.date(2027, 5, 1), FRIDAY, "Brücke")
    _closed(db_session, zurich, dt.date(2027, 5, 8), dt.date(2027, 5, 9))
    found = _days(db_session, betrieb, [zurich], dt.date(2027, 5, 5), FRIDAY)[zurich]
    assert [(entry.day, entry.kind, entry.part, entry.name) for entry in found] == [
        (dt.date(2027, 5, 5), "company_holidays", "whole", "Brücke"),
        (ASCENSION, "public_holiday", "whole", "Auffahrt"),
        (ASCENSION, "company_holidays", "whole", "Brücke"),
        (FRIDAY, "company_holidays", "whole", "Brücke"),
    ]
    assert {entry.closure_id for entry in found if entry.kind == "company_holidays"} == {closure.id}
    assert found[0].names == {}


def test_a_half_public_holiday_is_the_afternoon(client, db_session, betrieb):
    solothurn = _location(client, betrieb, "so", "SO")
    may_day = dt.date(2026, 5, 1)
    [found] = _days(db_session, betrieb, [solothurn], may_day, may_day)[solothurn]
    assert (found.part, found.kind) == ("afternoon", NonWorkingKind.PUBLIC_HOLIDAY)


def test_every_location_has_its_own_days_for_the_same_number_of_statements(client, db_session, betrieb):
    zurich, ticino, none = (
        _location(client, betrieb, "zh", "ZH"), _location(client, betrieb, "ti", "TI"),
        _location(client, betrieb, "xx", "GR"),
    )
    db_session.get(Location, none).holiday_calendar_id = None
    _closed(db_session, ticino, dt.date(2027, 8, 16), dt.date(2027, 8, 16))
    db_session.flush()
    # Assumption, 15 August, is Ticino's alone.
    with statements(db_session) as seen:
        found = _days(db_session, betrieb, [zurich, ticino, none], dt.date(2027, 8, 9), dt.date(2027, 8, 16))
    assert {location: [entry.day for entry in days] for location, days in found.items()} == {
        zurich: [], ticino: [dt.date(2027, 8, 15), dt.date(2027, 8, 16)], none: [],
    }
    assert len(seen) == 3


def test_a_range_over_the_turn_of_the_year_has_the_days_of_both_years(client, db_session, betrieb):
    zurich = _location(client, betrieb, "zh", "ZH")
    found = _days(db_session, betrieb, [zurich], dt.date(2027, 12, 24), dt.date(2028, 1, 1))[zurich]
    assert [entry.day for entry in found] == [dt.date(2027, 12, 25), dt.date(2027, 12, 26), dt.date(2028, 1, 1)]


def test_the_only_location_in_use_is_answered_and_none_of_several(client, db_session, betrieb):
    dealership_id = uuid.UUID(betrieb)
    [seat] = db_session.scalars(select(Location).where(Location.tenant_id == dealership_id))
    assert get_only_active_location_id(db_session, dealership_id=dealership_id) == seat.id
    zurich = _location(client, betrieb, "zh", "ZH")
    assert get_only_active_location_id(db_session, dealership_id=dealership_id) is None
    seat.is_active = False
    db_session.flush()
    assert get_only_active_location_id(db_session, dealership_id=dealership_id) == zurich


def test_another_betriebs_location_is_left_out(client, db_session, betrieb):
    other = create_dealership(client)
    foreign = _location(client, other, "fremd", "ZH")
    mine = _location(client, betrieb, "zh", "ZH")
    assert set(_days(db_session, betrieb, [mine, foreign, uuid.uuid4()], ASCENSION, FRIDAY)) == {mine}
    assert _days(db_session, betrieb, [foreign], ASCENSION, FRIDAY) == {}
    assert _days(db_session, betrieb, [], ASCENSION, FRIDAY) == {}


def test_a_range_backwards_or_too_long_is_refused(client, db_session, betrieb):
    zurich = _location(client, betrieb, "zh", "ZH")
    for first, last in (
        (FRIDAY, ASCENSION),
        (ASCENSION, ASCENSION + dt.timedelta(days=1100)),
        (dt.date(1899, 12, 31), dt.date(1900, 1, 1)),
        (dt.date(2200, 12, 31), dt.date(2201, 1, 1)),
    ):
        with pytest.raises(ValueError):
            _days(db_session, betrieb, [zurich], first, last)
    assert _days(db_session, betrieb, [zurich], ASCENSION, ASCENSION + dt.timedelta(days=1099))
