"""KAN-996: opening a service order reads each of its tables once, however many jobs and
positions it holds. Counted with a statement counter on the engine (Postgres lane)."""

from __future__ import annotations

import collections
import re

from sqlalchemy import event

from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
)

# The read's statements for an order on main after KAN-996: the session guard (2), the order,
# its jobs, positions, time to bill, cash rounding, answers, the group's user labels (2), the
# quality checks, the clocked jobs, the workshop status, the no-show refusal (2), the stays,
# the mileage, the bookings and the no-show history; KAN-1005: the lines kept with the answers
# (one read for the whole order). KAN-1103: while a check is offered, whether the reader clocked
# (`qualityCheckSelf`) — one read, not reached here (the work is not done). A new read on the
# path raises this deliberately, never per job or position.
# KAN-872: the Betrieb's read setting, asked once by the module gate (ADR-348).
# KAN-1334 adds two to the order's read on every road: the car's plate (vehicle's register, or a car
# before its VIN its configuration's) and the customer's phone to call (contact's phones) — each once.
# KAN-950 adds one to the order's read on every road: the Stammnummer of the car's record.
# KAN-1389 adds two that are not reached here, each once per order: the jobs' qualifications while a
# job was given needs, and the planner's grid (O6) while a job has neither hours typed nor time sold.
CEILING = 24


def _order(client, db, *, jobs: int, positions: int):
    betrieb = make_betrieb(client, db)
    order = new_order(client, db, betrieb)
    for index in range(jobs):
        order = add_job(client, betrieb, order, name=f"Arbeit {index}")
        job_id = order["jobs"][-1]["id"]
        for _ in range(positions):
            response = add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1", checkNeeded=True))
            assert response.status_code == 201, response.text
            order = response.json()
    # Accepted jobs take the quality-check refusal past its first answer (the labour is counted).
    response = client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={"channel": "phone", "jobs": [{"jobId": job["id"], "result": "accepted"} for job in order["jobs"]]},
        headers=headers(betrieb, if_match=order["version"]),
    )
    assert response.status_code in (200, 201), response.text
    return betrieb, response.json()


def _statements_of_read(client, engine, betrieb, order) -> list[str]:
    statements: list[str] = []

    def record(_conn, _cursor, statement, *_args) -> None:
        statements.append(re.sub(r"\s+", " ", statement))

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb))
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert response.status_code == 200, response.text
    assert len(response.json()["jobs"]) == len(order["jobs"])
    return statements


def test_the_read_of_an_order_does_not_grow_with_its_jobs_and_positions(client, db_session, engine):
    small_betrieb, small = _order(client, db_session, jobs=1, positions=1)
    large_betrieb, large = _order(client, db_session, jobs=4, positions=3)

    few = _statements_of_read(client, engine, small_betrieb, small)
    many = _statements_of_read(client, engine, large_betrieb, large)

    assert len(many) == len(few), "\n".join(many)
    assert len(many) <= CEILING, "\n".join(many)


def test_the_read_of_an_order_asks_no_statement_twice(client, db_session, engine):
    betrieb, order = _order(client, db_session, jobs=3, positions=2)

    statements = _statements_of_read(client, engine, betrieb, order)

    repeated = {text: n for text, n in collections.Counter(statements).items() if n > 1}
    assert repeated == {}, repeated


def test_time_clocked_is_true_on_the_clocked_job_only_and_not_in_another_betrieb(client, db_session):
    # The read asks for every job's clock in one statement (KAN-996): a stopped clock on one job
    # marks that job, not its sibling; a clock row of another Betrieb on the same job id is not
    # counted (the tenant filter of time_clocked_on_job, kept).
    import datetime as dt

    from app.aftersales.models.service_clock import ClockStopCause, ServiceOrderClock
    from app.core.base import utcnow

    betrieb, order = _order(client, db_session, jobs=2, positions=1)
    clocked, other = order["jobs"]
    now = utcnow()
    for tenant_id, job in ((betrieb.id, clocked), (make_betrieb(client, db_session).id, other)):
        db_session.add(ServiceOrderClock(
            tenant_id=tenant_id, service_order_id=order["id"], job_id=job["id"],
            position_id=job["positions"][0]["id"], user_id=betrieb.user_id, user_label="Marco Mechaniker",
            user_label_refreshed_at=now, started_at=now - dt.timedelta(hours=1), stopped_at=now,
            stopped_by=betrieb.user_id, stop_cause=ClockStopCause.BY_PERSON,
        ))
    db_session.commit()

    jobs = client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)).json()["jobs"]

    assert {job["id"]: job["timeClocked"] for job in jobs} == {clocked["id"]: True, other["id"]: False}
