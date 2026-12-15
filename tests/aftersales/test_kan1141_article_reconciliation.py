"""KAN-1141 (rule 10, ADR-107): Aftersales' nightly reconciliation reports every row that names a
Parts article not of its own Betrieb — an id naming nothing, or another Betrieb's article — and
reads it through `parts.public` without repairing it. Every Aftersales table with an `article_id`
is covered (`reconciliation.ARTICLE_TABLES`)."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, text, update

from app.aftersales import reconciliation
from app.aftersales.models.service_order import ServiceOrderJobAnswerLine, ServiceOrderPosition
from app.aftersales.models.service_package import ServicePackagePosition
from app.core.reconciliation import StateCheck, find_rows_in_state
from app.db import Base
from tests.aftersales.service_order_support import (
    Betrieb,
    add_job,
    add_position,
    headers,
    labour_by_time,
    make_betrieb,
    new_order,
    set_setting,
)
from tests.migration_support import engine_for

_LABEL = "service_order_position.article_id names no article of its business"


@pytest.fixture()
def engine(engine, request):
    """The answer-line test disables the table's triggers: DDL. On the shared schema, DDL has it
    rebuilt before the next test (tests/conftest.py), so such a test asks for
    `migrated_database` and runs on a migrated database of its own, emptied as the shared one is
    (KAN-1122); the other tests keep the shared schema."""

    with engine_for(request, engine) as chosen:
        yield chosen


@pytest.fixture()
def migrated_database():
    """Asked for by a test that runs DDL: it runs on a migrated copy (`engine`)."""


def _check() -> StateCheck:
    (check,) = [c for c in reconciliation.CHECKS if isinstance(c, StateCheck) and c.label == _LABEL]
    return check


def _ok(response, status: int = 201) -> dict:
    assert response.status_code == status, response.text
    return response.json()


def _article(client, betrieb: Betrieb, number: str) -> dict:
    boss = headers(betrieb, manager=True)
    base = f"/v1/dealerships/{betrieb.id}/parts"
    unit = _ok(client.post(f"{base}/units", json={"name": "Stk"}, headers=boss))["id"]
    group = _ok(client.post(f"{base}/article-groups", json={"name": "Verschleiss"}, headers=boss))["id"]
    return _ok(client.post(
        f"{base}/articles",
        json={"number": number, "name": "Wischerblatt", "articleGroupId": group, "unitId": unit,
              "prices": [{"locationId": str(betrieb.location_id), "entered": "net", "listPrice": "20.00"}]},
        headers=boss,
    ))


def _betrieb(client, db_session) -> Betrieb:
    made = make_betrieb(client, db_session)
    set_setting(db_session, made.id, "parts.prices_entered", "net")
    return made


def _order_with_article_line(client, db_session) -> tuple[Betrieb, uuid.UUID]:
    betrieb, order = _article_order(client, db_session)
    (line,) = [p for p in order["jobs"][0]["positions"] if p["kind"] == "article"]
    return betrieb, uuid.UUID(line["id"])


def _article_order(client, db_session) -> tuple[Betrieb, dict]:
    betrieb = _betrieb(client, db_session)
    article = _article(client, betrieb, "WB-600")
    order = add_job(client, betrieb, new_order(client, db_session, betrieb), "Wischer")
    order = _ok(add_position(client, betrieb, order, order["jobs"][0]["id"], kind="article",
                             articleId=article["id"], quantity="2"))
    return betrieb, order


def test_an_article_line_made_through_the_api_is_no_finding(client, db_session):
    _order_with_article_line(client, db_session)
    assert find_rows_in_state(db_session, _check()) == []


def test_a_line_naming_no_article_is_reported_and_left_as_it_is(client, db_session):
    _, line_id = _order_with_article_line(client, db_session)
    dangling = uuid.uuid4()
    db_session.execute(update(ServiceOrderPosition).where(ServiceOrderPosition.id == line_id)
                       .values(article_id=dangling))
    db_session.commit()

    assert find_rows_in_state(db_session, _check()) == [(line_id, line_id)]
    # Monitors, never repairs (ADR-107).
    assert db_session.scalar(select(ServiceOrderPosition.article_id).where(ServiceOrderPosition.id == line_id)) \
        == dangling


def test_a_line_naming_another_betriebs_article_is_reported(client, db_session):
    _, line_id = _order_with_article_line(client, db_session)
    other = _betrieb(client, db_session)
    elsewhere = _article(client, other, "WB-700")
    db_session.execute(update(ServiceOrderPosition).where(ServiceOrderPosition.id == line_id)
                       .values(article_id=uuid.UUID(elsewhere["id"])))
    db_session.commit()

    assert find_rows_in_state(db_session, _check()) == [(line_id, line_id)]


def test_a_labour_position_is_no_finding(client, db_session):
    # A labour position has no article id: absent, not dangling.
    betrieb = _betrieb(client, db_session)
    order = add_job(client, betrieb, new_order(client, db_session, betrieb))
    _ok(add_position(client, betrieb, order, order["jobs"][0]["id"], **labour_by_time(betrieb, "1")))
    assert find_rows_in_state(db_session, _check()) == []


def _aftersales_tables_naming_an_article() -> set[str]:
    return {
        mapper.class_.__tablename__
        for mapper in Base.registry.mappers
        if mapper.class_.__module__.startswith("app.aftersales.") and "article_id" in mapper.columns
    }


@pytest.mark.parametrize("table", sorted(_aftersales_tables_naming_an_article()))
def test_every_aftersales_table_naming_an_article_is_checked(table):
    # A new table with an `article_id` (the service catalogue's package position, KAN-964 PR-6)
    # fails here until it joins `ARTICLE_TABLES`.
    assert table in {model.__tablename__ for model in reconciliation.ARTICLE_TABLES}
    labels = {check.label for check in reconciliation.CHECKS}
    assert f"{table}.article_id names no article of its business" in labels


def test_the_coverage_guard_is_not_vacuous():
    assert {"service_order_position", "service_order_job_answer_line", "service_package_position"} \
        <= _aftersales_tables_naming_an_article()


def test_an_answer_line_naming_another_betriebs_article_is_reported(client, db_session, migrated_database):
    # The answer's lines are append-only (a trigger refuses UPDATE), so the wrong row is written as such.
    betrieb, order = _article_order(client, db_session)
    other = _betrieb(client, db_session)
    elsewhere = uuid.UUID(_article(client, other, "WB-700")["id"])
    _ok(client.post(f"/v1/service-orders/{order['id']}/answers",
                    json={"channel": "desk", "jobs": [{"jobId": order["jobs"][0]["id"], "result": "accepted"}]},
                    headers=headers(betrieb, if_match=order["version"])))
    check = next(c for c in reconciliation.CHECKS if isinstance(c, StateCheck)
                 and c.label == "service_order_job_answer_line.article_id names no article of its business")
    assert find_rows_in_state(db_session, check) == []

    (answer_line_id,) = db_session.scalars(
        select(ServiceOrderJobAnswerLine.id).where(ServiceOrderJobAnswerLine.article_id.is_not(None))
    ).all()
    db_session.execute(text("ALTER TABLE service_order_job_answer_line DISABLE TRIGGER USER"))
    db_session.execute(update(ServiceOrderJobAnswerLine).where(ServiceOrderJobAnswerLine.id == answer_line_id)
                       .values(article_id=elsewhere))
    db_session.execute(text("ALTER TABLE service_order_job_answer_line ENABLE TRIGGER USER"))
    db_session.commit()

    assert find_rows_in_state(db_session, check) == [(answer_line_id, answer_line_id)]


def test_a_package_position_naming_another_betriebs_article_is_reported(client, db_session):
    betrieb = _betrieb(client, db_session)
    article = _article(client, betrieb, "WB-600")
    package = _ok(client.post(
        f"/v1/dealerships/{betrieb.id}/aftersales/service-packages",
        json={"name": "Wischer vorne",
              "positions": [{"kind": "article", "text": "", "articleId": article["id"], "quantity": "2"}]},
        headers=headers(betrieb, manager=True),
    ))
    check = next(c for c in reconciliation.CHECKS if isinstance(c, StateCheck)
                 and c.label == "service_package_position.article_id names no article of its business")
    assert find_rows_in_state(db_session, check) == []

    (position_id,) = db_session.scalars(
        select(ServicePackagePosition.id).where(ServicePackagePosition.package_id == uuid.UUID(package["id"]))
    ).all()
    elsewhere = uuid.UUID(_article(client, _betrieb(client, db_session), "WB-700")["id"])
    db_session.execute(update(ServicePackagePosition).where(ServicePackagePosition.id == position_id)
                       .values(article_id=elsewhere))
    db_session.commit()

    assert find_rows_in_state(db_session, check) == [(position_id, position_id)]
