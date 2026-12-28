"""KAN-1529 (AS11-01; build slice 11 «the due list», section 3.1, decisions F-1, F-2, F-10; ADR-516):
the due date per car and Betrieb, and the kinds.

The slice's checks, «now» Monday 11.01.2027 08:00 Zurich handed in as a value:

- 1208: months, clamped to the end of the month.
- 1209: a second open service due date on K2 is refused and names the existing one; a due date with
  neither date nor mileage is refused.
- 1210: an own kind «Klimaservice», 24 months, added by hand on K1 with no date typed proposes
  11.01.2029; switched off, it is offered for no new due date and K1's stays.
- 1224 (the data part): Betrieb 2, a sister, cannot read, list or change Betrieb 1's due date or kind.
- 1242: a change with an old version is refused as a conflict; the row is unchanged.

Beside them, the exit criterion's other claims: a POST honours an Idempotency-Key, a change takes
If-Match, the database holds «one open per kind», declined work is one per declined job, a due date
names no contact, and the car's merge and nightly name refresh reach it.
"""

from __future__ import annotations

import datetime as dt
import uuid

import pytest
from sqlalchemy import func, inspect, select, update
from sqlalchemy.exc import IntegrityError

from app.aftersales import reconciliation
from app.aftersales.consumers import VEHICLE_MERGED_CONSUMER, handle_vehicle_merged_message
from app.aftersales.models.due_date import (
    DueDateDismissal,
    DueDateState,
    DueKind,
    ServiceDueDate,
    ServiceDueKind,
)
from app.aftersales.services import due_dates, due_kinds
from app.aftersales.services.due_date_labels import oldest_due_date_label_age_seconds, refresh_due_date_labels
from app.aftersales.services.due_date_rules import add_months, propose
from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole
from app.core.consumer import consume_once
from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.core.reconciliation import StateCheck, find_rows_in_state
from app.vehicle.services.merge import MERGED_EVENT, merge_vehicles
from tests.aftersales.service_order_support import Betrieb, headers, make_betrieb, make_vehicle

# «Now» of the slice's checks: Monday 11.01.2027, Zurich.
TODAY = dt.date(2027, 1, 11)


@pytest.fixture()
def betrieb(client, db_session) -> Betrieb:
    return make_betrieb(client, db_session)


@pytest.fixture()
def sister(client, db_session, betrieb) -> Betrieb:
    return make_betrieb(client, db_session, sister_of=betrieb)


def _reason(response) -> str:
    return response.json()["error"]["details"]["reason"]


def _post_due(client, betrieb: Betrieb, body: dict, **extra):
    return client.post("/v1/due-dates", json=body, headers={**headers(betrieb), **extra})


def _created_due(client, betrieb: Betrieb, vehicle_id: uuid.UUID, **body) -> dict:
    response = _post_due(client, betrieb, {"vehicleId": str(vehicle_id), "kind": "service", **body})
    assert response.status_code == 201, response.text
    return response.json()


def _created_kind(client, betrieb: Betrieb, **body) -> dict:
    response = client.post(
        "/v1/due-date-kinds",
        json={"name": "Klimaservice", "nameTranslations": {"fr": "Service climatisation", "it": "Servizio clima",
                                                           "en": "Air conditioning service"},
              "months": 24, **body},
        headers=headers(betrieb, manager=True),
    )
    assert response.status_code == 201, response.text
    return response.json()


# --- 1208: months ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("day", "months", "expected"),
    [
        (dt.date(2026, 8, 31), 6, dt.date(2027, 2, 28)),
        (dt.date(2028, 1, 31), 1, dt.date(2028, 2, 29)),
        (dt.date(2028, 2, 29), 12, dt.date(2029, 2, 28)),
        # beside the check: a day every month has, and a year's turn
        (dt.date(2027, 1, 11), 24, dt.date(2029, 1, 11)),
        (dt.date(2026, 11, 30), 3, dt.date(2027, 2, 28)),
    ],
)
def test_1208_months_are_clamped_to_the_end_of_the_month(day, months, expected):
    assert add_months(day, months) == expected


def test_the_proposal_is_a_function_of_the_day_handed_in():
    assert propose(today=TODAY, months=24, kilometres=None, last_mileage=None).due_on == dt.date(2029, 1, 11)
    # kilometres propose a mileage only from a reading this Betrieb took (3.5)
    assert propose(today=TODAY, months=None, kilometres=30000, last_mileage=None).empty
    assert propose(today=TODAY, months=None, kilometres=30000, last_mileage=12250).due_mileage == 42250


# --- 1209: one open per kind; a date or a mileage -------------------------------------------------


def test_1209_a_second_open_service_due_date_is_refused_and_names_the_existing_one(client, db_session, betrieb):
    k2 = make_vehicle(db_session)
    first = _created_due(client, betrieb, k2, dueOn="2027-01-25")

    second = _post_due(client, betrieb, {"vehicleId": str(k2), "kind": "service", "dueOn": "2027-06-01"})

    assert second.status_code == 409, second.text
    details = second.json()["error"]["details"]
    assert details["reason"] == "service_due_date_kind_open"
    assert details["existingDueDateId"] == first["id"]
    assert details["existingDueOn"] == "2027-01-25"
    assert db_session.scalar(select(func.count()).select_from(ServiceDueDate)) == 1


def test_1209_a_due_date_with_neither_date_nor_mileage_is_refused(client, db_session, betrieb):
    k2 = make_vehicle(db_session)

    response = _post_due(client, betrieb, {"vehicleId": str(k2), "kind": "service"})

    assert response.status_code == 422, response.text
    assert _reason(response) == "service_due_date_when_required"
    assert db_session.scalar(select(func.count()).select_from(ServiceDueDate)) == 0


def test_a_change_cannot_empty_both_date_and_mileage(client, db_session, betrieb):
    due = _created_due(client, betrieb, make_vehicle(db_session), dueOn="2027-01-25")

    response = client.patch(f"/v1/due-dates/{due['id']}", json={"dueOn": None},
                            headers=headers(betrieb, if_match=due["version"]))

    assert response.status_code == 422, response.text
    assert _reason(response) == "service_due_date_when_required"


def test_a_mileage_alone_is_a_due_date_and_another_kind_is_another_slot(client, db_session, betrieb):
    k3 = make_vehicle(db_session)
    service = _created_due(client, betrieb, k3, dueMileage=95000, note="grosser Service mit Zündkerzen")
    mfk = _created_due(client, betrieb, k3, kind="mfk", dueOn="2027-01-20")

    assert (service["dueOn"], service["dueMileage"], service["note"]) == (None, 95000, "grosser Service mit Zündkerzen")
    assert service["state"] == mfk["state"] == "open"
    assert service["vehicleLabel"]
    # It names the car, never a contact (F-1).
    assert not [key for key in service if "contact" in key.lower()]
    assert not [column.key for column in inspect(ServiceDueDate).columns if "contact" in column.key]


def test_a_proposed_due_date_is_not_open_and_does_not_count(client, db_session, betrieb):
    k1 = make_vehicle(db_session)
    _seed(db_session, betrieb, k1, state=DueDateState.PROPOSED)

    created = _created_due(client, betrieb, k1, dueOn="2028-01-11")

    assert created["state"] == "open"


def test_the_database_holds_one_open_due_date_per_car_betrieb_and_kind(db_session, betrieb):
    car = make_vehicle(db_session)
    _seed(db_session, betrieb, car)
    with pytest.raises(IntegrityError):
        _seed(db_session, betrieb, car)
    db_session.rollback()


def test_declined_work_has_one_open_due_date_per_declined_job(db_session, betrieb):
    car = make_vehicle(db_session)
    _seed(db_session, betrieb, car, kind=DueKind.DECLINED_WORK, declined_job_id=uuid.uuid4())
    _seed(db_session, betrieb, car, kind=DueKind.DECLINED_WORK, declined_job_id=uuid.uuid4())
    assert db_session.scalar(select(func.count()).select_from(ServiceDueDate)) == 2
    job = uuid.uuid4()
    _seed(db_session, betrieb, car, kind=DueKind.DECLINED_WORK, declined_job_id=job)
    with pytest.raises(IntegrityError):
        _seed(db_session, betrieb, car, kind=DueKind.DECLINED_WORK, declined_job_id=job)
    db_session.rollback()


@pytest.mark.parametrize("kind", ["declined_work", "warranty_end"])
def test_declined_work_and_a_warranty_end_are_not_added_by_hand(client, db_session, betrieb, kind):
    response = _post_due(client, betrieb, {"vehicleId": str(make_vehicle(db_session)), "kind": kind,
                                           "dueOn": "2027-02-11"})
    assert response.status_code == 422, response.text
    assert _reason(response) == "service_due_date_kind_not_by_hand"


def test_an_unknown_car_is_not_found(client, betrieb):
    response = _post_due(client, betrieb, {"vehicleId": str(uuid.uuid4()), "kind": "service", "dueOn": "2027-02-11"})
    assert response.status_code == 404, response.text


# --- 1210: the garage's own kind -----------------------------------------------------------------


def test_1210_an_own_kind_proposes_its_months_and_switched_off_is_offered_for_no_new_due_date(
    client, db_session, betrieb
):
    k1 = make_vehicle(db_session)
    kind = _created_kind(client, betrieb)
    assert kind["nameTranslations"] == {"en": "Air conditioning service", "fr": "Service climatisation",
                                        "it": "Servizio clima"}

    due = due_dates.create_due_date(
        db_session, dealership_id=betrieb.id, actor_id=betrieb.user_id, today=TODAY,
        data=due_dates.DueDateInput(vehicle_id=k1, kind=DueKind.OWN, own_kind_id=uuid.UUID(kind["id"])),
    )
    assert (due.due_on, due.due_mileage, due.state) == (dt.date(2029, 1, 11), None, DueDateState.OPEN)

    off = client.patch(f"/v1/due-date-kinds/{kind['id']}", json={"isActive": False},
                       headers=headers(betrieb, manager=True, if_match=kind["version"]))
    assert off.status_code == 200, off.text
    assert (off.json()["isActive"], off.json()["version"]) == (False, kind["version"] + 1)

    offered = client.get("/v1/due-date-kinds?active=true", headers=headers(betrieb))
    assert offered.status_code == 200, offered.text
    assert offered.json()["items"] == []
    assert offered.json()["fixedKinds"] == ["service", "mfk", "declined_work", "warranty_end"]
    refused = _post_due(client, betrieb, {"vehicleId": str(make_vehicle(db_session)), "kind": "own",
                                          "ownKindId": kind["id"], "dueOn": "2027-05-01"})
    assert refused.status_code == 409, refused.text
    assert _reason(refused) == "service_due_kind_inactive"

    kept = client.get(f"/v1/due-dates?vehicleId={k1}", headers=headers(betrieb))
    assert kept.status_code == 200, kept.text
    [row] = kept.json()["items"]
    assert (row["state"], row["dueOn"], row["ownKind"]["isActive"]) == ("open", "2029-01-11", False)
    # switched off, never deleted: there is no route for it
    assert client.delete(f"/v1/due-date-kinds/{kind['id']}", headers=headers(betrieb, manager=True)).status_code == 405


@pytest.mark.parametrize("field", ["isActive", "name"])
def test_a_kind_field_sent_as_null_is_refused_and_changes_nothing(client, db_session, betrieb, field):
    """Review finding: `{"isActive": null}` switched the kind off. Left out a field stays; sent as null it is 422."""

    kind = _created_kind(client, betrieb)
    refused = client.patch(f"/v1/due-date-kinds/{kind['id']}", json={field: None},
                           headers=headers(betrieb, manager=True, if_match=kind["version"]))
    assert refused.status_code == 422, refused.text

    after = client.get(f"/v1/due-date-kinds/{kind['id']}", headers=headers(betrieb))
    assert (after.json()["isActive"], after.json()["name"], after.json()["version"]) == (True, "Klimaservice", kind["version"])


def test_an_own_kind_is_one_open_slot_per_kind(client, db_session, betrieb):
    car = make_vehicle(db_session)
    klima = _created_kind(client, betrieb)
    belt = _created_kind(client, betrieb, name="Zahnriemen", months=None, kilometres=120000)
    body = {"vehicleId": str(car), "kind": "own", "ownKindId": klima["id"], "dueOn": "2027-05-01"}
    assert _post_due(client, betrieb, body).status_code == 201
    assert _reason(_post_due(client, betrieb, body)) == "service_due_date_kind_open"
    # the other kind is another slot; with no reading here its kilometres propose nothing
    empty = _post_due(client, betrieb, {**body, "ownKindId": belt["id"], "dueOn": None})
    assert empty.status_code == 422 and _reason(empty) == "service_due_date_when_required"
    assert _post_due(client, betrieb, {**body, "ownKindId": belt["id"]}).status_code == 201


def test_kind_names_are_unique_per_betrieb_case_ignored_and_the_manager_writes_them(client, db_session, betrieb):
    _created_kind(client, betrieb)
    twice = client.post("/v1/due-date-kinds", json={"name": "  klimaservice "}, headers=headers(betrieb, manager=True))
    assert twice.status_code == 409 and _reason(twice) == "service_due_kind_name_taken"
    advisor = client.post("/v1/due-date-kinds", json={"name": "Zahnriemen"}, headers=headers(betrieb))
    assert advisor.status_code == 403, advisor.text
    with pytest.raises(UnprocessableEntityError):
        due_kinds.create_kind(db_session, dealership_id=betrieb.id, actor_id=None,
                              data=due_kinds.KindInput(name="Bremsflüssigkeit", name_translations={"rm": "x"}))


# --- 1224: another Betrieb sees nothing ----------------------------------------------------------


def test_1224_a_sister_betrieb_cannot_read_list_or_change_the_due_date_or_the_kind(
    client, db_session, betrieb, sister
):
    k6 = make_vehicle(db_session)
    due = _created_due(client, betrieb, k6, kind="mfk", dueOn="2027-01-20")
    kind = _created_kind(client, betrieb)

    assert client.get(f"/v1/due-dates/{due['id']}", headers=headers(sister)).status_code == 404
    listed = client.get(f"/v1/due-dates?vehicleId={k6}", headers=headers(sister))
    assert listed.status_code == 200 and listed.json()["items"] == []
    changed = client.patch(f"/v1/due-dates/{due['id']}", json={"note": "fremd"},
                           headers=headers(sister, if_match=due["version"]))
    assert changed.status_code == 404, changed.text
    assert client.get(f"/v1/due-date-kinds/{kind['id']}", headers=headers(sister)).status_code == 404
    assert client.get("/v1/due-date-kinds", headers=headers(sister)).json()["items"] == []
    kind_changed = client.patch(f"/v1/due-date-kinds/{kind['id']}", json={"isActive": False},
                                headers=headers(sister, manager=True, if_match=kind["version"]))
    assert kind_changed.status_code == 404, kind_changed.text
    borrowed = _post_due(client, sister, {"vehicleId": str(k6), "kind": "own", "ownKindId": kind["id"],
                                          "dueOn": "2027-05-01"})
    assert borrowed.status_code == 422 and _reason(borrowed) == "service_due_date_own_kind_unknown"

    # The sister reminds for itself: its own MFK due date of the same car is no conflict.
    assert _created_due(client, sister, k6, kind="mfk", dueOn="2027-01-20")["state"] == "open"
    db_session.expire_all()
    row = db_session.get(ServiceDueDate, uuid.UUID(due["id"]))
    assert (row.note, row.version, row.tenant_id) == (None, 1, betrieb.id)


def test_the_module_switch_and_the_technician(client, db_session, betrieb):
    without = headers(betrieb, entitlements=frozenset())
    assert client.get(f"/v1/due-dates?vehicleId={uuid.uuid4()}", headers=without).status_code == 404
    assert client.get("/v1/due-date-kinds", headers=without).status_code == 404
    # «See on a car» for the technician is AS11-05's (3.13); until then the desk's row decides.
    technician = client.get(f"/v1/due-dates?vehicleId={uuid.uuid4()}",
                            headers=headers(betrieb, AccessRole.TECHNICIAN))
    assert technician.status_code == 403, technician.text


# --- 1242: an old version ------------------------------------------------------------------------


def test_1242_a_change_with_an_old_version_is_refused_and_the_row_is_unchanged(client, db_session, betrieb):
    due = _created_due(client, betrieb, make_vehicle(db_session), dueOn="2027-01-25")
    moved = client.patch(f"/v1/due-dates/{due['id']}", json={"dueOn": "2027-02-01", "note": "mit Bremsen"},
                         headers=headers(betrieb, if_match=due["version"]))
    assert moved.status_code == 200, moved.text
    assert (moved.json()["dueOn"], moved.json()["version"]) == ("2027-02-01", 2)

    stale = client.patch(f"/v1/due-dates/{due['id']}", json={"dueOn": "2027-03-01"},
                         headers=headers(betrieb, if_match=due["version"]))

    assert stale.status_code == 409, stale.text
    assert stale.json()["error"]["details"]["currentVersion"] == 2
    again = client.get(f"/v1/due-dates/{due['id']}", headers=headers(betrieb)).json()
    assert (again["dueOn"], again["note"], again["version"]) == ("2027-02-01", "mit Bremsen", 2)
    without = client.patch(f"/v1/due-dates/{due['id']}", json={"note": "x"}, headers=headers(betrieb))
    assert without.status_code == 400, without.text


def test_a_kind_change_with_an_old_version_is_refused(client, betrieb):
    kind = _created_kind(client, betrieb)
    assert client.patch(f"/v1/due-date-kinds/{kind['id']}", json={"months": 12},
                        headers=headers(betrieb, manager=True, if_match=kind["version"])).status_code == 200
    stale = client.patch(f"/v1/due-date-kinds/{kind['id']}", json={"months": 36},
                         headers=headers(betrieb, manager=True, if_match=kind["version"]))
    assert stale.status_code == 409, stale.text
    assert client.get(f"/v1/due-date-kinds/{kind['id']}", headers=headers(betrieb)).json()["months"] == 12


def test_a_closed_due_date_is_not_changed(db_session, betrieb):
    row = _seed(db_session, betrieb, make_vehicle(db_session), state=DueDateState.DONE)
    with pytest.raises(ConflictError) as refused:
        due_dates.change_due_date(db_session, dealership_id=betrieb.id, due_date_id=row.id, expected_version=1,
                                  actor_id=None, change=due_dates.DueDateChange(note="x"))
    assert refused.value.details["reason"] == "service_due_date_closed"


# --- the POST's key, the history ----------------------------------------------------------------


def test_a_post_with_the_same_idempotency_key_makes_one_due_date(client, db_session, betrieb):
    car = make_vehicle(db_session)
    body = {"vehicleId": str(car), "kind": "service", "dueOn": "2027-01-25"}
    key = {"Idempotency-Key": str(uuid.uuid4())}

    first = _post_due(client, betrieb, body, **key)
    second = _post_due(client, betrieb, body, **key)

    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert db_session.scalar(select(func.count()).select_from(ServiceDueDate)) == 1
    actions = db_session.scalars(
        select(AuditEvent.action).where(AuditEvent.entity_id == uuid.UUID(first.json()["id"]))
    ).all()
    assert actions == ["service_due_date_created"]


def test_a_kind_post_with_the_same_idempotency_key_makes_one_kind(client, db_session, betrieb):
    key = {"Idempotency-Key": str(uuid.uuid4())}
    body = {"name": "Zahnriemen", "kilometres": 120000}
    responses = [client.post("/v1/due-date-kinds", json=body, headers={**headers(betrieb, manager=True), **key})
                 for _ in range(2)]
    assert [r.status_code for r in responses] == [201, 201]
    assert db_session.scalar(select(func.count()).select_from(ServiceDueKind)) == 1


# --- the car's merge and its name ---------------------------------------------------------------


def _merge(db, *, duplicate_id, survivor_id) -> None:
    merge_vehicles(db, survivor_id=survivor_id, duplicate_id=duplicate_id, actor_id=uuid.uuid4())
    db.commit()
    message = db.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == MERGED_EVENT, OutboxMessage.aggregate_id == duplicate_id)
    ).one()
    assert consume_once(db, message=message, consumer_name=VEHICLE_MERGED_CONSUMER,
                        handler=handle_vehicle_merged_message)
    # a redelivery moves nothing more
    assert not consume_once(db, message=message, consumer_name=VEHICLE_MERGED_CONSUMER,
                            handler=handle_vehicle_merged_message)


def test_a_merge_moves_the_due_dates_and_keeps_one_open_per_kind(client, db_session, betrieb):
    survivor, duplicate = make_vehicle(db_session), make_vehicle(db_session)
    kept = _created_due(client, betrieb, survivor, dueOn="2027-01-25")
    clash = _created_due(client, betrieb, duplicate, dueOn="2027-03-01")
    moved = _created_due(client, betrieb, duplicate, kind="mfk", dueOn="2027-01-20")

    _merge(db_session, duplicate_id=duplicate, survivor_id=survivor)

    db_session.expire_all()
    rows = {str(row.id): row for row in db_session.scalars(select(ServiceDueDate))}
    assert {row.vehicle_id for row in rows.values()} == {survivor}
    assert rows[kept["id"]].state is DueDateState.OPEN
    assert rows[moved["id"]].state is DueDateState.OPEN
    assert (rows[clash["id"]].state, rows[clash["id"]].dismissal_reason) == (
        DueDateState.DISMISSED, DueDateDismissal.RECORD_MERGED)
    assert rows[clash["id"]].due_on == dt.date(2027, 3, 1)
    # the nightly check finds no due date left on the merged record
    check = next(c for c in reconciliation.CHECKS
                 if c.label == "service_due_date.vehicle_id names a merged vehicle record")
    assert isinstance(check, StateCheck)
    db_session.execute(update(ServiceDueDate).values(updated_at=dt.datetime(2026, 1, 1, tzinfo=dt.UTC)))
    db_session.commit()
    assert find_rows_in_state(db_session, check) == []


def test_the_nightly_refresh_restamps_the_car_name_without_a_version(client, db_session, betrieb):
    due = _created_due(client, betrieb, make_vehicle(db_session), dueOn="2027-01-25")
    db_session.expire_all()
    row = db_session.get(ServiceDueDate, uuid.UUID(due["id"]))
    row.vehicle_label, row.vehicle_label_refreshed_at = "alt", dt.datetime(2026, 1, 1, tzinfo=dt.UTC)
    db_session.commit()
    assert oldest_due_date_label_age_seconds(db_session) > 86400

    report = refresh_due_date_labels(db_session)

    assert [changed[0] for changed in report.changed] == [row.id]
    db_session.expire_all()
    row = db_session.get(ServiceDueDate, uuid.UUID(due["id"]))
    assert (row.vehicle_label, row.version) == (due["vehicleLabel"], 1)
    assert oldest_due_date_label_age_seconds(db_session) < 60


# --- helpers ---------------------------------------------------------------------------------------


def _seed(db, betrieb: Betrieb, vehicle_id: uuid.UUID, *, kind: DueKind = DueKind.SERVICE,
          state: DueDateState = DueDateState.OPEN, declined_job_id: uuid.UUID | None = None) -> ServiceDueDate:
    closed = state in (DueDateState.DONE, DueDateState.DISMISSED)
    row = ServiceDueDate(
        tenant_id=betrieb.id, vehicle_id=vehicle_id, vehicle_label="ZH 1 · Auto",
        vehicle_label_refreshed_at=dt.datetime.now(dt.UTC), kind=kind, declined_job_id=declined_job_id,
        due_on=dt.date(2027, 2, 11), state=state,
        closed_at=dt.datetime.now(dt.UTC) if closed else None,
        dismissal_reason=DueDateDismissal.BY_MISTAKE if state is DueDateState.DISMISSED else None,
    )
    db.add(row)
    db.commit()
    return row
