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
# the mileage, the bookings and the no-show history. A new read on the path raises this
# deliberately, never per job or position.
CEILING = 19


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
