"""KAN-1136 — the order list's row says whether a group can take an answer.

The row menu (list and D3's overflow, one definition, ADR-061) disabled
«Antwort erfassen» only on a frozen order; with every group stopped, D8 opened
on «Keine Gruppe kann eine Antwort erhalten». `hasAnswerableJob` is the
server's: a live job not stopped — a group without a position can (check 150);
a stopped or removed one cannot. The detail read carries the same field.
"""

import datetime as dt
import uuid

from app.aftersales.models.service_order import ServiceOrderJob
from tests.aftersales.service_order_support import add_job, headers, make_betrieb, new_order


def _flags(client, betrieb) -> dict[str, bool]:
    response = client.get("/v1/service-orders", headers=headers(betrieb))
    assert response.status_code == 200, response.text
    return {row["id"]: row["hasAnswerableJob"] for row in response.json()["items"]}


def _mark(db_session, job_id: str, **columns) -> None:
    job = db_session.get(ServiceOrderJob, uuid.UUID(job_id))
    for name, value in columns.items():
        setattr(job, name, value)
    db_session.commit()


def test_only_an_order_with_a_live_group_not_stopped_can_take_an_answer(client, db_session):
    betrieb = make_betrieb(client, db_session)
    now = dt.datetime.now(dt.UTC)

    no_group = new_order(client, db_session, betrieb)
    without_position = new_order(client, db_session, betrieb)
    add_job(client, betrieb, without_position)
    stopped = new_order(client, db_session, betrieb)
    _mark(db_session, add_job(client, betrieb, stopped)["jobs"][0]["id"], stopped_at=now, stopped_by=uuid.uuid4())
    removed = new_order(client, db_session, betrieb)
    _mark(db_session, add_job(client, betrieb, removed)["jobs"][0]["id"], removed_at=now, removed_by=uuid.uuid4())

    assert _flags(client, betrieb) == {
        no_group["id"]: False,
        without_position["id"]: True,  # check 150: a group without a position can take an answer
        stopped["id"]: False,
        removed["id"]: False,
    }
    for order, expected in ((stopped, False), (without_position, True)):
        detail = client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb))
        assert detail.status_code == 200, detail.text
        assert detail.json()["hasAnswerableJob"] is expected
