"""KAN-1390 (AS6-02; slice 6, section 3.2; ADR-518): the data of the planner's resources the
board and the rules of later tickets read.

- a person or a workplace belongs to one or several workshop departments, shipped as Werkstatt
  (ruling 293) — the data part of check 666;
- «nur zusammen mit einer ausgebildeten Person» on a technician type, set by the Betrieb and
  readable on the type a person holds (ruling 286) — the data part of check 613;
- a workplace can be a parking place;
- a block carries its reason from the fixed list «Abwesend», «Schule», «Kurs», «Sonstiges».

And the paragraph "For every ticket of the slice": another Betrieb's user gets 404, every POST
honours an idempotency key, a block's reason leaves through the outbox in the block's own
transaction. On Postgres, the lane of record."""

import datetime as dt
import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.audit_model import AuditEvent
from app.core.auth import AccessRole, create_access_token
from app.core.outbox_model import OutboxMessage
from app.core.permissions import ModuleCode
from app.core.workshop_departments import WorkshopDepartment, in_list_order
from app.planning import public as planning
from app.planning.models.booking import Booking
from app.planning.models.resource import Resource
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.models.module_entitlement import ModuleEntitlement
from app.platform.organisation.services.entitlement import list_active_modules
from tests import planning_support as p
from tests import setup_checklist_support as s
from tests.migration_support import migrated_copy, run_alembic
from tests.postgres_only import POSTGRES_SQL
from tests.token_support import dealer_group_of


def _headers(client, db, dealership_id, *, roles=frozenset(), manager=False) -> dict[str, str]:
    user = s.manager(client, db, dealership_id, isDealerManager=manager)
    db.expire_all()
    dealership = db.get(Dealership, dealership_id)
    token = create_access_token(
        user_id=uuid.UUID(user["id"]),
        tenant_id=dealership_id,
        group_id=dealer_group_of(dealership_id),
        roles=frozenset(roles),
        is_dealer_manager=manager,
        entitlements=list_active_modules(db, dealership_id),
        entitlements_version=dealership.entitlements_version,
    )
    return {"Authorization": f"Bearer {token}"}


def _shop(client, db) -> p.Workshop:
    shop = p.workshop(client, db)
    db.add(ModuleEntitlement(dealership_id=shop.dealership_id, module=ModuleCode.AFTERSALES))
    db.commit()
    return shop


@pytest.fixture()
def shop(client, db_session) -> p.Workshop:
    return _shop(client, db_session)


@pytest.fixture()
def boss(client, db_session, shop) -> dict[str, str]:
    return _headers(client, db_session, shop.dealership_id, manager=True)


@pytest.fixture()
def desk(client, db_session, shop) -> dict[str, str]:
    return _headers(client, db_session, shop.dealership_id, roles={AccessRole.AFTERSALES})


def _base(shop) -> str:
    return f"/v1/dealerships/{shop.dealership_id}/planning"


def _resources(client, shop, headers) -> dict[str, dict]:
    response = client.get(f"{_base(shop)}/resources", headers=headers)
    assert response.status_code == 200, response.text
    return {item["id"]: item for item in response.json()["items"]}


def _patch(client, shop, headers, resource: dict, body: dict):
    return client.patch(
        f"{_base(shop)}/resources/{resource['id']}", json=body, headers={**headers, "If-Match": str(resource["version"])}
    )


def _tabs(resources: dict[str, dict]) -> list[str]:
    """What the board of a later ticket (AS6-11) shows from this read: a tab per department that
    has people or workplaces, and «Alle» — none for a Betrieb with one department."""

    held = in_list_order(department for item in resources.values() for department in item["departments"])
    return ["all", *held] if len(held) > 1 else []


def _reason(response) -> str | None:
    return response.json()["error"]["details"].get("reason")


# --- departments (ruling 293; check 666, the data) -------------------------------------------


def test_every_resource_is_werkstatt_until_told_otherwise_and_a_betrieb_of_one_department_has_no_tabs(
    client, shop, desk
):
    resources = _resources(client, shop, desk)

    assert {item["id"]: item["departments"] for item in resources.values()} == {
        str(shop.lift_1): ["workshop"], str(shop.lift_2): ["workshop"], str(shop.lea): ["workshop"],
        str(shop.max): ["workshop"],
    }
    assert _tabs(resources) == []


def test_a_person_also_in_carrosserie_is_read_in_both_and_the_board_can_tell_its_tabs(
    client, db_session, shop, boss, desk
):
    lea = _resources(client, shop, boss)[str(shop.lea)]

    changed = _patch(client, shop, boss, lea, {"departments": ["body_shop", "workshop", "body_shop"]})

    assert changed.status_code == 200, changed.text
    # Once each, in the list's order, whatever order or repetition was sent.
    assert (changed.json()["departments"], changed.json()["version"]) == (["workshop", "body_shop"], lea["version"] + 1)
    resources = _resources(client, shop, desk)
    assert _tabs(resources) == ["all", "workshop", "body_shop"]
    assert [item["id"] for item in resources.values() if "body_shop" in item["departments"]] == [str(shop.lea)]
    assert [item["id"] for item in resources.values() if "workshop" in item["departments"]] == [
        item["id"] for item in resources.values()
    ]
    audit = db_session.scalars(
        select(AuditEvent).where(AuditEvent.entity_id == shop.lea, AuditEvent.action == "update")
    ).all()[-1]
    assert (audit.before["departments"], audit.after["departments"]) == (["workshop"], ["workshop", "body_shop"])


def test_a_resource_is_created_in_the_departments_named_and_never_in_none(client, db_session, shop, boss):
    path = f"{_base(shop)}/resources"
    paint = client.post(path, json={
        "kind": "workplace", "name": "Kabine 1", "locationId": str(shop.location_id), "departments": ["paint_shop"],
    }, headers=boss)
    assert paint.status_code == 201, paint.text
    assert paint.json()["departments"] == ["paint_shop"]

    for refused in ([], ["kitchen"], ["workshop", "body_shop", "paint_shop", "workshop"]):
        response = client.post(path, json={
            "kind": "workplace", "name": "Kabine 2", "locationId": str(shop.location_id), "departments": refused,
        }, headers=boss)
        assert response.status_code == 422, (refused, response.text)
    lea = _resources(client, shop, boss)[str(shop.lea)]
    assert _patch(client, shop, boss, lea, {"departments": []}).status_code == 422
    # null leaves the set as it is.
    unchanged = _patch(client, shop, boss, lea, {"departments": None})
    assert (unchanged.status_code, unchanged.json()["departments"], unchanged.json()["version"]) == (
        200, ["workshop"], lea["version"],
    )


def test_the_service_never_writes_an_empty_set(db_session, client, shop):
    from app.planning.models.resource import Resource
    from app.planning.services import resources as service

    version = db_session.get(Resource, shop.lea).version
    with pytest.raises(ValueError, match="one department at least"):
        service.change_resource(
            db_session, dealership_id=shop.dealership_id, resource_id=shop.lea, expected_version=version,
            actor_id=shop.actor_id, changes={"departments": []},
        )
    db_session.rollback()


def test_the_department_list_is_the_shared_cores_three():
    assert [d.value for d in WorkshopDepartment] == ["workshop", "body_shop", "paint_shop"]


# --- the parking place -----------------------------------------------------------------------


def test_a_workplace_can_be_a_parking_place_and_a_person_never(client, db_session, shop, boss):
    created = client.post(f"{_base(shop)}/resources", json={
        "kind": "workplace", "name": "Parkplatz 4", "locationId": str(shop.location_id), "isParkingPlace": True,
    }, headers=boss)
    assert created.status_code == 201, created.text
    resources = _resources(client, shop, boss)
    assert resources[created.json()["id"]]["isParkingPlace"] is True
    assert (resources[str(shop.lift_1)]["isParkingPlace"], resources[str(shop.lea)]["isParkingPlace"]) == (False, None)

    lift = resources[str(shop.lift_1)]
    made = _patch(client, shop, boss, lift, {"isParkingPlace": True})
    assert (made.status_code, made.json()["isParkingPlace"]) == (200, True)
    refused = _patch(client, shop, boss, resources[str(shop.lea)], {"isParkingPlace": True})
    assert (refused.status_code, _reason(refused)) == (422, "planning_workplace_only")
    # Sent false to a person, it says what the person already is.
    assert _patch(client, shop, boss, resources[str(shop.lea)], {"isParkingPlace": False}).status_code == 200

    with pytest.raises(IntegrityError):
        db_session.execute(sa.update(Resource).where(Resource.id == shop.lea).values(is_parking_place=True))
    db_session.rollback()


# --- «nur zusammen» (ruling 286; check 613, the data) ---------------------------------------


def test_the_betrieb_marks_a_technician_type_nur_zusammen_and_a_persons_type_reads_it(client, shop, boss, desk):
    base = _base(shop)
    trained = client.post(f"{base}/technician-types", json={"name": "Automobil-Mechatroniker"}, headers=boss)
    apprentice = client.post(
        f"{base}/technician-types", json={"name": "Lernender", "onlyWithTrainedPerson": True}, headers=boss
    )
    assert (trained.status_code, apprentice.status_code) == (201, 201), apprentice.text
    assert (trained.json()["onlyWithTrainedPerson"], apprentice.json()["onlyWithTrainedPerson"]) == (False, True)

    resources = _resources(client, shop, boss)
    for person, kind in ((shop.max, apprentice.json()), (shop.lea, trained.json())):
        assert _patch(client, shop, boss, resources[str(person)], {"technicianTypeId": kind["id"]}).status_code == 200

    # What the rule of check 613 (AS6-07) will read: the type of each person on the job.
    types = {t["id"]: t for t in client.get(f"{base}/technician-types", headers=desk).json()["items"]}
    people = _resources(client, shop, desk)
    assert types[people[str(shop.max)]["technicianTypeId"]]["onlyWithTrainedPerson"] is True
    assert types[people[str(shop.lea)]["technicianTypeId"]]["onlyWithTrainedPerson"] is False

    entry = apprentice.json()
    unmarked = client.patch(
        f"{base}/technician-types/{entry['id']}", json={"onlyWithTrainedPerson": False},
        headers={**boss, "If-Match": str(entry["version"])},
    )
    assert (unmarked.status_code, unmarked.json()["onlyWithTrainedPerson"]) == (200, False)
    # Without If-Match, or on a stale version, nothing changes.
    assert client.patch(
        f"{base}/technician-types/{entry['id']}", json={"onlyWithTrainedPerson": True}, headers=boss
    ).status_code == 400
    assert client.patch(
        f"{base}/technician-types/{entry['id']}", json={"onlyWithTrainedPerson": True},
        headers={**boss, "If-Match": str(entry["version"])},
    ).status_code == 409


def test_the_mark_is_the_managers_to_set(client, shop, desk):
    response = client.post(
        f"{_base(shop)}/technician-types", json={"name": "Lernender", "onlyWithTrainedPerson": True}, headers=desk
    )
    assert response.status_code == 403


# --- the reason of a block --------------------------------------------------------------------


def test_a_block_carries_its_reason_on_the_day_and_in_its_fact(client, db_session, shop, desk):
    response = client.post(f"{_base(shop)}/blocks", json={
        "resourceIds": [str(shop.lea)], "startsAt": p.at(8).isoformat(), "endsAt": p.at(17).isoformat(),
        "blockReason": "school", "note": "Berufsschule",
    }, headers={**desk, "Idempotency-Key": str(uuid.uuid4())})

    assert response.status_code == 201, response.text
    block = response.json()["booking"]
    assert (block["blockReason"], block["note"]) == ("school", "Berufsschule")
    day = client.get(
        f"{_base(shop)}/day", params={"locationId": str(shop.location_id), "date": p.MONDAY.isoformat()}, headers=desk
    ).json()
    assert [b["blockReason"] for b in day["bookings"]] == ["school"]
    fact = db_session.scalar(
        select(OutboxMessage).where(OutboxMessage.aggregate_id == uuid.UUID(block["id"]))
    )
    assert (fact.event_type, fact.payload["blockReason"]) == (planning.BOOKING_BOOKED_EVENT, "school")


def test_a_block_without_a_reason_is_sonstiges_and_only_the_four_reasons_exist(client, db_session, shop, desk):
    path = f"{_base(shop)}/blocks"
    bare = client.post(path, json={
        "resourceIds": [str(shop.lift_1)], "startsAt": p.at(9).isoformat(), "endsAt": p.at(10).isoformat(),
    }, headers=desk)
    assert (bare.status_code, bare.json()["booking"]["blockReason"]) == (201, "other")
    assert [r.value for r in planning.BlockReason] == ["absent", "school", "course", "other"]
    for refused in ("sick", "illness", None):
        response = client.post(path, json={
            "resourceIds": [str(shop.lift_1)], "startsAt": p.at(11).isoformat(), "endsAt": p.at(12).isoformat(),
            "blockReason": refused,
        }, headers=desk)
        assert response.status_code == 422, (refused, response.text)
    # Work and slots carry none.
    work = p.work(db_session, shop, starts_at=p.at(13), ends_at=p.at(14), resources=[shop.lift_2]).booking
    assert work.block_reason is None


def test_the_database_holds_a_reason_on_every_block_and_on_nothing_else(client, db_session, shop):
    block = planning.block(
        db_session, dealership_id=shop.dealership_id, actor_id=shop.actor_id, resource_ids=[shop.lift_1],
        starts_at=p.at(9), ends_at=p.at(10), reason=planning.BlockReason.COURSE, idempotency_key=shop.keys(),
    ).booking
    assert block.block_reason is planning.BlockReason.COURSE
    with pytest.raises(IntegrityError):
        db_session.execute(sa.update(Booking).where(Booking.id == block.id).values(block_reason=None))
    db_session.rollback()


def test_a_retried_block_with_its_reason_writes_one_and_another_reason_under_the_key_is_refused(
    client, shop, desk
):
    headers = {**desk, "Idempotency-Key": str(uuid.uuid4())}
    body = {
        "resourceIds": [str(shop.lift_1)], "startsAt": p.at(9).isoformat(), "endsAt": p.at(10).isoformat(),
        "blockReason": "absent",
    }
    first = client.post(f"{_base(shop)}/blocks", json=body, headers=headers)
    again = client.post(f"{_base(shop)}/blocks", json=body, headers=headers)
    other = client.post(f"{_base(shop)}/blocks", json={**body, "blockReason": "course"}, headers=headers)

    assert (first.status_code, again.status_code) == (201, 201), again.text
    assert again.json()["booking"]["id"] == first.json()["booking"]["id"]
    assert other.status_code == 409, other.text


# --- for every ticket of the slice: 404 for another Betrieb, idempotency --------------------


def test_another_betrieb_reads_and_writes_nothing_of_these(client, db_session, shop, boss):
    stranger = _shop(client, db_session)
    stranger_boss = _headers(client, db_session, stranger.dealership_id, manager=True)
    lea = _resources(client, shop, boss)[str(shop.lea)]

    # Through its own path, another Betrieb's resource is not found.
    foreign = client.patch(
        f"{_base(stranger)}/resources/{lea['id']}", json={"departments": ["body_shop"]},
        headers={**stranger_boss, "If-Match": str(lea["version"])},
    )
    assert foreign.status_code == 404, foreign.text
    # Through the other Betrieb's path, 404 too (the tenant comes from the token).
    for response in (
        client.get(f"{_base(shop)}/resources/{lea['id']}", headers=stranger_boss),
        client.patch(
            f"{_base(shop)}/resources/{lea['id']}", json={"isParkingPlace": False},
            headers={**stranger_boss, "If-Match": str(lea["version"])},
        ),
        client.post(f"{_base(shop)}/blocks", json={
            "resourceIds": [str(shop.lea)], "startsAt": p.at(9).isoformat(), "endsAt": p.at(10).isoformat(),
            "blockReason": "absent",
        }, headers=stranger_boss),
        client.post(f"{_base(stranger)}/blocks", json={
            "resourceIds": [str(shop.lea)], "startsAt": p.at(9).isoformat(), "endsAt": p.at(10).isoformat(),
            "blockReason": "absent",
        }, headers=stranger_boss),
    ):
        assert response.status_code == 404, response.text
    assert _resources(client, shop, boss)[str(shop.lea)]["departments"] == ["workshop"]


def test_a_retried_create_with_departments_writes_one(client, db_session, shop, boss):
    headers = {**boss, "Idempotency-Key": str(uuid.uuid4())}
    body = {
        "kind": "workplace", "name": "Richtbank", "locationId": str(shop.location_id),
        "departments": ["body_shop"], "isParkingPlace": False,
    }
    first = client.post(f"{_base(shop)}/resources", json=body, headers=headers)
    again = client.post(f"{_base(shop)}/resources", json=body, headers=headers)

    assert (first.status_code, again.status_code) == (201, 201), again.text
    assert again.json()["id"] == first.json()["id"]
    assert db_session.scalar(
        select(sa.func.count()).select_from(Resource).where(Resource.name == "Richtbank")
    ) == 1


# --- the migration: what existing rows get ---------------------------------------------------

_BEFORE = "planning@8fb1233779c7"


@POSTGRES_SQL
def test_existing_resources_become_werkstatt_and_existing_blocks_sonstiges_and_back():
    tenant, location, lift, block = (uuid.uuid4() for _ in range(4))
    now = dt.datetime(2027, 1, 4, 8, tzinfo=dt.UTC)
    with migrated_copy() as url:
        engine = sa.create_engine(url)
        try:
            run_alembic(url, "downgrade", _BEFORE).expect_ok()
            with engine.begin() as conn:
                conn.execute(sa.text(
                    "INSERT INTO planning_resource (id, tenant_id, kind, location_id, location_label, "
                    "location_label_refreshed_at, name, is_active, sort_order, version, created_at, updated_at) "
                    "VALUES (:id, :tenant, 'workplace', :location, 'Hauptsitz', :now, 'Bühne 1', true, 0, 1, :now, :now)"
                ), {"id": lift, "tenant": tenant, "location": location, "now": now})
                conn.execute(sa.text(
                    "INSERT INTO planning_booking (id, tenant_id, kind, status, starts_at, ends_at, note, version, "
                    "created_at, updated_at) "
                    "VALUES (:id, :tenant, 'block', 'booked', :now, :later, 'Wartung', 1, :now, :now)"
                ), {"id": block, "tenant": tenant, "now": now, "later": now + dt.timedelta(hours=2)})

            run_alembic(url, "upgrade", "heads").expect_ok()
            with engine.connect() as conn:
                departments = conn.execute(sa.text(
                    "SELECT department FROM planning_resource_department WHERE resource_id = :id"
                ), {"id": lift}).scalars().all()
                parking = conn.execute(
                    sa.text("SELECT is_parking_place FROM planning_resource WHERE id = :id"), {"id": lift}
                ).scalar()
                reason, note = conn.execute(
                    sa.text("SELECT block_reason, note FROM planning_booking WHERE id = :id"), {"id": block}
                ).one()
            assert (departments, parking, reason, note) == (["workshop"], False, "other", "Wartung")

            run_alembic(url, "downgrade", _BEFORE).expect_ok()
            columns = {c["name"] for c in sa.inspect(engine).get_columns("planning_booking")}
            assert "block_reason" not in columns
            assert not sa.inspect(engine).has_table("planning_resource_department")
            run_alembic(url, "upgrade", "heads").expect_ok()
        finally:
            engine.dispose()
