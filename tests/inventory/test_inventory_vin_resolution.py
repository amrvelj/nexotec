"""KAN-244 and KAN-257: how Stock turns a VIN into a vehicle-mdm record.

KAN-244 (Anto ticked A + C): a VIN sent to `POST /v1/inventory/stock-items`
is normalised (upper-cased, every whitespace character removed) and then
validated as vehicle-mdm validates it; one still malformed is a 422. A
`vehicleId` the client sent with a VIN is ignored: the record is found or
created from the VIN. Since KAN-554 (ADR-116; Anto, 2026-11-05, option A)
that happens at purchase booking, not on create — a create with a VIN lands
in pipeline carrying it and writes nothing to vehicle-mdm.

KAN-324 (Anto, 2026-10-12, option A): a create WITHOUT a VIN refuses a
`vehicleId` with 422 `vehicle_id_requires_vin` — before KAN-324 it was
stored — a vehicle nobody had checked exists, or another car's — until a
promotion replaced it. The promotion's own `vin` argument is normalised and
validated as the create's is.

KAN-257: two writers resolving a VIN vehicle-mdm has never seen both miss
the lookup and both insert; vehicle-mdm's own unique index refuses the
second. The loser resolves the VIN to the record the winner created
(FR-V-15: same VIN, same car) and carries on — it then promotes, or is
refused with `vin_already_in_stock` when the winner took the car into the
same dealership's stock. Since KAN-554 only promotion resolves a VIN; a
create racing another create of the same VIN is refused by the index.
"""

import os
import uuid

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.auth import AccessRole, create_access_token
from app.core.errors import ConflictError, UnprocessableEntityError
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import LifecycleStatus, StockItem, StockItemCondition
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services import stock_item as stock_item_service
from app.inventory.services.pipeline import promote_to_vehicle_mdm
from app.inventory.services.stock_item import create_stock_item
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.public import create_or_get_vehicle_mdm
from app.vehicle.services import vehicle_mdm as vehicle_mdm_service
from tests.configuration_test_support import stock_configuration_id
from tests.dealership_support import valid_uid
from tests.stock_support import supplier_for_item
from tests.token_support import dealer_group_of, give_vat_rate

VIN = "WVWZZZ1KZAW000001"

_postgres_only = pytest.mark.skipif(
    not os.environ.get("DMS_TEST_DATABASE_URL"),
    reason="the insert race needs a second connection that sees the first one's commit — Postgres lane",
)


def _bearer(tenant_id: uuid.UUID | None = None, user_id: uuid.UUID | None = None) -> dict[str, str]:
    tid = tenant_id or uuid.uuid4()
    token = create_access_token(
        user_id=user_id or uuid.uuid4(), tenant_id=tid, group_id=dealer_group_of(str(tid)),
        roles=frozenset({AccessRole.INVENTORY}), is_dealer_manager=False,
    )
    return {"Authorization": f"Bearer {token}"}


def _post(client, db_session, headers, **fields):
    body = {
        "vehicleLabel": "Volkswagen Golf", "condition": "used",
        "configurationId": stock_configuration_id(db_session, headers), **fields,
    }
    return client.post("/v1/inventory/stock-items", json=body, headers=headers)


def _dealership(client) -> uuid.UUID:
    """A real dealership: booking a purchase reads its VAT rate."""

    payload = {
        "legalName": "Garage Musterbetrieb AG",
        "franchiseType": "independent",
        "address": {"street": "Bahnhofstrasse", "houseNumber": "1", "postalCode": "8001", "locality": "Zürich", "canton": "ZH"},
        "phone": "+41441234567",
        "uid": valid_uid(),
    }
    admin = create_access_token(
        user_id=uuid.uuid4(), tenant_id=uuid.uuid4(), group_id=uuid.uuid4(), roles=frozenset({AccessRole.PLATFORM_ADMIN})
    )
    response = client.post("/v1/dealerships", json=payload, headers={"Authorization": f"Bearer {admin}"})
    assert response.status_code == 201, response.text
    give_vat_rate(response.json()["id"])
    return uuid.UUID(response.json()["id"])


def _book(client, db_session, headers, item: dict, **extra):
    body = {
        "supplierContactId": supplier_for_item(db_session, item["id"]), "supplierIsVatRegistered": False, "odometerKm": 42_000, "keyCount": 2,
        "purchasePrice": "8000.00", "purchaseDate": "2026-10-30", **extra,
    }
    return client.post(
        f"/v1/inventory/stock-items/{item['id']}/purchase", json=body,
        headers={**headers, "If-Match": str(item["version"])},
    )


def _vehicle_by_vin(db_session, vin: str) -> VehicleMdm | None:
    return db_session.scalar(select(VehicleMdm).where(VehicleMdm.vin == vin))


def _stock_item_count(db_session) -> int:
    return db_session.scalar(select(func.count()).select_from(StockItem))


# --- KAN-244 A: the VIN is normalised, then validated ------------------------


@pytest.mark.parametrize(
    "spelling",
    [
        VIN.lower(),
        "WVW ZZZ 1KZ AW0 00001",
        " wvwzzz1kzaw000001 ",
        "WVWZZZ1KZ\tAW000001\n",
        "wVw-ZZZ1KZAW000001".replace("-", " "),  # a no-break space pasted from a document
    ],
)
def test_a_differently_spelled_vin_another_item_holds_is_a_duplicate(client, spelling, db_session):
    headers = _bearer()
    first = _post(client, db_session, headers, vin=VIN)
    assert first.status_code == 201, first.text

    second = _post(client, db_session, headers, vin=spelling)

    assert second.status_code == 409, second.text
    assert second.json()["error"]["details"] == {
        "reason": "vin_already_in_stock",
        "stockItemId": first.json()["id"],
        "stockNumber": first.json()["stockNumber"],
    }


def test_the_vin_is_stored_as_vehicle_mdm_spells_it(client, db_session):
    created = _post(client, db_session, _bearer(), vin=" wvw zzz1kzaw000001 ")

    assert created.status_code == 201, created.text
    assert created.json()["vin"] == VIN
    # KAN-554: a pipeline item carrying its VIN; vehicle-mdm is not written.
    assert created.json()["lifecycleStatus"] == "pipeline"
    assert created.json()["vehicleId"] is None
    assert _vehicle_by_vin(db_session, VIN) is None


@pytest.mark.parametrize(
    "malformed",
    [
        "WVWZZZ1KZAW00000",  # 16 characters
        "WVWZZZ1KZAW0000011",  # 18 characters
        "WVWZZZ1KZAI000001",  # I is never in a VIN
        "WVWZZZ1KZAO000001",  # nor O
        "WVWZZZ1KZAQ000001",  # nor Q
        "WVWZZZ1KZAW00000-",
        "",
        "   ",
    ],
)
def test_a_vin_still_malformed_after_normalising_is_422_and_writes_nothing(client, db_session, malformed):
    refused = _post(client, db_session, _bearer(), vin=malformed)

    assert refused.status_code == 422, refused.text
    errors = refused.json()["error"]["details"]["errors"]
    assert [e["loc"] for e in errors] == [["body", "vin"]]
    assert _stock_item_count(db_session) == 0
    assert db_session.scalar(select(func.count()).select_from(VehicleMdm)) == 0


# --- KAN-244 C, KAN-554 A: the vehicle is resolved from the VIN, at purchase ---


def test_a_create_with_a_vin_ignores_the_clients_vehicle_id_and_writes_nothing_to_vehicle_mdm(client, db_session):
    someone_elses = uuid.uuid4()

    created = _post(client, db_session, _bearer(), vin=VIN, vehicleId=str(someone_elses))

    assert created.status_code == 201, created.text
    assert created.json()["vehicleId"] is None
    assert db_session.scalar(select(func.count()).select_from(VehicleMdm)) == 0


def test_a_create_with_a_vin_never_looks_the_vin_up_in_vehicle_mdm(client, db_session, monkeypatch):
    """KAN-554 option A: the create does not ask vehicle-mdm at all — a car
    not yet bought has no record there (ADR-045, ADR-103)."""

    def refuse(*_args, **_kwargs):
        raise AssertionError("a stock create must not look a VIN up in vehicle-mdm")

    monkeypatch.setattr(vehicle_mdm_service, "get_vehicle_mdm_by_vin", refuse)

    created = _post(client, db_session, _bearer(), vin=VIN)

    assert created.status_code == 201, created.text


def test_the_vehicle_a_purchase_resolves_names_the_user_who_booked_it(client, db_session):
    """KAN-243: a null created_by means a system write; a user's booking is
    not one. Since KAN-554 the record of a car created with its VIN is
    created when its purchase is booked."""

    booker = uuid.uuid4()
    tenant_id = _dealership(client)
    created = _post(client, db_session, _bearer(tenant_id), vin=VIN)
    assert created.status_code == 201, created.text

    booked = _book(client, db_session, _bearer(tenant_id, user_id=booker), created.json())

    assert booked.status_code == 200, booked.text
    assert _vehicle_by_vin(db_session, VIN).created_by == booker


def test_the_purchase_of_a_car_created_with_a_vin_vehicle_mdm_knows_uses_that_record(client, db_session):
    known, _created = create_or_get_vehicle_mdm(db_session, vin=VIN)
    other, _created = create_or_get_vehicle_mdm(db_session, vin="ZFA31200000123456")
    tenant_id = _dealership(client)
    created = _post(client, db_session, _bearer(tenant_id), vin=VIN.lower(), vehicleId=str(other.id))
    assert created.status_code == 201, created.text
    assert created.json()["vehicleId"] is None

    booked = _book(client, db_session, _bearer(tenant_id), created.json())

    assert booked.status_code == 200, booked.text
    assert booked.json()["vehicleId"] == str(known.id)
    assert booked.json()["lifecycleStatus"] == "in_stock"
    assert db_session.scalar(select(func.count()).select_from(VehicleMdm)) == 2


# --- KAN-324 A: without a VIN there is no vehicle to name -----------------------


def test_a_create_without_a_vin_refuses_a_vehicle_id_and_writes_nothing(client, db_session):
    """KAN-324 (Anto, option A): a pipeline item has no vehicle until its VIN
    arrives — a vehicleId sent without a VIN is refused, never stored
    unverified. Before KAN-324 this create answered 201 with the vehicleId as
    sent — a vehicle-mdm record nobody had checked exists, or another car's —
    and the item carried it until a promotion replaced it."""

    refused = _post(client, db_session, _bearer(), vehicleId=str(uuid.uuid4()))

    assert refused.status_code == 422, refused.text
    body = refused.json()["error"]
    assert body["code"] == "unprocessable_entity"
    errors = body["details"]["errors"]
    assert [e["type"] for e in errors] == ["vehicle_id_requires_vin"]
    assert [e["loc"] for e in errors] == [["body"]]
    assert _stock_item_count(db_session) == 0
    # The configuration the body names published its own event (KAN-463);
    # Stock published nothing.
    inventory_events = select(func.count()).select_from(OutboxMessage).where(OutboxMessage.producer == "inventory")
    assert db_session.scalar(inventory_events) == 0


def test_a_create_without_a_vin_and_without_a_vehicle_id_is_still_a_pipeline_item(client, db_session):
    created = _post(client, db_session, _bearer())

    assert created.status_code == 201, created.text
    assert created.json()["vehicleId"] is None
    assert created.json()["vin"] is None
    assert created.json()["lifecycleStatus"] == "pipeline"


def test_the_schema_itself_refuses_a_vehicle_id_without_a_vin():
    """The rule lives on `StockItemCreate`, so every caller — the HTTP route,
    the contract-confirmation consumer, a script — meets it, not only the
    route."""

    with pytest.raises(ValidationError) as refused:
        StockItemCreate(vehicle_label="Volkswagen Golf", condition=StockItemCondition.USED, vehicle_id=uuid.uuid4())

    assert [e["type"] for e in refused.value.errors()] == ["vehicle_id_requires_vin"]
    # With a VIN the pair is accepted (the service then ignores the vehicleId, KAN-244 C; KAN-554).
    StockItemCreate(vehicle_label="Volkswagen Golf", condition=StockItemCondition.USED, vehicle_id=uuid.uuid4(), vin=VIN)


def test_the_openapi_says_vehicle_id_is_ignored_with_a_vin_and_refused_without(client):
    schema = client.get("/openapi.json").json()["components"]["schemas"]["StockItemCreateRequest"]["properties"]

    assert "Ignored when `vin` is sent" in schema["vehicleId"]["description"]
    assert "refused" in schema["vehicleId"]["description"]
    assert "vehicle_id_requires_vin" in schema["vehicleId"]["description"]
    assert "stored as sent" not in schema["vehicleId"]["description"]
    assert "normalised" in schema["vin"]["description"].lower()


# --- KAN-324: the promotion's VIN is normalised and validated as the create's is ---


@pytest.mark.parametrize(
    "spelling",
    [VIN.lower(), "WVW ZZZ 1KZ AW0 00001", " wvwzzz1kzaw000001 ", "WVWZZZ1KZ\tAW000001\n"],
)
def test_a_promotion_normalises_its_vin_before_anything_else(db_session, spelling):
    tenant_id = uuid.uuid4()
    trade_in = _pipeline(db_session, tenant_id)

    promoted = promote_to_vehicle_mdm(db_session, item=trade_in, vin=spelling)

    assert promoted.lifecycle_status == LifecycleStatus.IN_STOCK
    assert promoted.vin == VIN
    vehicle = _vehicle_by_vin(db_session, VIN)
    assert vehicle is not None
    assert promoted.vehicle_id == vehicle.id
    assert db_session.scalar(select(func.count()).select_from(VehicleMdm)) == 1
    event = db_session.scalar(
        select(OutboxMessage).where(
            OutboxMessage.event_type == "inventory.pipeline_vehicle.vin_assigned",
            OutboxMessage.aggregate_id == trade_in.id,
        )
    )
    assert event is not None
    assert event.payload["vin"] == VIN


def test_a_promotion_retried_with_another_spelling_of_the_same_vin_is_the_idempotent_no_op(db_session):
    tenant_id = uuid.uuid4()
    trade_in = _pipeline(db_session, tenant_id)
    promote_to_vehicle_mdm(db_session, item=trade_in, vin=VIN)

    again = promote_to_vehicle_mdm(db_session, item=trade_in, vin=" " + VIN.lower() + " ")

    assert again.vin == VIN
    events = db_session.scalar(
        select(func.count()).select_from(OutboxMessage).where(
            OutboxMessage.event_type == "inventory.pipeline_vehicle.vin_assigned",
            OutboxMessage.aggregate_id == trade_in.id,
        )
    )
    assert events == 1


def test_a_differently_spelled_vin_of_a_car_in_stock_is_a_duplicate_on_promotion_too(db_session):
    tenant_id = uuid.uuid4()
    held = create_stock_item(
        db_session, tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Volkswagen Golf", condition=StockItemCondition.USED, vin=VIN),
        actor_id=None,
    )
    trade_in = _pipeline(db_session, tenant_id)

    with pytest.raises(ConflictError) as refused:
        promote_to_vehicle_mdm(db_session, item=trade_in, vin=VIN.lower())

    assert refused.value.details == {
        "reason": "vin_already_in_stock", "stockItemId": str(held.id), "stockNumber": held.stock_number,
    }


@pytest.mark.parametrize(
    "malformed",
    [
        "WVWZZZ1KZAW00000",  # 16 characters
        "WVWZZZ1KZAW0000011",  # 18 characters
        "wvwzzz1kzai000001",  # I is never in a VIN, whatever the case
        "WVWZZZ1KZAO000001",  # nor O
        "WVWZZZ1KZAQ000001",  # nor Q
        "WVWZZZ1KZAW00000-",
        "",
        "   ",
    ],
)
def test_a_promotion_with_a_vin_still_malformed_after_normalising_is_422_and_writes_nothing(db_session, malformed):
    tenant_id = uuid.uuid4()
    trade_in = _pipeline(db_session, tenant_id)
    events_before = db_session.scalar(select(func.count()).select_from(OutboxMessage))

    with pytest.raises(UnprocessableEntityError) as refused:
        promote_to_vehicle_mdm(db_session, item=trade_in, vin=malformed)

    assert refused.value.details == {"reason": "invalid_vin"}
    db_session.rollback()
    db_session.refresh(trade_in)
    assert trade_in.lifecycle_status == LifecycleStatus.PIPELINE
    assert trade_in.vin is None
    assert trade_in.vehicle_id is None
    assert db_session.scalar(select(func.count()).select_from(VehicleMdm)) == 0
    assert db_session.scalar(select(func.count()).select_from(OutboxMessage)) == events_before


def test_the_schema_docstring_no_longer_claims_vin_is_never_writable():
    import app.inventory.schemas.stock_item as schemas

    assert "never writable" not in (schemas.__doc__ or "")


# --- KAN-257: losing vehicle-mdm's insert race -------------------------------


def _lose_the_first_lookup(monkeypatch, engine, *, winner) -> list[str]:
    """The race, made deterministic: the first VIN lookup misses while
    another writer (`winner`, on a connection of its own) creates — and
    commits — the same VIN first. Every later lookup is the real one."""

    real_lookup = vehicle_mdm_service.get_vehicle_mdm_by_vin
    misses: list[str] = []

    def lookup(db, vin):
        if not misses:
            misses.append(vin)
            with Session(bind=engine, autoflush=False, expire_on_commit=False) as other:
                winner(other, vin)
            return None
        return real_lookup(db, vin)

    monkeypatch.setattr(vehicle_mdm_service, "get_vehicle_mdm_by_vin", lookup)
    return misses


def _pipeline(db_session, tenant_id: uuid.UUID) -> StockItem:
    return create_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="Volkswagen Golf (Eintausch)", condition=StockItemCondition.USED),
        actor_id=uuid.uuid4(),
    )


@_postgres_only
def test_a_promotion_that_loses_the_insert_race_promotes_onto_the_winners_record(db_session, engine, monkeypatch):
    """The winner is another dealership taking the same car (a VIN is
    global, stock is per dealership): this dealership's promotion goes on."""

    tenant_id = uuid.uuid4()
    trade_in = _pipeline(db_session, tenant_id)
    winners: list[uuid.UUID] = []

    def another_dealership_promotes(other, vin):
        winners.append(vehicle_mdm_service.create_vehicle_mdm(other, vin=vin, catalogue_variant_id=None).id)

    misses = _lose_the_first_lookup(monkeypatch, engine, winner=another_dealership_promotes)

    promoted = promote_to_vehicle_mdm(db_session, item=trade_in, vin=VIN)

    assert misses == [VIN]  # the race really happened
    assert promoted.lifecycle_status == LifecycleStatus.IN_STOCK
    assert promoted.vin == VIN
    assert promoted.vehicle_id == winners[0]
    assert db_session.scalar(select(func.count()).select_from(VehicleMdm)) == 1


@_postgres_only
def test_a_promotion_that_loses_the_race_to_its_own_dealership_is_refused_vin_already_in_stock(
    db_session, engine, monkeypatch
):
    """The winner took the car into this dealership's stock: the loser
    resolves the VIN, then the in-stock rule refuses it with its reason."""

    tenant_id = uuid.uuid4()
    trade_in = _pipeline(db_session, tenant_id)
    held: list[StockItem] = []

    def the_same_dealership_takes_the_car_in(other, vin):
        # A promotion's order: vehicle-mdm first (its own commit), then the item.
        vehicle_mdm_service.create_vehicle_mdm(other, vin=vin, catalogue_variant_id=None)
        held.append(
            create_stock_item(
                other, tenant_id=tenant_id,
                data=StockItemCreate(vehicle_label="Volkswagen Golf", condition=StockItemCondition.USED, vin=vin),
                actor_id=None,
            )
        )

    _lose_the_first_lookup(monkeypatch, engine, winner=the_same_dealership_takes_the_car_in)

    with pytest.raises(ConflictError) as refused:
        promote_to_vehicle_mdm(db_session, item=trade_in, vin=VIN)

    assert refused.value.details == {
        "reason": "vin_already_in_stock",
        "stockItemId": str(held[0].id),
        "stockNumber": held[0].stock_number,
    }
    db_session.rollback()
    db_session.refresh(trade_in)
    assert trade_in.lifecycle_status == LifecycleStatus.PIPELINE
    assert trade_in.vehicle_id is None


@_postgres_only
def test_losing_the_race_never_discards_the_callers_own_pending_work(db_session, engine, monkeypatch):
    """vehicle-mdm's guard rolls back the session it is handed. Stock hands
    it a session of its own, so the caller's pending rows survive the lost
    race, and are not committed by vehicle-mdm's commit either."""

    tenant_id = uuid.uuid4()
    trade_in = _pipeline(db_session, tenant_id)
    callers_work = stock_item_service._build_and_flush_stock_item(
        db_session,
        tenant_id=tenant_id,
        data=StockItemCreate(vehicle_label="The caller's own pending item", condition=StockItemCondition.NEW),
        actor_id=None,
        pipeline_ref=None,
    )

    def another_dealership_promotes(other, vin):
        vehicle_mdm_service.create_vehicle_mdm(other, vin=vin, catalogue_variant_id=None)

    _lose_the_first_lookup(monkeypatch, engine, winner=another_dealership_promotes)

    promote_to_vehicle_mdm(db_session, item=trade_in, vin=VIN)

    # promote_to_vehicle_mdm commits its caller's transaction at its end, as
    # it always has; the pending row is in it, not lost.
    assert db_session.scalar(select(StockItem.id).where(StockItem.id == callers_work.id)) == callers_work.id


@_postgres_only
def test_a_create_that_loses_the_race_to_its_own_dealership_is_409_vin_already_in_stock(
    client, db_session, engine, monkeypatch
):
    """Two creates of one VIN both pass the check; the index refuses the
    second, and the create maps that to the same 409 (KAN-111). Since
    KAN-554 the winner is another create — a pipeline item carrying the VIN."""

    tenant_id = uuid.uuid4()
    held: list[StockItem] = []
    raced: list[str] = []
    real_check = stock_item_service._check_vin_not_in_stock

    def the_same_dealership_takes_the_car_in_first(db, *, tenant_id, vin, excluding=None):
        real_check(db, tenant_id=tenant_id, vin=vin, excluding=excluding)
        if not raced:  # once: the winner's own create runs this check too
            raced.append(vin)
            with Session(bind=engine, autoflush=False, expire_on_commit=False) as other:
                held.append(
                    create_stock_item(
                        other, tenant_id=tenant_id,
                        data=StockItemCreate(vehicle_label="Volkswagen Golf", condition=StockItemCondition.USED, vin=vin),
                        actor_id=None,
                    )
                )

    monkeypatch.setattr(stock_item_service, "_check_vin_not_in_stock", the_same_dealership_takes_the_car_in_first)
    # KAN-1263: the create's «already held» read runs under a lock the winner has released by
    # now and would see its item; left out, so the index is what answers.
    monkeypatch.setattr(stock_item_service.stock_holding, "held_with_vin", lambda *a, **k: None)

    refused = _post(client, db_session, _bearer(tenant_id), vin=VIN)

    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"] == {
        "reason": "vin_already_in_stock",
        "stockItemId": str(held[0].id),
        "stockNumber": held[0].stock_number,
    }
