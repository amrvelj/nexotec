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
