"""KAN-1039: a service order's writes and its billing read share what one request has read —
recording the desk's answers, adding a position and reading «Verrechnung» ask each table once, however many jobs and positions the order
holds, and no SELECT is sent twice in one request. Counted with a statement counter on the
engine (Postgres lane), as KAN-996's test does for the order's read."""

from __future__ import annotations

import collections
import re
import uuid

import pytest
from sqlalchemy import event

from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.services import billing
from app.core.auth import AccessRole
from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
)
from tests.identity_support import create_user

SMALL = (1, 1)
LARGE = (3, 3)

# The SELECTs of `POST …/answers` on main after KAN-1039: the session guard (2), the order under
# its lock, its jobs, positions, answers, checks and stays (once, before the first answer), the
# running clock and the projection row (the workshop status, once after the last answer), then
# the order's read: the order's status, time to bill, cash rounding, the answers' lines, the
# group's user labels (2), the clocked jobs, the no-show refusal (2), the mileage, the bookings,
# the no-show history. A new read on the path raises this deliberately, never per job or position.
# KAN-872 adds one on every road: the Betrieb's read setting, asked once by the module gate (ADR-348).
# KAN-1334 adds two to the order's read on every road: the car's plate (vehicle's register, or a car
# before its VIN its configuration's) and the customer's phone to call (contact's phones) — each once.
# KAN-950 adds one to the order's read on every road: the Stammnummer of the car's record.
# KAN-950 adds one more on this road, whose car has not come: whether a live drop-off or work plans the
# order (`order_bookings.is_planned`), asked once with the workshop status; never once the car came.
# KAN-1389: the order's read's two conditional reads (`test_kan996_order_read_statements.py`), not reached here.
ANSWERS_SELECT_CEILING = 27
# KAN-1072: the same write when the answers decline — the above and the order's bookings in the
# planner (`planning.public.bookings_of_reference`), read once for every declined job. Before, each
# declined job read them twice, and the clocked jobs were asked twice: 25 SELECTs at one job, 29 at three.
# KAN-1005 PR-6 adds one: the open copies asking a change of the declined jobs' lines, withdrawn in one read.
DECLINES_SELECT_CEILING = ANSWERS_SELECT_CEILING + 2
# What each answered job writes, on its own because the history row flushes (`app/core/audit.py`,
# preserved): the order's version step, the job's state, its answer, the answer's lines and its
# history row. One row set per job is the answer itself, not a repeated read.
WRITES_PER_ANSWERED_JOB = 5
# The SELECTs of `POST …/jobs/{jobId}/positions` (an accepted job: since KAN-1005 PR-6 its last yes,
# its open «Ergänzung» and the order's highest addition number are read too) after KAN-1039:
# the session guard (2), the order under its lock, the job, its running clocks (check 6), the last
# sort index, the category, the time unit, the Betrieb's VAT rate, the rate (category, agreement,
# rate), the order's rows once after the position is in (jobs, positions, answers, checks, stays),
# the running clock and the projection row, then the order's read (as above, with the running
# clocks of the waiting jobs).
# KAN-1005 PR-6 raises it by six on this road: the job's last yes, the lines kept with it and the
# changed lines accepted since (what the customer agreed to), its open «Ergänzung», the order's
# highest addition number and next job sort index (the new «Ergänzung») — each once, never per
# job or position.
# KAN-872 adds one on every road: the Betrieb's read setting, asked once by the module gate (ADR-348).
# KAN-1334 adds two to the order's read on every road: the car's plate (vehicle's register, or a car
# before its VIN its configuration's) and the customer's phone to call (contact's phones) — each once.
# KAN-950 adds one to the order's read on every road: the Stammnummer of the car's record.
# KAN-950 adds one more on this road, whose car has not come: whether a live drop-off or work plans the
# order (`order_bookings.is_planned`), asked once with the workshop status; never once the car came.
POSITION_SELECT_CEILING = 43
# The statements of `GET …/billing` after KAN-1039 (all SELECTs): the session guard (2), the order,
# its rows once (jobs, positions, answers, checks, stays), the billing step, the clocks and the
# chosen times of its labour by time, the cash rounding, the running clock, the payment terms
# (the invoice recipient, the Betrieb's default) and the package. A check on the order adds one
# (a clock started after it). KAN-964 criterion 7 adds one: the invoice recipient's addresses
# (D2 = A, the «keine Adresse» warning), read once whatever the order holds.
# KAN-872 adds one on every road: the Betrieb's read setting, asked once by the module gate (ADR-348).
BILLING_CEILING = 18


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
    return betrieb, order


def _answer(client, betrieb, order):
    return client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={"channel": "phone", "jobs": [{"jobId": job["id"], "result": "accepted"} for job in order["jobs"]]},
        headers=headers(betrieb, if_match=order["version"]),
    )


def _counted(engine, call):
    statements: list[str] = []

    def record(_conn, _cursor, statement, *_args) -> None:
        statements.append(re.sub(r"\s+", " ", statement).strip())

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = call()
    finally:
        event.remove(engine, "before_cursor_execute", record)
    return statements, response


def _selects(statements: list[str]) -> list[str]:
    return [s for s in statements if s.startswith("SELECT")]


def _repeated_selects(statements: list[str]) -> dict[str, int]:
    return {text: n for text, n in collections.Counter(_selects(statements)).items() if n > 1}


def _record_answers(client, db, engine, size) -> list[str]:
    jobs, positions = size
    betrieb, order = _order(client, db, jobs=jobs, positions=positions)
    statements, response = _counted(engine, lambda: _answer(client, betrieb, order))
    assert response.status_code == 201, response.text
    assert [job["answerState"] for job in response.json()["jobs"]] == ["accepted"] * jobs
    return statements


def test_recording_answers_reads_each_table_once_however_many_jobs_and_positions(client, db_session, engine):
    few = _record_answers(client, db_session, engine, SMALL)
    many = _record_answers(client, db_session, engine, LARGE)

    assert len(_selects(many)) == len(_selects(few)), "\n".join(_selects(many))
    assert len(_selects(many)) <= ANSWERS_SELECT_CEILING, "\n".join(_selects(many))
    writes_few, writes_many = len(few) - len(_selects(few)), len(many) - len(_selects(many))
    assert writes_many - writes_few == (LARGE[0] - SMALL[0]) * WRITES_PER_ANSWERED_JOB, "\n".join(many)


def test_recording_answers_asks_no_select_twice(client, db_session, engine):
    statements = _record_answers(client, db_session, engine, LARGE)

    assert _repeated_selects(statements) == {}


# --- KAN-1072: the same write when the answers decline -----------------------------------------------


def _decline(client, betrieb, order):
    return client.post(
        f"/v1/service-orders/{order['id']}/answers",
        json={
            "channel": "phone",
            "jobs": [{"jobId": job["id"], "result": "declined", "note": "Macht es selbst"} for job in order["jobs"]],
        },
        headers=headers(betrieb, if_match=order["version"]),
    )


def _record_declines(client, db, engine, size) -> list[str]:
    jobs, positions = size
    betrieb, order = _order(client, db, jobs=jobs, positions=positions)
    statements, response = _counted(engine, lambda: _decline(client, betrieb, order))
    assert response.status_code == 201, response.text
    assert [job["answerState"] for job in response.json()["jobs"]] == ["declined"] * jobs
    return statements


def test_recording_answers_that_decline_reads_each_table_once_however_many_jobs(client, db_session, engine):
    """KAN-1072: the planner's bookings are read once for every declined job (`booking_releases.
    OrderBookings`), and the clocked jobs once for the write and its read. Before, each declined
    job read `planning_booking` twice (`decide`, `kept_started`) and the clocked jobs were asked
    again by the read: 25 SELECTs at one job, 29 at three; now 23 at both. Counted without bookings: a decided release is carried out after the commit, each on
    a session of its own (KAN-812), which this request does not count against."""

    few = _record_declines(client, db_session, engine, SMALL)
    many = _record_declines(client, db_session, engine, LARGE)

    assert len(_selects(many)) == len(_selects(few)), "\n".join(_selects(many))
    assert len(_selects(many)) <= DECLINES_SELECT_CEILING, "\n".join(_selects(many))


def test_recording_answers_that_decline_asks_no_select_twice(client, db_session, engine):
    statements = _record_declines(client, db_session, engine, LARGE)

    assert _repeated_selects(statements) == {}


# --- POST …/jobs/{jobId}/positions ------------------------------------------------------------------


def _add_position(client, db, engine, size, *, accepted: bool) -> list[str]:
    jobs, positions = size
    betrieb, order = _order(client, db, jobs=jobs, positions=positions)
    if accepted:
        # The job was accepted at its price: the new position is an asked addition and opens the
        # job's «Ergänzung 1» (KAN-1005 PR-6, check 136) — the path's longest road.
        response = _answer(client, betrieb, order)
        assert response.status_code == 201, response.text
        order = response.json()
    job_id = order["jobs"][-1]["id"]
    statements, response = _counted(
        engine,
        lambda: add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1", checkNeeded=True)),
    )
    assert response.status_code == 201, response.text
    job = response.json()["jobs"][-1]
    if accepted:
        assert (job["additionOfJobId"], job["additionNumber"]) == (job_id, 1)
        assert (len(job["positions"]), job["answerState"]) == (1, "waiting")
    else:
        assert (len(job["positions"]), job["answerState"]) == (positions + 1, "draft")
    return statements



@pytest.mark.parametrize("accepted", [False, True], ids=["draft_job", "accepted_job_gets_an_addition"])
def test_adding_a_position_reads_each_table_once_however_many_jobs_and_positions(
    client, db_session, engine, accepted
):
    few = _add_position(client, db_session, engine, SMALL, accepted=accepted)
    many = _add_position(client, db_session, engine, LARGE, accepted=accepted)

    assert len(many) == len(few), "\n".join(many)
    assert len(_selects(many)) <= POSITION_SELECT_CEILING, "\n".join(_selects(many))


@pytest.mark.parametrize("accepted", [False, True], ids=["draft_job", "accepted_job_gets_an_addition"])
def test_adding_a_position_asks_no_select_twice(client, db_session, engine, accepted):
    statements = _add_position(client, db_session, engine, LARGE, accepted=accepted)

    assert _repeated_selects(statements) == {}


# --- GET …/billing --------------------------------------------------------------------------------


def _read_billing(client, db, engine, size) -> list[str]:
    jobs, positions = size
    betrieb, order = _order(client, db, jobs=jobs, positions=positions)
    response = _answer(client, betrieb, order)
    assert response.status_code == 201, response.text
    statements, response = _counted(
        engine, lambda: client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb))
    )
    assert response.status_code == 200, response.text
    assert len(response.json()["times"]) == jobs * positions
    return statements


def test_the_billing_read_reads_each_table_once_however_many_jobs_and_positions(client, db_session, engine):
    few = _read_billing(client, db_session, engine, SMALL)
    many = _read_billing(client, db_session, engine, LARGE)

    assert len(many) == len(few), "\n".join(many)
    assert len(many) <= BILLING_CEILING, "\n".join(many)


def test_the_billing_read_asks_no_select_twice(client, db_session, engine):
    statements = _read_billing(client, db_session, engine, LARGE)

    assert _repeated_selects(statements) == {}


def test_the_history_of_an_added_position_keeps_it_as_entered(client, db_session):
    """Sharing the order's rows must not change what the history says (KAN-1039 review): the
    «position added» row holds the values as entered, as before KAN-1039."""

    import uuid

    from sqlalchemy import select

    from app.core.audit_model import AuditEvent

    betrieb, order = _order(client, db_session, jobs=1, positions=0)
    response = add_position(
        client, betrieb, order, order["jobs"][0]["id"],
        **labour_by_time(betrieb, "1", checkNeeded=True),
    )
    assert response.status_code == 201, response.text
    (event,) = db_session.scalars(
        select(AuditEvent).where(
            AuditEvent.entity_id == uuid.UUID(order["id"]), AuditEvent.action == "service_order_position_added"
        )
    ).all()
    # As before KAN-1039 (measured on 642e45dc): the time as typed, the proposed rate as proposed.
    assert (event.after["time"], event.after["unitPrice"]) == ("1", "150.0000")


# --- POST …/ready-for-billing (KAN-1099) -----------------------------------------------------------

# The SELECTs of `POST …/ready-for-billing` after KAN-1099 (42, whatever the order holds): the
# session guard (2) and the order under its lock; «Rechnungsbereit» itself (19) — the order's rows
# once (jobs, positions, answers, checks, stays), the billing step, the clocks and chosen times of
# its labour by time, the cash rounding, the invoice recipient and its addresses (one read,
# KAN-1098), the Betrieb's default terms, the two clock questions of the workshop status, the car's
# summary, its current plate (KAN-964 PR-3, D4 = A; the in-house read on Vehicle's own session), the
# earlier package, the clocks' latest end for the work date and the status row; then
# the route's answer, the billing read of the frozen order after the commit (20): the order and its review again
# (the order now frozen), the package versions, their withdrawals and invoices, and the people's
# names. Before KAN-1099: 48 — the order's rows read again for the stays' mileage, again for the
# status refresh, and the invoice recipient again for the package's label.
# KAN-872 adds one on every road: the Betrieb's read setting, asked once by the module gate (ADR-348).
READY_FOR_BILLING_CEILING = 43


def _ready_order(client, db, *, jobs: int, positions: int):
    """An order of `jobs` × `positions` labour positions by time, accepted, the car here, each
    position clocked and done by the technician, the check passed and each offered time chosen to bill."""

    betrieb, order = _order(client, db, jobs=jobs, positions=positions)
    response = _answer(client, betrieb, order)
    assert response.status_code == 201, response.text
    order = response.json()
    response = client.post(f"/v1/service-orders/{order['id']}/arrival", json={"mileage": 42_000},
                           headers=headers(betrieb, if_match=order["version"]))
    assert response.status_code == 201, response.text
    tech = create_user(client, str(betrieb.id), firstName="Marco", lastName="Mechaniker", role="technician",
                       accessRoles=["technician"], isDealerManager=False)["id"]
    position_ids = [p["id"] for job in order["jobs"] for p in job["positions"]]
    for position_id in position_ids:
        tech_headers = headers(betrieb, AccessRole.TECHNICIAN, user_id=uuid.UUID(tech))
        response = client.post(f"/v1/technician/positions/{position_id}/clock", json={}, headers=tech_headers)
        assert response.status_code == 201, response.text
        version = client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)).json()["version"]
        response = client.post(f"/v1/technician/positions/{position_id}/done", json={},
                               headers=headers(betrieb, AccessRole.TECHNICIAN, user_id=uuid.UUID(tech), if_match=version))
        assert response.status_code == 200, response.text
    # The positions need a check (`_order`): the advisor, who clocked nothing, passes it.
    version = client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)).json()["version"]
    response = client.post(f"/v1/service-orders/{order['id']}/quality-checks", json={"passed": True},
                           headers=headers(betrieb, if_match=version))
    assert response.status_code == 201, response.text
    for position_id in position_ids:
        version = client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)).json()["version"]
        response = client.put(f"/v1/service-orders/{order['id']}/positions/{position_id}/time-to-bill",
                              json={"choice": "offered"}, headers=headers(betrieb, if_match=version))
        assert response.status_code == 200, response.text
    return betrieb, order


def _make_ready(client, db, engine, size) -> list[str]:
    jobs, positions = size
    betrieb, order = _ready_order(client, db, jobs=jobs, positions=positions)
    billing = client.get(f"/v1/service-orders/{order['id']}/billing", headers=headers(betrieb)).json()
    assert billing["stops"] == [], billing["stops"]
    statements, response = _counted(
        engine,
        lambda: client.post(f"/v1/service-orders/{order['id']}/ready-for-billing", json={},
                            headers=headers(betrieb, if_match=billing["version"])),
    )
    assert response.status_code == 201, response.text
    assert response.json()["package"]["vehicleMileage"] == 42_000
    return statements


def test_ready_for_billing_reads_each_table_once_however_many_jobs_and_positions(client, db_session, engine):
    few = _make_ready(client, db_session, engine, SMALL)
    many = _make_ready(client, db_session, engine, LARGE)

    assert len(_selects(many)) == len(_selects(few)), "\n".join(_selects(many))
    assert len(_selects(many)) <= READY_FOR_BILLING_CEILING, "\n".join(_selects(many))


def test_making_ready_for_billing_reads_no_row_twice(client, db_session, engine):
    """KAN-1099: `make_ready_for_billing` itself — the review's rows, the invoice recipient and the
    stays — reads each once. (The route then answers with the billing read of the frozen order,
    its own read after the commit, which `READY_FOR_BILLING_CEILING` counts.)"""

    betrieb, order = _ready_order(client, db_session, jobs=LARGE[0], positions=LARGE[1])
    db_session.expire_all()
    row = db_session.get(ServiceOrder, uuid.UUID(order["id"]))
    assert row is not None
    statements, package = _counted(
        engine,
        lambda: billing.make_ready_for_billing(db_session, order=row, group_id=betrieb.group_id, actor_id=betrieb.user_id),
    )

    assert package.vehicle_mileage == 42_000
    assert package.invoice_recipient_label == "Muster AG"
    assert _repeated_selects(statements) == {}, "\n".join(_selects(statements))
