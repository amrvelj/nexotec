"""KAN-1039: a service order's writes and its billing read share what one request has read —
recording the desk's answers asks each table once, however many jobs and positions the order
holds, and no SELECT is sent twice in one request. Counted with a statement counter on the
engine (Postgres lane), as KAN-996's test does for the order's read."""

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

SMALL = (1, 1)
LARGE = (3, 3)

# The SELECTs of `POST …/answers` on main after KAN-1039: the session guard (2), the order under
# its lock, its jobs, positions, answers, checks and stays (once, before the first answer), the
# running clock and the projection row (the workshop status, once after the last answer), then
# the order's read: the order's status, time to bill, cash rounding, the answers' lines, the
# group's user labels (2), the clocked jobs, the no-show refusal (2), the mileage, the bookings,
# the no-show history. A new read on the path raises this deliberately, never per job or position.
ANSWERS_SELECT_CEILING = 22
# What each answered job writes, on its own because the history row flushes (`app/core/audit.py`,
# preserved): the order's version step, the job's state, its answer, the answer's lines and its
# history row. One row set per job is the answer itself, not a repeated read.
WRITES_PER_ANSWERED_JOB = 5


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
