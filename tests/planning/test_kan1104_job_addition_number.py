"""KAN-1104 (ADR-332 follow-up): a work booking keeps an addition job's number n beside its plain label,
as the caller passes it (`LabelledJob`); the planner composes «Ergänzung n: <label>». Planning never
stores the composed text, refuses a malformed number at the door, and keeps the idempotency body of a
plain job as it was before (a key stored then still replays)."""

from __future__ import annotations

import uuid

import pytest

from app.core.errors import ConflictError
from app.planning import public as planning
from app.planning.models.booking import Booking
from app.planning.services.booking_records import job_body
from tests import planning_support as p


def _addition(number: int | None, label: str = "Bremsen vorne") -> planning.LabelledJob:
    return planning.LabelledJob(id=uuid.uuid4(), label=label, addition_number=number)


def test_the_number_is_stored_beside_the_plain_label_and_read_back(client, db_session):
    shop = p.workshop(client, db_session)

    booked = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1],
                    for_job=_addition(2))

    assert booked.booking.job == planning.LabelledJob(id=booked.booking.job.id, label="Bremsen vorne", addition_number=2)
    row = db_session.get(Booking, booked.booking.id)
    assert (row.job_label, row.job_addition_number) == ("Bremsen vorne", 2)


def test_a_plain_job_reads_no_number(client, db_session):
    shop = p.workshop(client, db_session)

    booked = p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1], for_job=p.job())

    assert booked.booking.job is not None and booked.booking.job.addition_number is None


@pytest.mark.parametrize("number", [0, -1, True])
def test_a_malformed_number_is_the_callers_error_refused_before_anything_is_written(client, db_session, number):
    shop = p.workshop(client, db_session)

    with pytest.raises(ValueError, match="addition number"):
        p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1],
               for_job=_addition(number))
    db_session.rollback()
    assert db_session.query(Booking).count() == 0


def test_a_plain_jobs_idempotency_body_is_unchanged_so_a_key_stored_before_still_replays():
    plain = planning.LabelledId(id=uuid.uuid4(), label="Service")

    assert job_body(plain) == {"id": str(plain.id), "label": "Service"}
    assert job_body(planning.LabelledJob(id=plain.id, label="Service")) == {"id": str(plain.id), "label": "Service"}
    assert job_body(planning.LabelledJob(id=plain.id, label="Service", addition_number=1)) == {
        "id": str(plain.id), "label": "Service", "additionNumber": 1,
    }


def test_a_replay_with_the_same_number_returns_the_booking_and_another_number_reuses_no_key(client, db_session):
    shop = p.workshop(client, db_session)
    job, order, car = _addition(1), p.order(), p.car()

    def book(job: planning.LabelledJob) -> planning.BookingOutcome:
        return p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(10), resources=[shop.lift_1], for_job=job,
                      reference=order, vehicle=car, key="k1")

    first = book(job)
    assert book(job).booking.id == first.booking.id
    with pytest.raises(ConflictError):
        book(planning.LabelledJob(id=job.id, label=job.label, addition_number=2))
    db_session.rollback()
    assert db_session.query(Booking).count() == 1


# --- a clock start puts him into the plan (KAN-814 part 2b): the booking it writes keeps the number --------


def _start(db, shop: p.Workshop, *, person: uuid.UUID, job, reference, vehicle) -> planning.WorkStartOutcome:
    from app.planning.models.resource import Resource

    user_id = db.get(Resource, person).user_id
    assert user_id is not None
    return planning.follow_work_start(
        db, dealership_id=shop.dealership_id, user_id=user_id, reference=reference, job=job, vehicle=vehicle,
        started_at=p.at(8, 7), offered_minutes_left=60, idempotency_key=uuid.uuid4().hex,
    )


def test_a_clock_start_that_enters_him_keeps_the_addition_number(client, db_session):
    shop = p.workshop(client, db_session)
    order, car = p.order(), p.car()
    # The car's work of that day, on the accepted job, holds a workplace; he starts on its addition.
    p.work(db_session, shop, starts_at=p.at(8), ends_at=p.at(10), resources=[shop.lift_1, shop.max],
           reference=order, vehicle=car, for_job=p.job("Bremsen vorne"))

    outcome = _start(db_session, shop, person=shop.lea, job=_addition(3), reference=order, vehicle=car)

    assert outcome.result is planning.WorkStartResult.ENTERED
    assert outcome.booking is not None and outcome.booking.job is not None
    assert (outcome.booking.job.label, outcome.booking.job.addition_number) == ("Bremsen vorne", 3)
    row = db_session.get(Booking, outcome.booking.id)
    assert (row.job_label, row.job_addition_number) == ("Bremsen vorne", 3)


def test_a_clock_start_that_splits_him_out_keeps_the_addition_number(client, db_session):
    shop = p.workshop(client, db_session)
    order, car, job = p.order(), p.car(), _addition(2)
    p.work(db_session, shop, starts_at=p.at(9), ends_at=p.at(11), resources=[shop.lift_1, shop.lea, shop.max],
           reference=order, vehicle=car, for_job=job)

    outcome = _start(db_session, shop, person=shop.lea, job=job, reference=order, vehicle=car)

    assert outcome.result is planning.WorkStartResult.SPLIT_OUT
    row = db_session.get(Booking, outcome.booking.id)
    assert (row.job_label, row.job_addition_number) == ("Bremsen vorne", 2)
