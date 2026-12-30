"""KAN-1874 (ADR-522 (5)): an approved absence warns about a booking and marks what was booked before it «neu
einplanen»; a requested one does neither; nothing is moved. The facts go through planning's own consumer."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import select

from app.core.audit_model import AuditEvent
from app.core.errors import UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.planning import public as planning
from app.planning.consumers import handle_absence_message
from app.planning.models.booking import Booking
from app.planning.models.resource import Resource
from app.planning.services.booking_facts import BOOKING_MARKED_FOR_REPLANNING_EVENT
from tests import planning_support as p
from tests.worktime_support import absence_payload

W, CAUSE = planning.WarningCode, planning.ReplanCause
TUESDAY = p.MONDAY + dt.timedelta(days=1)


@pytest.fixture()
def shop(client, db_session) -> p.Workshop:
    return p.workshop(client, db_session)


def _user(db, person) -> uuid.UUID:
    return db.get(Resource, person).user_id


def _state(db, shop, person, first=p.MONDAY, last=None, *, state="approved", version=1, absence_id=None, **period):
    """One fact of worktime, as planning's consumer takes it. Returns the absence's id."""

    absence_id = absence_id or uuid.uuid4()
    message = OutboxMessage(
        id=uuid.uuid4(), event_type="worktime.absence.changed", tenant_id=shop.dealership_id,
        payload=absence_payload(
            _user(db, person), absence_id, version, state, firstDay=first.isoformat(),
            lastDay=(last or first).isoformat(), **period,
        ),
    )
    handle_absence_message(db, message)
    db.commit()
    db.expire_all()
    return absence_id


def _book(db, shop, *people, start=9, end=10, day=p.MONDAY, lift=None, confirmed=(), **kw) -> planning.BookingRecord:
    return p.work(
        db, shop, starts_at=p.at(start, day=day), ends_at=p.at(end, day=day), resources=[lift or shop.lift_1, *people],
        confirmed=confirmed, **kw,
    ).booking


def _warnings(db, shop, *people, **kw) -> list[tuple[str, str | None]]:
    with pytest.raises(UnprocessableEntityError) as refused:
        _book(db, shop, *people, **kw)
    return [(warning["code"], warning["resourceId"]) for warning in refused.value.details["warnings"]]


def _knowing(shop, *people) -> list[planning.ConfirmedWarning]:
    return [planning.ConfirmedWarning(code=W.PERSON_ABSENT, resource_id=person) for person in people]


def _mark(db, booking) -> tuple | None:
    db.expire_all()
    row = db.get(Booking, booking.id)
    return (row.replan_cause, row.replan_caused_by_resource_id) if row.replan_cause else None


def _facts(db) -> list[OutboxMessage]:
    return list(db.scalars(select(OutboxMessage).where(OutboxMessage.event_type == BOOKING_MARKED_FOR_REPLANNING_EVENT)))


# --- the warning ----------------------------------------------------------------------------------


def test_a_booking_on_an_absent_person_warns_and_is_kept_when_confirmed(db_session, shop):
    _state(db_session, shop, shop.max)
    assert _warnings(db_session, shop, shop.max, shop.lea) == [("person_absent", str(shop.max))]
    kept = _book(db_session, shop, shop.max, confirmed=_knowing(shop, shop.max))
    assert [(w.code, w.resource_id, w.against_booking_id) for w in kept.overruled_warnings] == [
        (W.PERSON_ABSENT, shop.max, None)
    ]
    assert kept.replan is None
    _book(db_session, shop, shop.max, day=TUESDAY)


def test_only_an_approved_absence_warns(db_session, shop):
    for state in ("requested", "refused", "withdrawn"):
        _state(db_session, shop, shop.lea, state=state)
    assert _book(db_session, shop, shop.lea).overruled_warnings == ()


def test_absent_and_outside_the_hours_are_two_warnings(db_session, shop):
    _state(db_session, shop, shop.lea)
    assert _warnings(db_session, shop, shop.lea, start=16, end=18) == [
        ("outside_working_hours", str(shop.lea)), ("person_absent", str(shop.lea)),
    ]


@pytest.mark.parametrize(
    ("period", "free", "taken"),
    [
        # Lea works 07:30-12:00 and 13:00-17:00: her morning ends at 12:00, and touching is not overlapping.
        ({"part": "morning"}, (13, 14), (11, 12)),
        ({"part": "afternoon"}, (11, 12), (13, 14)),
        ({"part": "hours", "startsAt": "09:00:00", "endsAt": "10:00:00"}, (10, 11), (9, 10)),
    ],
)
def test_a_part_of_a_day_takes_that_part_only(db_session, shop, period, free, taken):
    _state(db_session, shop, shop.lea, **period)
    _book(db_session, shop, shop.lea, start=free[0], end=free[1])
    assert _warnings(db_session, shop, shop.lea, start=taken[0], end=taken[1]) == [("person_absent", str(shop.lea))]


def test_a_night_into_an_absent_day_warns_and_one_that_ends_at_its_midnight_does_not(db_session, shop):
    _state(db_session, shop, shop.max, TUESDAY)
    midnight = p.at(0, day=TUESDAY)
    p.work(db_session, shop, starts_at=p.at(22), ends_at=midnight, resources=[shop.lift_1, shop.max])
    with pytest.raises(UnprocessableEntityError) as refused:
        p.work(
            db_session, shop, starts_at=p.at(22), ends_at=midnight + dt.timedelta(minutes=15),
            resources=[shop.lift_2, shop.max],
        )
    assert refused.value.details["codes"] == ["person_absent"]


def test_a_slot_warns_too_and_a_block_never(db_session, shop):
    _state(db_session, shop, shop.max)
    with pytest.raises(UnprocessableEntityError) as refused:
        p.slot(db_session, shop, planning.BookingKind.DROP_OFF, starts_at=p.at(8), reference=p.order(), resources=[shop.max])
    assert refused.value.details["codes"] == ["person_absent"]
    assert p.block(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.max]).booking.overruled_warnings == ()


# --- the marks ------------------------------------------------------------------------------------


def test_an_approved_absence_marks_what_was_booked_and_moves_nothing(db_session, shop):
    hit = _book(db_session, shop, shop.max)
    others = [
        _book(db_session, shop, shop.lea, lift=shop.lift_2),
        _book(db_session, shop, shop.max, day=TUESDAY),
        _book(db_session, shop, start=11, end=12),
    ]
    absence_id = _state(db_session, shop, shop.max)

    assert _mark(db_session, hit) == (CAUSE.PERSON_ABSENT, shop.max)
    row = db_session.get(Booking, hit.id)
    assert (row.starts_at, row.ends_at, row.status, row.version) == (
        hit.starts_at, hit.ends_at, planning.BookingStatus.BOOKED, 2,
    )
    assert [_mark(db_session, other) for other in others] == [None] * 3
    [fact] = _facts(db_session)
    assert (fact.aggregate_id, fact.payload["replan"]["cause"], fact.payload["replan"]["causedByResourceId"]) == (
        hit.id, "person_absent", str(shop.max),
    )
    [audit] = db_session.scalars(select(AuditEvent).where(AuditEvent.action == "marked_for_replanning"))
    assert (audit.entity_id, audit.actor_id, audit.after["replanCause"]) == (hit.id, None, "person_absent")

    # Withdrawn, the mark stays: somebody looks at the booking and decides.
    _state(db_session, shop, shop.max, state="withdrawn", version=2, absence_id=absence_id)
    assert _mark(db_session, hit) == (CAUSE.PERSON_ABSENT, shop.max)


def test_a_requested_absence_marks_only_once_it_is_approved(db_session, shop):
    booked = _book(db_session, shop, shop.max)
    absence_id = _state(db_session, shop, shop.max, state="requested")
    assert _mark(db_session, booked) is None
    _state(db_session, shop, shop.max, version=2, absence_id=absence_id)
    assert _mark(db_session, booked) == (CAUSE.PERSON_ABSENT, shop.max)


def test_a_moved_absence_marks_only_what_it_newly_hits(db_session, shop):
    absence_id = _state(db_session, shop, shop.max)
    monday = _book(db_session, shop, shop.max, confirmed=_knowing(shop, shop.max))
    tuesday = _book(db_session, shop, shop.max, day=TUESDAY)
    _state(db_session, shop, shop.max, p.MONDAY, TUESDAY, version=2, absence_id=absence_id)
    assert (_mark(db_session, monday), _mark(db_session, tuesday)) == (None, (CAUSE.PERSON_ABSENT, shop.max))
    # Cleared by hand and stated again: the same absence is no news.
    row = db_session.get(Booking, tuesday.id)
    row.replan_cause = row.replan_since = row.replan_caused_by_resource_id = None
    db_session.commit()
    _state(db_session, shop, shop.max, p.MONDAY, TUESDAY, version=2, absence_id=absence_id)
    assert _mark(db_session, tuesday) is None


def test_a_booking_made_knowing_of_the_absence_is_not_marked_when_it_is_approved_again(db_session, shop):
    absence_id = _state(db_session, shop, shop.max)
    knowing = _book(db_session, shop, shop.max, confirmed=_knowing(shop, shop.max))
    moved = _book(db_session, shop, shop.max, lift=shop.lift_2, confirmed=_knowing(shop, shop.max))
    planning.move(
        db_session, dealership_id=shop.dealership_id, actor_id=shop.actor_id, booking_id=moved.id,
        expected_version=moved.version, starts_at=p.at(9, day=TUESDAY), idempotency_key=shop.keys(),
    )
    _state(db_session, shop, shop.max, state="requested", version=2, absence_id=absence_id)
    _state(db_session, shop, shop.max, p.MONDAY, TUESDAY, version=3, absence_id=absence_id)
    assert _mark(db_session, knowing) is None
    # Known on Monday says nothing about Tuesday, where it stands now.
    assert _mark(db_session, moved) == (CAUSE.PERSON_ABSENT, shop.max)


def test_a_second_absence_is_news_to_a_booking_made_knowing_of_the_first(db_session, shop):
    _state(db_session, shop, shop.lea, part="morning")
    booked = _book(db_session, shop, shop.lea, start=11, end=14, confirmed=[
        *_knowing(shop, shop.lea), planning.ConfirmedWarning(code=W.OUTSIDE_WORKING_HOURS, resource_id=shop.lea),
    ])
    _state(db_session, shop, shop.lea, part="afternoon")
    assert _mark(db_session, booked) == (CAUSE.PERSON_ABSENT, shop.lea)


def test_an_absence_approved_after_the_known_one_was_withdrawn_is_news(db_session, shop):
    known = _state(db_session, shop, shop.max)
    booked = _book(db_session, shop, shop.max, confirmed=_knowing(shop, shop.max))
    _state(db_session, shop, shop.max, state="withdrawn", version=2, absence_id=known)
    _state(db_session, shop, shop.max)
    assert _mark(db_session, booked) == (CAUSE.PERSON_ABSENT, shop.max)


def test_of_two_absences_known_when_booked_neither_is_news_when_approved_again(db_session, shop):
    _state(db_session, shop, shop.lea, part="morning")
    afternoon = _state(db_session, shop, shop.lea, part="afternoon")
    booked = _book(db_session, shop, shop.lea, start=11, end=14, confirmed=[
        *_knowing(shop, shop.lea), planning.ConfirmedWarning(code=W.OUTSIDE_WORKING_HOURS, resource_id=shop.lea),
    ])
    _state(db_session, shop, shop.lea, state="requested", version=2, absence_id=afternoon, part="afternoon")
    _state(db_session, shop, shop.lea, version=3, absence_id=afternoon, part="afternoon")
    assert _mark(db_session, booked) is None


def test_a_marked_a_released_and_a_past_booking_are_left_alone(db_session, shop):
    p.block(db_session, shop, starts_at=p.at(14), ends_at=p.at(15), resources=[shop.lift_2])
    blocked = _book(db_session, shop, shop.max, start=13, end=14, lift=shop.lift_2)
    p.block(db_session, shop, starts_at=p.at(13), ends_at=p.at(14), resources=[shop.lift_2])
    released = _book(db_session, shop, shop.max)
    planning.release(
        db_session, dealership_id=shop.dealership_id, actor_id=shop.actor_id, booking_id=released.id,
        expected_version=released.version, idempotency_key=shop.keys(),
    )
    long_past = dt.date(2025, 3, 3)
    past = _book(db_session, shop, shop.max, day=long_past)
    _state(db_session, shop, shop.max, long_past, p.MONDAY)
    assert _mark(db_session, blocked)[0] is CAUSE.BLOCKED
    assert (_mark(db_session, released), _mark(db_session, past)) == (None, None)


def test_the_absence_of_somebody_who_is_no_planner_person_marks_nothing(client, db_session, shop):
    other = p.workshop(client, db_session)
    booked = _book(db_session, shop, shop.max)
    for tenant, user_id in ((shop.dealership_id, uuid.uuid4()), (other.dealership_id, _user(db_session, shop.max))):
        payload = absence_payload(user_id, firstDay=p.MONDAY.isoformat(), lastDay=p.MONDAY.isoformat())
        handle_absence_message(
            db_session, OutboxMessage(id=uuid.uuid4(), event_type="worktime.absence.approved", tenant_id=tenant, payload=payload)
        )
        db_session.commit()
    assert _mark(db_session, booked) is None and _facts(db_session) == []


def test_blocks_stay_blocks(db_session, shop):
    """A block entered as «Abwesend» before this is neither turned into an absence nor touched by one."""

    blocked = planning.block(
        db_session, dealership_id=shop.dealership_id, actor_id=shop.actor_id, resource_ids=[shop.max],
        starts_at=p.at(9), ends_at=p.at(10), reason=planning.BlockReason.ABSENT, note="fehlt", idempotency_key=shop.keys(),
    ).booking
    _state(db_session, shop, shop.max)
    [row] = db_session.scalars(select(Booking))
    assert (row.id, row.kind, row.block_reason, row.note, row.version, row.status, row.replan_cause) == (
        blocked.id, planning.BookingKind.BLOCK, planning.BlockReason.ABSENT, "fehlt", 1, planning.BookingStatus.BOOKED, None,
    )
    assert _warnings(db_session, shop, shop.max) == [("person_absent", str(shop.max)), ("resource_blocked", str(shop.max))]


# --- the clock ------------------------------------------------------------------------------------


def _start(db, shop, person, order, job, car, at=None) -> planning.WorkStartOutcome:
    return planning.follow_work_start(
        db, dealership_id=shop.dealership_id, user_id=_user(db, person), reference=order, job=job, vehicle=car,
        started_at=at or p.at(8), offered_minutes_left=60, idempotency_key=shop.keys(),
    )


def test_who_starts_work_although_absent_is_planned_and_his_mark_goes(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    booked = _book(db_session, shop, shop.max, reference=order, for_job=job, vehicle=car)
    _state(db_session, shop, shop.max)
    assert _mark(db_session, booked) == (CAUSE.PERSON_ABSENT, shop.max)

    outcome = _start(db_session, shop, shop.max, order, job, car)

    assert (outcome.result, outcome.booking.replan) == (planning.WorkStartResult.MOVED, None)
    assert [(w.code, w.basis) for w in outcome.booking.overruled_warnings] == [
        (W.PERSON_ABSENT, planning.OverruleBasis.CLOCK_START)
    ]


def test_a_shared_booking_he_leaves_names_the_colleague_who_is_absent_too(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    shared = _book(db_session, shop, shop.lea, shop.max, reference=order, for_job=job, vehicle=car)
    _state(db_session, shop, shop.lea)
    _state(db_session, shop, shop.max)
    since = db_session.get(Booking, shared.id).replan_since
    facts = len(_facts(db_session))

    left = _start(db_session, shop, shop.lea, order, job, car).left

    assert (left.replan.cause, left.replan.caused_by_resource_id, left.replan.since) == (CAUSE.PERSON_ABSENT, shop.max, since)
    assert len(_facts(db_session)) == facts, "the same mark, not a new one"
    audit = db_session.scalar(
        select(AuditEvent).where(AuditEvent.entity_id == shared.id, AuditEvent.action == "update")
    )
    assert [side["replanCausedByResourceId"] for side in (audit.before, audit.after)] == [str(shop.lea), str(shop.max)]


def test_a_shared_booking_he_leaves_names_the_colleague_whose_absence_came_after_the_known_one(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    known = _state(db_session, shop, shop.max)
    _book(
        db_session, shop, shop.lea, shop.max, reference=order, for_job=job, vehicle=car, confirmed=_knowing(shop, shop.max)
    )
    _state(db_session, shop, shop.lea)
    _state(db_session, shop, shop.max, state="withdrawn", version=2, absence_id=known)
    _state(db_session, shop, shop.max)
    assert _start(db_session, shop, shop.lea, order, job, car).left.replan.caused_by_resource_id == shop.max


@pytest.mark.parametrize("knowing", [False, True])
def test_a_shared_booking_he_leaves_is_in_place_again_when_the_others_are_there_or_known_absent(db_session, shop, knowing):
    order, job, car = p.order(), p.job(), p.car()
    if knowing:
        _state(db_session, shop, shop.max)
    shared = _book(
        db_session, shop, shop.lea, shop.max, reference=order, for_job=job, vehicle=car,
        confirmed=_knowing(shop, shop.max) if knowing else (),
    )
    _state(db_session, shop, shop.lea)
    assert _mark(db_session, shared) == (CAUSE.PERSON_ABSENT, shop.lea)
    assert _start(db_session, shop, shop.lea, order, job, car).left.replan is None
