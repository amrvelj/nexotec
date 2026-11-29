"""KAN-814 part 2b: the planner follows the workshop (decisions 43 and 85;
Anto's answers of 2026-11-28 and 2026-11-29) — `planning.public.follow_work_start`
and `end_work_of_job`, the two writes that never refuse."""

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, select

from app.core.audit_model import AuditEvent
from app.core.outbox_model import OutboxMessage
from app.planning import public as planning
from app.planning.models.booking import Booking, OverruledWarning
from app.planning.models.resource import Resource
from tests import planning_support as p

R = planning.WorkStartResult


@pytest.fixture()
def shop(client, db_session) -> p.Workshop:
    return p.workshop(client, db_session)


def _user(db, resource_id: uuid.UUID) -> uuid.UUID:
    resource = db.get(Resource, resource_id)
    assert resource is not None and resource.user_id is not None
    return resource.user_id


def _start(db, shop, *, person, at, reference, job, vehicle, offered=60, key=None) -> planning.WorkStartOutcome:
    return planning.follow_work_start(
        db,
        dealership_id=shop.dealership_id,
        user_id=_user(db, person),
        reference=reference,
        job=job,
        vehicle=vehicle,
        started_at=at,
        offered_minutes_left=offered,
        idempotency_key=key or uuid.uuid4().hex,
    )


def _count(db, model) -> int:
    return db.scalar(select(func.count()).select_from(model))


def _held(record: planning.BookingRecord) -> set[uuid.UUID]:
    return {resource.resource_id for resource in record.resources}


# --- his booking of today moves to the real start -------------------------------------------------


def test_his_own_booking_moves_to_the_start_rounded_down_to_the_grid_and_keeps_its_length(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    booked = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1, shop.lea],
                    reference=order, for_job=job, vehicle=car)

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(8, 7), reference=order, job=job, vehicle=car)

    assert outcome.result is R.MOVED
    assert outcome.booking.id == booked.booking.id
    assert (outcome.booking.starts_at, outcome.booking.ends_at) == (p.at(8), p.at(9))
    assert outcome.booking.version == booked.booking.version + 1
    assert _count(db_session, Booking) == 1
    moved = db_session.scalars(select(OutboxMessage).where(OutboxMessage.event_type == "planning.booking.moved")).all()
    assert [m.aggregate_id for m in moved] == [booked.booking.id]


def test_from_a_shared_booking_only_he_leaves_and_gets_his_own_at_the_same_workplace(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    shared = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(11),
                    resources=[shop.lift_1, shop.lea, shop.max], reference=order, for_job=job, vehicle=car)

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(9, 20), reference=order, job=job, vehicle=car)

    assert outcome.result is R.SPLIT_OUT
    # The colleague's booking keeps its time; it no longer holds Lea.
    assert outcome.left.id == shared.booking.id
    assert (outcome.left.starts_at, outcome.left.ends_at) == (p.at(9), p.at(11))
    assert _held(outcome.left) == {shop.lift_1, shop.max}
    # Lea's own booking: the same workplace, from the real start (on the grid), as long as the shared one.
    assert _held(outcome.booking) == {shop.lift_1, shop.lea}
    assert (outcome.booking.starts_at, outcome.booking.ends_at) == (p.at(9, 15), p.at(11, 15))
    assert outcome.booking.replan is None


# --- without a booking he is put into the plan at the car's workplace ---------------------------


def test_without_a_booking_he_is_entered_at_the_cars_workplace_for_the_offered_time_left(db_session, shop):
    order, car = p.order(), p.car()
    p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_2, shop.max],
           reference=order, for_job=p.job("Bremsen"), vehicle=car)
    service = p.job("Service")

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(9, 5), reference=order, job=service, vehicle=car,
                     offered=50)

    assert outcome.result is R.ENTERED
    assert _held(outcome.booking) == {shop.lift_2, shop.lea}
    assert outcome.booking.job.id == service.id
    # 50 minutes left, rounded up to the 15-minute grid: one hour from 09:00.
    assert (outcome.booking.starts_at, outcome.booking.ends_at) == (p.at(9), p.at(10))


def test_no_time_left_still_enters_one_grid_step(db_session, shop):
    order, car = p.order(), p.car()
    p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_2], reference=order, vehicle=car)
    outcome = _start(db_session, shop, person=shop.lea, at=p.at(9, 30), reference=order, job=p.job(), vehicle=car,
                     offered=-20)
    assert (outcome.booking.starts_at, outcome.booking.ends_at) == (p.at(9, 30), p.at(9, 45))


def test_a_car_without_a_workplace_that_day_puts_nobody_into_the_plan(db_session, shop):
    """Anto, 2026-11-28, answer A: the running clock shows he is busy; the planner counts him free."""

    order, car = p.order(), p.car()
    # The car works the day before only.
    p.work(db_session, shop, starts_at=p.at(9, day=p.MONDAY - dt.timedelta(days=3)),
           ends_at=p.at(10, day=p.MONDAY - dt.timedelta(days=3)), resources=[shop.lift_1], reference=order, vehicle=car)
    before = _count(db_session, Booking)

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(9), reference=order, job=p.job(), vehicle=car)

    assert (outcome.result, outcome.not_planned_because) == (R.NOT_PLANNED, planning.NotPlannedBecause.NO_WORKPLACE_TODAY)
    assert outcome.booking is None
    assert _count(db_session, Booking) == before


def test_a_user_who_is_no_planner_person_is_not_planned(db_session, shop):
    outcome = planning.follow_work_start(
        db_session, dealership_id=shop.dealership_id, user_id=uuid.uuid4(), reference=p.order(), job=p.job(),
        vehicle=p.car(), started_at=p.at(9), offered_minutes_left=60, idempotency_key=uuid.uuid4().hex,
    )
    assert (outcome.result, outcome.not_planned_because) == (R.NOT_PLANNED, planning.NotPlannedBecause.NO_PLANNER_PERSON)


def test_without_a_grid_at_the_workplace_nothing_is_planned_and_nothing_is_refused(db_session, shop):
    order, car = p.order(), p.car()
    p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_2], reference=order, vehicle=car)
    p.set_setting(db_session, shop.dealership_id, "planning.slot_minutes", None)
    p.set_setting(db_session, shop.dealership_id, "planning.grid_minutes", None)
    before = _count(db_session, Booking)

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(9), reference=order, job=p.job(), vehicle=car)

    assert (outcome.result, outcome.not_planned_because) == (R.NOT_PLANNED, planning.NotPlannedBecause.GRID_NOT_SET)
    assert _count(db_session, Booking) == before


# --- never refused: what would be refused is marked; a warning is overruled by the clock start ----


def test_a_workplace_another_car_holds_is_written_and_marked_neu_einplanen(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    mine = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1, shop.lea],
                  reference=order, for_job=job, vehicle=car)
    other = p.work(db_session, shop, starts_at=p.at(8), ends_at=p.at(9), resources=[shop.lift_1])

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(8, 10), reference=order, job=job, vehicle=car)

    assert outcome.result is R.MOVED
    assert (outcome.booking.starts_at, outcome.booking.ends_at) == (p.at(8), p.at(9))
    assert outcome.booking.id == mine.booking.id
    (marked,) = outcome.marked_for_replanning
    assert marked.id == mine.booking.id
    assert marked.replan.cause is planning.ReplanCause.WORKPLACE_TAKEN
    row = db_session.get(Booking, mine.booking.id)
    assert row.replan_caused_by_booking_id == other.booking.id


def test_a_warning_is_overruled_by_the_clock_start_with_his_name_and_one_entry_past_his_hours(db_session, shop):
    """Anto, 2026-11-29: an entry past his working day is one entry, warned and recorded."""

    order, car = p.order(), p.car()
    p.work(db_session, shop, starts_at=p.at(15), ends_at=p.at(16), resources=[shop.lift_2], reference=order, vehicle=car)

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(16, 30), reference=order, job=p.job(), vehicle=car,
                     offered=240)

    assert outcome.result is R.ENTERED
    assert (outcome.booking.starts_at, outcome.booking.ends_at) == (p.at(16, 30), p.at(20, 30))
    (warning,) = outcome.booking.overruled_warnings
    assert warning.code is planning.WarningCode.OUTSIDE_WORKING_HOURS
    assert warning.basis is planning.OverruleBasis.CLOCK_START
    assert warning.overruled_by == _user(db_session, shop.lea)
    assert warning.overruled_by_name == "Lea Meier"
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == outcome.booking.id, AuditEvent.action == "warning_overruled")
    ).one()
    assert audit.after["basis"] == "clock_start"
    assert db_session.scalar(select(OverruledWarning.basis).where(OverruledWarning.booking_id == outcome.booking.id)) \
        is planning.OverruleBasis.CLOCK_START


def test_a_warning_confirmed_at_the_desk_keeps_the_basis_confirmed(db_session, shop):
    from app.core.errors import UnprocessableEntityError

    with pytest.raises(UnprocessableEntityError) as refused:
        p.work(db_session, shop, starts_at=p.at(18), ends_at=p.at(19), resources=[shop.lift_1, shop.lea])
    booked = p.work(db_session, shop, starts_at=p.at(18), ends_at=p.at(19), resources=[shop.lift_1, shop.lea],
                    confirmed=p.shown(refused.value.details))
    (warning,) = booked.booking.overruled_warnings
    assert warning.basis is planning.OverruleBasis.CONFIRMED


def test_a_replayed_start_writes_nothing_again(db_session, shop):
    order, car = p.order(), p.car()
    p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_2], reference=order, vehicle=car)
    job, key = p.job(), uuid.uuid4().hex
    first = _start(db_session, shop, person=shop.lea, at=p.at(9), reference=order, job=job, vehicle=car, key=key)
    again = _start(db_session, shop, person=shop.lea, at=p.at(9), reference=order, job=job, vehicle=car, key=key)
    assert (again.result, again.booking.id) == (first.result, first.booking.id)
    assert _count(db_session, Booking) == 2


# --- the job's last position done ends its work (decision 85) ------------------------------------


def _end(db, shop, *, reference, job, at, key=None) -> planning.WorkEndOutcome:
    return planning.end_work_of_job(
        db, dealership_id=shop.dealership_id, actor_id=shop.actor_id, reference_id=reference.id, job_id=job.id,
        at=at, idempotency_key=key or uuid.uuid4().hex,
    )


def test_work_running_ends_at_the_done_time_later_work_is_released_and_work_over_is_left(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    over = p.work(db_session, shop, starts_at=p.at(7, 30), ends_at=p.at(8), resources=[shop.lift_1],
                  reference=order, for_job=job, vehicle=car)
    running = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(11), resources=[shop.lift_1, shop.lea],
                     reference=order, for_job=job, vehicle=car)
    later = p.work(db_session, shop, starts_at=p.at(13), ends_at=p.at(14), resources=[shop.lift_1],
                   reference=order, for_job=job, vehicle=car)
    other_job = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(11), resources=[shop.lift_1],
                       reference=order, vehicle=car)

    outcome = _end(db_session, shop, reference=order, job=job, at=p.at(10, 5))

    assert [(r.id, r.starts_at, r.ends_at) for r in outcome.ended] == [(running.booking.id, p.at(9), p.at(10, 15))]
    assert [(r.id, r.status) for r in outcome.released] == [(later.booking.id, planning.BookingStatus.RELEASED)]
    assert db_session.get(Booking, over.booking.id).ends_at == p.at(8).astimezone(dt.UTC)
    assert db_session.get(Booking, other_job.booking.id).ends_at == p.at(11).astimezone(dt.UTC)


def test_ending_clears_neu_einplanen_and_a_replay_writes_nothing_again(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    running = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(11), resources=[shop.lift_1],
                     reference=order, for_job=job, vehicle=car)
    p.block(db_session, shop, starts_at=p.at(10), ends_at=p.at(12), resources=[shop.lift_1])
    assert db_session.get(Booking, running.booking.id).replan_cause is planning.ReplanCause.BLOCKED

    key = uuid.uuid4().hex
    first = _end(db_session, shop, reference=order, job=job, at=p.at(9, 30), key=key)
    again = _end(db_session, shop, reference=order, job=job, at=p.at(9, 30), key=key)

    (ended,) = first.ended
    assert (ended.ends_at, ended.replan) == (p.at(9, 30), None)
    assert [r.id for r in again.ended] == [running.booking.id]
    assert db_session.get(Booking, running.booking.id).version == ended.version


# --- review of part 2b: every refusal and shape fault becomes a mark; ending never raises ----------


def _deactivate(db, shop, resource_id) -> None:
    from app.planning.services import resources as resource_service

    resource = resource_service.get_resource_or_404(db, dealership_id=shop.dealership_id, resource_id=resource_id)
    resource_service.change_resource(
        db, dealership_id=shop.dealership_id, resource_id=resource_id, expected_version=resource.version,
        actor_id=shop.actor_id, changes={"is_active": False},
    )
    db.commit()


def _move_elsewhere(db, shop, resource_id) -> None:
    from app.planning.services import resources as resource_service
    from app.platform.organisation.models.dealership import Location

    branch = Location(tenant_id=shop.dealership_id, code="WIN", name="Filiale Winterthur", is_active=True)
    db.add(branch)
    db.commit()
    resource = resource_service.get_resource_or_404(db, dealership_id=shop.dealership_id, resource_id=resource_id)
    resource_service.change_resource(
        db, dealership_id=shop.dealership_id, resource_id=resource_id, expected_version=resource.version,
        actor_id=shop.actor_id, changes={"location_id": branch.id},
    )
    db.commit()


def test_the_car_at_another_workplace_at_that_time_is_marked_not_refused(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    mine = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1, shop.lea],
                  reference=order, for_job=job, vehicle=car)
    there = p.work(db_session, shop, starts_at=p.at(8), ends_at=p.at(9), resources=[shop.lift_2],
                   reference=order, vehicle=car)

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(8, 10), reference=order, job=job, vehicle=car)

    assert outcome.result is R.MOVED
    (marked,) = outcome.marked_for_replanning
    assert (marked.id, marked.replan.cause, marked.replan.caused_by_booking_id) == (
        mine.booking.id, planning.ReplanCause.CAR_AT_ANOTHER_WORKPLACE, there.booking.id,
    )
    # One version step for the move and its mark together.
    assert marked.version == mine.booking.version + 1


def test_the_same_person_twice_on_the_job_is_marked_not_refused(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    first = p.work(db_session, shop, starts_at=p.at(8), ends_at=p.at(10), resources=[shop.lift_1, shop.lea],
                   reference=order, for_job=job, vehicle=car)
    later = p.work(db_session, shop, starts_at=p.at(10), ends_at=p.at(11), resources=[shop.lift_1, shop.lea],
                   reference=order, for_job=job, vehicle=car)

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(9, 50), reference=order, job=job, vehicle=car)

    assert (outcome.result, outcome.booking.id) == (R.MOVED, first.booking.id)
    assert (outcome.booking.starts_at, outcome.booking.ends_at) == (p.at(9, 45), p.at(11, 45))
    (marked,) = outcome.marked_for_replanning
    assert (marked.replan.cause, marked.replan.caused_by_booking_id) == (
        planning.ReplanCause.PERSON_TWICE_ON_JOB, later.booking.id,
    )


def test_a_booking_on_a_deactivated_workplace_keeps_its_mark_when_it_moves(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    mine = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1, shop.lea],
                  reference=order, for_job=job, vehicle=car)
    _deactivate(db_session, shop, shop.lift_1)

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(9, 5), reference=order, job=job, vehicle=car)

    assert (outcome.result, outcome.booking.id) == (R.MOVED, mine.booking.id)
    assert (outcome.booking.replan.cause, outcome.booking.replan.caused_by_resource_id) == (
        planning.ReplanCause.RESOURCE_DEACTIVATED, shop.lift_1,
    )


def test_his_own_split_out_booking_is_marked_when_he_works_at_another_location(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(11), resources=[shop.lift_1, shop.lea, shop.max],
           reference=order, for_job=job, vehicle=car)
    _move_elsewhere(db_session, shop, shop.lea)

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(9, 20), reference=order, job=job, vehicle=car)

    assert outcome.result is R.SPLIT_OUT
    assert (outcome.booking.replan.cause, outcome.booking.replan.caused_by_resource_id) == (
        planning.ReplanCause.RESOURCE_MOVED, shop.lea,
    )
    # The colleagues' booking no longer holds her: the mark that named her is gone from it.
    assert outcome.left.replan is None


def test_no_entry_is_made_on_a_deactivated_workplace_nor_at_another_location(db_session, shop):
    order, car = p.order(), p.car()
    p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_2], reference=order, vehicle=car)
    _deactivate(db_session, shop, shop.lift_2)
    before = _count(db_session, Booking)
    outcome = _start(db_session, shop, person=shop.lea, at=p.at(9), reference=order, job=p.job(), vehicle=car)
    assert (outcome.result, outcome.not_planned_because) == (R.NOT_PLANNED, planning.NotPlannedBecause.WORKPLACE_INACTIVE)

    other_car = p.car("Audi A3")
    p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1], reference=order,
           vehicle=other_car)
    _move_elsewhere(db_session, shop, shop.lea)
    outcome = _start(db_session, shop, person=shop.lea, at=p.at(9), reference=order, job=p.job(), vehicle=other_car)
    assert (outcome.result, outcome.not_planned_because) == (R.NOT_PLANNED, planning.NotPlannedBecause.OTHER_LOCATION)
    assert _count(db_session, Booking) == before + 1


def test_a_replayed_start_publishes_and_audits_nothing_again(db_session, shop):
    order, car = p.order(), p.car()
    p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_2], reference=order, vehicle=car)
    job, key = p.job(), uuid.uuid4().hex
    _start(db_session, shop, person=shop.lea, at=p.at(9), reference=order, job=job, vehicle=car, key=key)
    facts, audits = _count(db_session, OutboxMessage), _count(db_session, AuditEvent)
    _start(db_session, shop, person=shop.lea, at=p.at(9), reference=order, job=job, vehicle=car, key=key)
    assert (_count(db_session, OutboxMessage), _count(db_session, AuditEvent)) == (facts, audits)


def test_ending_never_raises_with_a_person_at_another_location(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    running = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(11), resources=[shop.lift_1, shop.max],
                     reference=order, for_job=job, vehicle=car)
    _move_elsewhere(db_session, shop, shop.max)

    outcome = _end(db_session, shop, reference=order, job=job, at=p.at(10, 5))

    assert [(r.id, r.ends_at) for r in outcome.ended] == [(running.booking.id, p.at(10, 15))]


def test_ending_never_raises_without_a_grid_and_ends_at_the_done_time(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    running = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(11), resources=[shop.lift_1],
                     reference=order, for_job=job, vehicle=car)
    p.set_setting(db_session, shop.dealership_id, "planning.slot_minutes", None)
    p.set_setting(db_session, shop.dealership_id, "planning.grid_minutes", None)

    outcome = _end(db_session, shop, reference=order, job=job, at=p.at(10, 7))

    assert [(r.id, r.ends_at) for r in outcome.ended] == [(running.booking.id, p.at(10, 7))]


def test_the_start_is_placed_on_the_workplaces_grid_not_the_persons(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    mine = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1, shop.lea],
                  reference=order, for_job=job, vehicle=car)
    _move_elsewhere(db_session, shop, shop.lea)
    from app.platform.organisation.models.dealership import Location

    branch = db_session.scalar(select(Location.id).where(Location.code == "WIN"))
    p.set_setting(db_session, shop.dealership_id, "planning.grid_minutes", 10, location_id=branch)

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(8, 47), reference=order, job=job, vehicle=car)

    assert (outcome.result, outcome.booking.id) == (R.MOVED, mine.booking.id)
    # The lift's location has the 15-minute grid: 08:47 → 08:45, never the branch's 08:40.
    assert outcome.booking.starts_at == p.at(8, 45)


def test_a_start_at_a_deactivated_location_leaves_the_planner_as_it_is(db_session, shop):
    from sqlalchemy import update

    from app.platform.organisation.models.dealership import Location

    order, job, car = p.order(), p.job(), p.car()
    mine = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1, shop.lea],
                  reference=order, for_job=job, vehicle=car)
    db_session.execute(update(Location).where(Location.id == shop.location_id).values(is_active=False))
    db_session.commit()

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(8, 10), reference=order, job=job, vehicle=car)

    assert (outcome.result, outcome.not_planned_because) == (R.NOT_PLANNED, planning.NotPlannedBecause.LOCATION_INACTIVE)
    assert db_session.get(Booking, mine.booking.id).starts_at == p.at(9).astimezone(dt.UTC)


def test_a_second_start_with_the_same_mark_keeps_it_since_when_it_stood(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    mine = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1, shop.lea],
                  reference=order, for_job=job, vehicle=car)
    p.work(db_session, shop, starts_at=p.at(8), ends_at=p.at(9), resources=[shop.lift_1])
    first = _start(db_session, shop, person=shop.lea, at=p.at(8, 10), reference=order, job=job, vehicle=car)
    since = first.booking.replan.since
    marked_facts = select(func.count()).select_from(OutboxMessage).where(
        OutboxMessage.event_type == "planning.booking.marked_for_replanning"
    )
    facts = db_session.scalar(marked_facts)

    again = _start(db_session, shop, person=shop.lea, at=p.at(8, 12), reference=order, job=job, vehicle=car)

    assert (again.booking.id, again.booking.replan.cause, again.booking.replan.since) == (
        mine.booking.id, planning.ReplanCause.WORKPLACE_TAKEN, since,
    )
    assert again.marked_for_replanning == ()
    assert db_session.scalar(marked_facts) == facts


def test_a_desks_blocked_mark_stays_while_the_block_still_hits_the_moved_booking(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    mine = p.work(db_session, shop, starts_at=p.at(10), ends_at=p.at(11), resources=[shop.lift_1, shop.lea],
                  reference=order, for_job=job, vehicle=car)
    block = p.block(db_session, shop, starts_at=p.at(9), ends_at=p.at(12), resources=[shop.lift_1])
    marked = db_session.get(Booking, mine.booking.id)
    since = marked.replan_since

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(9, 30), reference=order, job=job, vehicle=car)

    assert outcome.booking.replan.cause is planning.ReplanCause.BLOCKED
    assert outcome.booking.replan.caused_by_booking_id == block.booking.id
    assert outcome.booking.replan.since == since


def test_a_blocked_mark_goes_when_the_move_leaves_the_block(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    mine = p.work(db_session, shop, starts_at=p.at(10), ends_at=p.at(11), resources=[shop.lift_1, shop.lea],
                  reference=order, for_job=job, vehicle=car)
    p.block(db_session, shop, starts_at=p.at(10), ends_at=p.at(12), resources=[shop.lift_1])
    assert db_session.get(Booking, mine.booking.id).replan_cause is planning.ReplanCause.BLOCKED

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(8, 30), reference=order, job=job, vehicle=car)

    assert (outcome.booking.starts_at, outcome.booking.ends_at) == (p.at(8, 30), p.at(9, 30))
    assert outcome.booking.replan is None


def test_without_work_at_the_start_he_is_entered_at_the_cars_nearest_workplace_that_day(db_session, shop):
    order, car = p.order(), p.car()
    p.work(db_session, shop, starts_at=p.at(7, 30), ends_at=p.at(8), resources=[shop.lift_1], reference=order,
           vehicle=car)
    p.work(db_session, shop, starts_at=p.at(13), ends_at=p.at(14), resources=[shop.lift_2], reference=order,
           vehicle=car)

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(12), reference=order, job=p.job(), vehicle=car)

    # 13:00 is one hour away, 08:00 four: the car stands at Bühne 2 nearest the start.
    assert outcome.result is R.ENTERED
    assert _held(outcome.booking) == {shop.lift_2, shop.lea}


# --- re-review of part 2b: the outside-slot keep, the reference type, the precedence of a still-true mark ---


def _outside_marked(db, shop):
    order, job, car = p.order(), p.job(), p.car()
    drop_off = p.slot(db, shop, planning.BookingKind.DROP_OFF, starts_at=p.at(8), reference=order, resources=[shop.max])
    mine = p.work(db, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1, shop.lea],
                  reference=order, for_job=job, vehicle=car)
    planning.move(db, dealership_id=shop.dealership_id, actor_id=shop.actor_id, booking_id=drop_off.booking.id,
                  expected_version=1, starts_at=p.at(9, 30), idempotency_key=shop.keys())
    row = db.get(Booking, mine.booking.id)
    db.refresh(row)
    assert row.replan_cause is planning.ReplanCause.OUTSIDE_DROP_OFF_PICK_UP
    return order, job, car, drop_off, mine, row.replan_since


def test_an_outside_slot_mark_stays_while_the_moved_work_is_still_outside(db_session, shop):
    order, job, car, drop_off, _mine, since = _outside_marked(db_session, shop)
    out = _start(db_session, shop, person=shop.lea, at=p.at(9, 20), reference=order, job=job, vehicle=car)
    assert out.result is R.MOVED
    assert (out.booking.starts_at, out.booking.ends_at) == (p.at(9, 15), p.at(10, 15))
    assert (out.booking.replan.cause, out.booking.replan.caused_by_booking_id, out.booking.replan.since) == (
        planning.ReplanCause.OUTSIDE_DROP_OFF_PICK_UP, drop_off.booking.id, since,
    )
    assert out.marked_for_replanning == ()


def test_an_outside_slot_mark_goes_when_the_move_leaves_the_slot(db_session, shop):
    order, job, car, _drop_off, _mine, _since = _outside_marked(db_session, shop)
    out = _start(db_session, shop, person=shop.lea, at=p.at(10, 5), reference=order, job=job, vehicle=car)
    assert (out.booking.starts_at, out.booking.ends_at) == (p.at(10), p.at(11))
    assert out.booking.replan is None


def test_the_reference_type_is_checked_as_book_does(db_session, shop):
    bad = planning.Reference(type="order", id=p.order().id, label="x")
    with pytest.raises(ValueError, match="is not"):
        _start(db_session, shop, person=shop.lea, at=p.at(9), reference=bad, job=p.job(), vehicle=p.car())


def test_a_desks_still_true_mark_outranks_a_refusal_the_move_runs_into(db_session, shop):
    order, job, car = p.order(), p.job(), p.car()
    mine = p.work(db_session, shop, starts_at=p.at(10), ends_at=p.at(11), resources=[shop.lift_1, shop.lea],
                  reference=order, for_job=job, vehicle=car)
    block = p.block(db_session, shop, starts_at=p.at(8), ends_at=p.at(12), resources=[shop.lift_1])
    since = db_session.get(Booking, mine.booking.id).replan_since
    p.work(db_session, shop, starts_at=p.at(8), ends_at=p.at(9), resources=[shop.lift_1],
           confirmed=[planning.ConfirmedWarning(code=planning.WarningCode.RESOURCE_BLOCKED, resource_id=shop.lift_1,
                                                against_booking_id=block.booking.id)])

    outcome = _start(db_session, shop, person=shop.lea, at=p.at(8, 10), reference=order, job=job, vehicle=car)

    # Moved to 08:00–09:00: another car holds the lift, and the block still hits it — the desk's mark stays.
    assert (outcome.booking.replan.cause, outcome.booking.replan.caused_by_booking_id, outcome.booking.replan.since) == (
        planning.ReplanCause.BLOCKED, block.booking.id, since,
    )
