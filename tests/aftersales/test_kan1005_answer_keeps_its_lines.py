"""KAN-1005 (AS2-11) PR-1: the answer keeps its lines, a job that has an answer is removed and
never deleted, and the database refuses a change to an answer or its lines — slice 2 version
1.1, section 3.7 «What the answer keeps»; check 213; ADR-278 (1), (2), (7); ADR-276."""

import uuid

import pytest
from sqlalchemy import select

from app.aftersales.models.service_order import (
    AnswerChannel,
    AnswerResult,
    ServiceOrderJob,
    ServiceOrderJobAnswer,
    ServiceOrderJobAnswerLine,
    ServiceOrderPosition,
)
from app.aftersales.services.service_order import waiting_for_answer_ids
from app.core.base import utcnow
from tests.aftersales.service_order_support import (
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
    waits_again,
)
from tests.append_only_support import assert_delete_refused, assert_update_refused
from tests.postgres_only import POSTGRES_SQL


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _ok(response) -> dict:
    assert response.status_code in (200, 201), response.text
    return response.json()


def _answer(client, betrieb, order: dict, job_id: str, result: str = "accepted", **extra) -> dict:
    entry = {"jobId": job_id, "result": result, **extra}
    return _ok(client.post(
        f"/v1/service-orders/{order['id']}/answers", json={"channel": "desk", "jobs": [entry]},
        headers=headers(betrieb, if_match=order["version"]),
    ))


def _job(order: dict, job_id: str) -> dict:
    return next(job for job in order["jobs"] if job["id"] == job_id)


def _three_lines(client, db_session, betrieb) -> tuple[dict, str]:
    """A job with labour by time (2 h at the Betrieb's CHF 150 net), a fixed price typed gross
    and a text."""

    order = add_job(client, betrieb, new_order(client, db_session, betrieb))
    job_id = order["jobs"][0]["id"]
    order = _ok(add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "2")))
    order = _ok(add_position(client, betrieb, order, job_id, kind="labour_fixed", text="Pauschale Klima",
                             labourCategoryId=str(betrieb.category_id), unitPrice="54.05", priceEntered="gross"))
    order = _ok(add_position(client, betrieb, order, job_id, kind="text", text="Kunde wartet"))
    return order, job_id


# --- check 213, first sentence: the lines as the customer answered them --------------------------


def test_check_213_the_answer_keeps_every_line_of_the_job_as_it_stood(client, db_session, betrieb):
    order, job_id = _three_lines(client, db_session, betrieb)

    order = _answer(client, betrieb, order, job_id)

    (answer,) = _job(order, job_id)["answers"]
    by_text = {line["text"]: line for line in answer["lines"]}
    assert [line["kind"] for line in answer["lines"]] == ["labour_time", "labour_fixed", "text"]
    labour = by_text["Arbeit"]
    assert (labour["quantity"], labour["timeUnit"]) == ("2.00", "hours")
    assert (labour["unitPrice"]["amount"], labour["unitPrice"]["entered"], labour["unitPrice"]["vatRate"]) == (
        "150.0000", "net", "8.10")
    assert (labour["lineNet"], labour["lineGross"]) == ("300.00", "324.30")
    fixed = by_text["Pauschale Klima"]
    assert (fixed["quantity"], fixed["unitPrice"]["entered"], fixed["unitPrice"]["gross"]) == ("1.00", "gross", "54.0500")
    assert (fixed["lineNet"], fixed["lineGross"]) == ("50.00", "54.05")
    text_line = by_text["Kunde wartet"]
    assert (text_line["quantity"], text_line["unitPrice"], text_line["lineGross"]) == (None, None, None)
    # Each copy names the position it was copied from.
    positions = {p["text"]: p["id"] for p in _job(order, job_id)["positions"]}
    assert {line["text"]: line["positionId"] for line in answer["lines"]} == positions


def test_check_213_the_order_still_shows_what_was_answered_after_quantity_and_price_changed(
    client, db_session, betrieb
):
    order, job_id = _three_lines(client, db_session, betrieb)
    order = _answer(client, betrieb, order, job_id)
    labour_id = next(p["id"] for p in _job(order, job_id)["positions"] if p["text"] == "Arbeit")

    order = _ok(client.patch(
        f"/v1/service-orders/{order['id']}/positions/{labour_id}", json={"time": "3", "unitPrice": "170.00", "priceEntered": "net"},
        headers=headers(betrieb, if_match=order["version"]),
    ))
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))

    # KAN-1005 PR-6 (D4 follow-up A): the line costs more than answered, so it stays as answered
    # and the changed line is asked as a whole on its «Ergänzung» (checks 136, 143).
    labour_now = next(p for p in _job(order, job_id)["positions"] if p["id"] == labour_id)
    assert (labour_now["time"]["quantity"], labour_now["lineNet"]) == ("2.00", "300.00")
    (addition,) = [job for job in order["jobs"] if job["additionOfJobId"] == job_id]
    (copy,) = addition["positions"]
    assert (copy["time"]["quantity"], copy["lineNet"], copy["replacesPositionId"]) == ("3.00", "510.00", labour_id)
    answered = next(line for line in _job(order, job_id)["answers"][0]["lines"] if line["positionId"] == labour_id)
    assert (answered["quantity"], answered["unitPrice"]["amount"], answered["lineNet"]) == ("2.00", "150.0000", "300.00")


def test_each_answer_keeps_its_own_lines_a_decline_too(client, db_session, betrieb):
    order, job_id = _three_lines(client, db_session, betrieb)
    order = add_job(client, betrieb, order, "Bremsen")
    brakes = next(job["id"] for job in order["jobs"] if job["name"] == "Bremsen")
    order = _ok(add_position(client, betrieb, order, brakes, **labour_by_time(betrieb, "1")))

    order = _answer(client, betrieb, order, brakes, result="declined", note="Zu teuer")

    (declined,) = _job(order, brakes)["answers"]
    assert [line["text"] for line in declined["lines"]] == ["Arbeit"]
    assert _job(order, job_id)["answers"] == []


def test_an_answer_recorded_before_lines_were_kept_reads_with_none(client, db_session, betrieb):
    """No backfill: an answer of slice 1 (written here as slice 1 wrote it, without lines)
    reads with none — nothing is invented for it (the migration's docstring)."""

    order, job_id = _three_lines(client, db_session, betrieb)
    db_session.add(ServiceOrderJobAnswer(
        tenant_id=betrieb.id, service_order_id=uuid.UUID(order["id"]), job_id=uuid.UUID(job_id),
        result=AnswerResult.DECLINED, channel=AnswerChannel.DESK, note="vor KAN-1005", recorded_at=utcnow(),
        recorded_by=betrieb.user_id,
    ))
    db_session.commit()

    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))

    (answer,) = _job(order, job_id)["answers"]
    assert (answer["note"], answer["lines"]) == ("vor KAN-1005", [])


# --- check 213, second sentence: a job that has an answer is removed, never deleted ----------------


def test_check_213_deleting_a_declined_job_marks_it_removed_with_its_answers(client, db_session, betrieb):
    order, job_id = _three_lines(client, db_session, betrieb)
    order = _answer(client, betrieb, order, job_id, result="declined", note="Später")

    response = client.delete(
        f"/v1/service-orders/{order['id']}/jobs/{job_id}", headers=headers(betrieb, if_match=order["version"])
    )
    order = _ok(response)

    assert [job["id"] for job in order["jobs"]] == []
    job = db_session.get(ServiceOrderJob, uuid.UUID(job_id))
    assert job is not None and job.removed_at is not None and job.removed_by == betrieb.user_id
    assert len(db_session.scalars(select(ServiceOrderJobAnswer).where(ServiceOrderJobAnswer.job_id == job.id)).all()) == 1
    assert len(db_session.scalars(
        select(ServiceOrderJobAnswerLine).where(ServiceOrderJobAnswerLine.job_id == job.id)).all()) == 3
    assert db_session.scalars(select(ServiceOrderPosition).where(ServiceOrderPosition.job_id == job.id)).all() == []
    # The history keeps it, and says it was kept.
    history = _ok(client.get(f"/v1/service-orders/{order['id']}/history", headers=headers(betrieb)))
    deleted = [row for row in history["items"] if row["action"] == "service_order_job_deleted"]
    assert deleted and deleted[0]["after"]["removed"] is True
    # A removed job is gone for every write: a second delete, a new position, an answer.
    again = client.delete(
        f"/v1/service-orders/{order['id']}/jobs/{job_id}", headers=headers(betrieb, if_match=order["version"])
    )
    assert again.status_code == 404
    assert add_position(client, betrieb, order, job_id, **labour_by_time(betrieb, "1")).status_code == 404


def test_a_removed_job_that_waited_again_no_longer_makes_the_order_wait(client, db_session, betrieb):
    """A job accepted, then put back to waiting by slice 1's rule (replaced by KAN-1005 PR-6; such
    jobs stay in older orders), then deleted: it has answers, so it is removed — and no longer counts."""

    order, job_id = _three_lines(client, db_session, betrieb)
    order = _answer(client, betrieb, order, job_id)
    waits_again(db_session, job_id)
    order = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert _job(order, job_id)["answerState"] == "waiting"
    assert waiting_for_answer_ids(db_session, [uuid.UUID(order["id"])]) == {uuid.UUID(order["id"])}

    order = _ok(client.delete(
        f"/v1/service-orders/{order['id']}/jobs/{job_id}", headers=headers(betrieb, if_match=order["version"])
    ))

    assert order["jobs"] == [] and order["waitingForAnswer"] is False
    db_session.expire_all()
    assert waiting_for_answer_ids(db_session, [uuid.UUID(order["id"])]) == set()


def test_a_job_without_an_answer_is_still_deleted(client, db_session, betrieb):
    order, job_id = _three_lines(client, db_session, betrieb)

    _ok(client.delete(
        f"/v1/service-orders/{order['id']}/jobs/{job_id}", headers=headers(betrieb, if_match=order["version"])
    ))

    assert db_session.get(ServiceOrderJob, uuid.UUID(job_id)) is None


# --- check 213, third sentence: the database refuses a change (ADR-276) ---------------------------


@POSTGRES_SQL
def test_check_213_an_answer_and_its_lines_cannot_be_changed_directly_in_the_database(
    client, db_session, betrieb, engine
):
    order, job_id = _three_lines(client, db_session, betrieb)
    _answer(client, betrieb, order, job_id)
    answer = db_session.scalars(select(ServiceOrderJobAnswer).where(ServiceOrderJobAnswer.job_id == uuid.UUID(job_id))).one()
    line = db_session.scalars(select(ServiceOrderJobAnswerLine).where(ServiceOrderJobAnswerLine.answer_id == answer.id)).first()
    assert line is not None
    db_session.rollback()

    assert_update_refused(engine, "service_order_job_answer", answer.id, "amount_gross", "1.00")
    assert_update_refused(engine, "service_order_job_answer", answer.id, "note", "geändert")
    assert_delete_refused(engine, "service_order_job_answer", answer.id)
    assert_update_refused(engine, "service_order_job_answer_line", line.id, "line_gross", "1.00")
    assert_delete_refused(engine, "service_order_job_answer_line", line.id)


# --- D1 = A (Anto, 2026-12-06): «Entfernte Gruppen» — the removed job is read with its answers ------


def test_d1_a_the_order_reads_a_removed_job_with_who_when_its_answers_and_their_lines(client, db_session, betrieb):
    order, job_id = _three_lines(client, db_session, betrieb)
    order = add_job(client, betrieb, order, "Bremsen")
    order = _answer(client, betrieb, order, job_id, result="declined", note="Später")
    order = _ok(client.delete(
        f"/v1/service-orders/{order['id']}/jobs/{job_id}", headers=headers(betrieb, if_match=order["version"])
    ))

    (removed,) = order["removedJobs"]
    assert (removed["id"], removed["name"]) == (job_id, "Service 30'000 km")
    assert removed["removedAt"] and removed["removedBy"] == str(betrieb.user_id)
    assert removed["removedByLabel"] == "Sandra Kundendienst"
    (answer,) = removed["answers"]
    assert (answer["result"], answer["note"]) == ("declined", "Später")
    assert [line["text"] for line in answer["lines"]] == ["Arbeit", "Pauschale Klima", "Kunde wartet"]
    # The live jobs are untouched: only «Bremsen» is there.
    assert [job["name"] for job in order["jobs"]] == ["Bremsen"]
    # A fresh read says the same.
    again = _ok(client.get(f"/v1/service-orders/{order['id']}", headers=headers(betrieb)))
    assert [job["id"] for job in again["removedJobs"]] == [job_id]


def test_d1_a_an_order_without_removed_jobs_reads_none(client, db_session, betrieb):
    order, _job_id = _three_lines(client, db_session, betrieb)
    assert order["removedJobs"] == []
