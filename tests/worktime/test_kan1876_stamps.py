"""KAN-1876: «Kommen» and «Gehen» (FR-Z-01 to FR-Z-07). On Postgres."""

import datetime as dt
import uuid
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.errors import ConflictError, NotFoundError
from app.worktime.models.person import WorktimePerson
from app.worktime.models.presence import PresenceSource, WorktimePresence
from app.worktime.services import clock, stamps
from app.worktime.services.stamps import Direction
from tests.worktime_support import add_pattern, add_person

DESKTOP, PHONE = PresenceSource.DESKTOP, PresenceSource.PHONE
MONDAY = dt.date(2027, 1, 4)
SUNDAY = dt.date(2027, 1, 10)


def at(text: str, day: dt.date = MONDAY) -> dt.datetime:
    return dt.datetime.combine(day, dt.time.fromisoformat(text), tzinfo=ZoneInfo("Europe/Zurich"))


class Marco:
    """Works Monday to Thursday, 07:30-12:00 and 13:00-17:00, and stamps."""

    def __init__(self, db, monkeypatch):
        self.db, self.monkeypatch = db, monkeypatch
        self.person = add_person(db, uuid.uuid4(), uuid.uuid4(), "Marco Bianchi")
        add_pattern(db, self.person)
        db.commit()
        self.who = {"dealership_id": self.person.tenant_id, "user_id": self.person.user_id}

    def it_is(self, text: str, day: dt.date = MONDAY) -> None:
        self.monkeypatch.setattr(clock, "now", lambda: at(text, day))

    def _stamp(self, direction, text, day, source, presence_id=None):
        self.it_is(text, day)
        found = stamps.stamp(self.db, **self.who, direction=direction, source=source, presence_id=presence_id)
        self.db.commit()
        return found

    def comes(self, text, day=MONDAY, source=DESKTOP):
        return self._stamp(Direction.COME, text, day, source)

    def goes(self, text, day=MONDAY, source=DESKTOP, presence_id=None):
        return self._stamp(Direction.GO, text, day, source, presence_id)

    def refused(self, reason, stamp, *args, **kw):
        with pytest.raises(ConflictError) as refusal:
            stamp(*args, **kw)
        self.db.rollback()
        assert refusal.value.details == {"reason": reason}

    def state(self):
        return stamps.state_of(self.db, **self.who)

    def all(self) -> list[WorktimePresence]:
        self.db.expire_all()
        return list(self.db.scalars(select(WorktimePresence).order_by(WorktimePresence.id)))


@pytest.fixture()
def marco(db_session, monkeypatch):
    return Marco(db_session, monkeypatch)


def test_kommen_on_the_phone_and_gehen_on_the_pc_are_one_presence(marco):
    came = marco.comes("07:28:45", source=PHONE)
    assert came.written and marco.state().open.id == came.presence.id
    left = marco.goes("17:05:30", source=DESKTOP, presence_id=came.presence.id)
    assert left.written
    [row] = marco.all()
    assert (row.day, row.started_at, row.ended_at) == (MONDAY, at("07:28"), at("17:05"))
    assert (row.start_source, row.end_source) == (PHONE, DESKTOP)
    assert (row.start_recorded_at, row.end_recorded_at) == (at("07:28:45"), at("17:05:30"))
    assert (row.version, row.created_by, row.updated_by) == (2, marco.person.user_id, marco.person.user_id)
    assert marco.state().open is None


def test_the_same_button_twice_writes_once(marco):
    first = marco.comes("07:28", source=PHONE)
    again = marco.comes("07:29", source=DESKTOP)
    assert (again.written, again.presence.id) == (False, first.presence.id)
    marco.goes("12:02", presence_id=first.presence.id)
    again = marco.goes("12:03", source=PHONE, presence_id=first.presence.id)
    assert not again.written
    [row] = marco.all()
    assert (row.started_at, row.start_source, row.ended_at, row.end_source, row.version) == (
        at("07:28"), PHONE, at("12:02"), DESKTOP, 2,
    )


def test_a_day_has_as_many_presences_as_somebody_comes(marco):
    marco.comes("07:28")
    marco.goes("12:02")
    marco.comes("12:02:40")
    marco.goes("12:02:55")
    marco.comes("12:58")
    assert [(row.started_at, row.ended_at) for row in marco.all()] == [
        (at("07:28"), at("12:02")), (at("12:02"), at("12:02")), (at("12:58"), None),
    ]


@pytest.mark.parametrize(
    ("day", "text"), [(MONDAY, "04:10"), (MONDAY, "12:30"), (MONDAY, "23:59"), (SUNDAY, "10:00")]
)
def test_no_stamp_is_refused_for_the_hour_or_a_day_off(marco, day, text):
    assert marco.comes(text, day).written
    assert (marco.state().hours_today == []) is (day == SUNDAY)


def test_over_midnight_the_end_is_missing_and_the_next_day_starts_anew(marco):
    old = marco.comes("23:59:59").presence
    tuesday = MONDAY + dt.timedelta(days=1)
    marco.it_is("00:00", tuesday)
    state = marco.state()
    assert state.open is None and [row.id for row in state.missing] == [old.id]
    # Left open on the screen, yesterday's button ends nothing: when he went is asked for.
    marco.refused("worktime_not_present", marco.goes, "00:01", tuesday, presence_id=old.id)
    marco.refused("worktime_not_present", marco.goes, "00:01", tuesday)
    new = marco.comes("07:28", tuesday)
    assert new.written and new.presence.id != old.id
    marco.comes("07:28", tuesday + dt.timedelta(days=1))
    assert [row.day for row in marco.state().missing] == [tuesday, MONDAY]


def test_the_day_is_the_local_one(marco):
    """00:30 in Zurich is still the evening before in UTC."""

    assert marco.comes("00:30").presence.day == MONDAY


def test_gehen_without_kommen_is_refused(marco):
    marco.refused("worktime_not_present", marco.goes, "17:00")
    assert marco.all() == []


def test_who_does_not_stamp_has_no_kommen_and_can_still_go(marco):
    marco.comes("07:28", MONDAY)
    add_pattern(marco.db, marco.person, valid_from=MONDAY, stamps=False)
    marco.db.commit()
    state = marco.state()
    assert (state.stamps, state.notice_due) == (False, False) and state.open is not None
    assert marco.goes("17:00").written
    marco.refused("worktime_person_does_not_stamp", marco.comes, "17:30")


def test_before_the_first_pattern_nobody_stamps(marco):
    before = dt.date(2026, 12, 31)
    marco.refused("worktime_person_does_not_stamp", marco.comes, "07:28", before)
    assert not marco.state().stamps
    marco.who["user_id"] = uuid.uuid4()
    marco.refused("worktime_person_does_not_stamp", marco.comes, "07:28")
    marco.refused("worktime_not_present", marco.goes, "07:28")
    assert marco.state() == stamps.StampState(False, None, [], False, [])


def test_somebody_elses_presence_and_the_other_betriebs_are_not_there(marco):
    """The same user in a second Betrieb: another person, who is open there too (Z-RULE-6)."""

    here = marco.comes("07:28").presence
    sister = add_person(marco.db, uuid.uuid4(), marco.person.user_id)
    add_pattern(marco.db, sister)
    marco.who["dealership_id"] = sister.tenant_id
    assert marco.state().open is None
    with pytest.raises(NotFoundError):
        marco.goes("08:00", presence_id=here.id)
    there = marco.comes("08:00")
    assert there.written and there.presence.tenant_id == sister.tenant_id
    marco.db.refresh(here)
    assert here.ended_at is None


def test_an_end_is_never_before_its_start_when_a_clock_lags(marco):
    marco.comes("07:28:02")
    row = marco.goes("07:27:59").presence
    assert (row.ended_at, row.started_at) == (at("07:28"), at("07:28"))


def test_a_stamp_moves_no_version_of_the_person_and_leaves_no_audit_row(marco):
    marco.comes("07:28")
    marco.goes("12:02")
    stamps.notice_seen(marco.db, **marco.who)
    marco.db.commit()
    marco.db.expire_all()
    assert marco.db.get(WorktimePerson, marco.person.id).version == 1
    assert marco.db.scalars(select(AuditEvent)).all() == []


def test_the_notice_is_due_until_it_is_closed_and_the_first_time_is_kept(marco):
    marco.it_is("07:00")
    assert marco.state().notice_due
    stamps.notice_seen(marco.db, **marco.who)
    marco.it_is("08:00")
    stamps.notice_seen(marco.db, **marco.who)
    marco.db.commit()
    assert not marco.state().notice_due
    marco.db.refresh(marco.person)
    assert marco.person.stamp_notice_seen_at == at("07:00")


def test_a_time_entered_by_hand_is_no_stamp(marco):
    with pytest.raises(ValueError, match="no stamp"):
        marco.comes("07:28", source=PresenceSource.ENTERED)
