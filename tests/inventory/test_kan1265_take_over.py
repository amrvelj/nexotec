"""KAN-1265 PR 12a: «Technische Angaben» — what the purchase records of the car's take-over (Anto,
25.12.2026, rulings bb–dd). Over HTTP, on Postgres.

- The booking takes `odometerKm`, `keyCount`, `tyres` and `takeOverCondition`; the km and the keys are
  required since PR 12b (ruling bb). The km becomes the car's (and so the record's reading, through
  `vin_assigned`), and a changed km is `commercial_changed` (ADR-115).
- A km below the one known before — the trade-in's valuation's, else the one recorded of the car (its
  km, else its configuration's), on every car (ruling hh) — is booked and marked, never refused: the read's `odometerBelowEarlier` (while the km stays below) and its own
  audit row, shown in the «Verlauf» (ruling cc).
- Keys, tyres and the condition change later on a bought car (`PATCH …/take-over`, If-Match,
  `stock_acquisition`), one audit row per changed field (ruling dd); the storno clears them, the km
  stays.
"""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.core.audit import list_audit_events
from app.core.outbox_model import OutboxMessage
from app.inventory.models.stock_item import EarlierOdometerSource, StockItem, StockItemCondition
from app.inventory.schemas.purchase import RecordPurchaseRequest
from app.inventory.schemas.stock_item import StockItemCreate
from app.inventory.services.odometer_mark import earlier_odometer
from app.inventory.services.purchase import record_purchase
from app.inventory.services.stock_item import create_stock_item
from app.inventory.services.website_listing import list_on_website
from app.valuation.models.valuation import ValuationSource
from app.valuation.public import valuation_mileage
from app.valuation.schemas.valuation import ValuationCreate
from app.valuation.services.valuation import create_valuation
from tests.inventory.test_kan1265_history import _garage, _headers, _history, _in_session, _storno
from tests.stock_support import supplier_contact
from tests.token_support import dealer_group_of
from tests.vin_support import unique_vin
from tests.website_listing_support import ready_item, website_ready_dealership


def _car(engine, betrieb: str, *, odometer_km: int | None = None) -> uuid.UUID:
    def work(session):
        return create_stock_item(
            session,
            tenant_id=uuid.UUID(betrieb),
            data=StockItemCreate(
                vehicle_label="Škoda Kodiaq", condition=StockItemCondition.USED, vin=unique_vin(), odometer_km=odometer_km
            ),
            actor_id=None,
        ).id

    return _in_session(engine, work)


def _read(client, headers, item_id) -> dict:
    response = client.get(f"/v1/inventory/stock-items/{item_id}", headers=headers)
    assert response.status_code == 200, response.text
    return response.json()


_LEFT_OUT = object()


def _book(client, engine, headers, betrieb: str, item_id, **take_over):
    contact_id = _in_session(engine, lambda s: supplier_contact(s, tenant_id=uuid.UUID(betrieb), name="Peter Graf"))
    body = {
        "supplierContactId": str(contact_id),
        "odometerKm": 42_000,
        "keyCount": 2,
        "supplierIsVatRegistered": False,
        "purchasePrice": "20000.00",
        "purchaseDate": "2026-12-20",
        **take_over,
    }
    body = {key: value for key, value in body.items() if value is not _LEFT_OUT}
    version = _read(client, headers, item_id)["version"]
    return client.post(
        f"/v1/inventory/stock-items/{item_id}/purchase", json=body, headers={**headers, "If-Match": str(version)}
    )


def _take_over(client, headers, item_id, body: dict):
    version = _read(client, headers, item_id)["version"]
    return client.patch(
        f"/v1/inventory/stock-items/{item_id}/take-over", json=body, headers={**headers, "If-Match": str(version)}
    )


def _rows(engine, item_id, *actions: str) -> list:
    def work(session):
        item = session.get(StockItem, item_id)
        rows = list_audit_events(session, entity_type="stock_item", entity_id=item.id, tenant_id=item.tenant_id)
        return [row for row in rows if row.action in actions]

    return _in_session(engine, work)


def _events(engine, item_id, event_type: str) -> list[dict]:
    return _in_session(
        engine,
        lambda s: [
            m.payload
            for m in s.scalars(
                select(OutboxMessage).where(OutboxMessage.event_type == event_type, OutboxMessage.aggregate_id == item_id)
            )
        ],
    )


def test_the_booking_records_the_take_over_and_the_km_becomes_the_cars(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb)

    response = _book(
        client, engine, headers, betrieb, item_id,
        odometerKm=41_000, keyCount=2, tyres="summer_and_winter", takeOverCondition="  Kratzer hinten links ",
    )

    assert response.status_code == 200, response.text
    read = response.json()
    assert (read["odometerKm"], read["keyCount"], read["tyres"]) == (41_000, 2, "summer_and_winter")
    assert read["takeOverCondition"] == "Kratzer hinten links"
    assert read["odometerBelowEarlier"] is None  # nothing was known before
    [booked] = _rows(engine, item_id, "purchase_booked")
    assert {k: booked.after[k] for k in ("odometerKm", "keyCount", "tyres", "takeOverCondition")} == {
        "odometerKm": 41_000, "keyCount": 2, "tyres": "summer_and_winter", "takeOverCondition": "Kratzer hinten links",
    }
    # The record learns the km from the promotion's fact; open offers from the commercial change.
    [assigned] = _events(engine, item_id, "inventory.pipeline_vehicle.vin_assigned")
    assert assigned["odometerKm"] == 41_000
    [changed] = _events(engine, item_id, "inventory.stock_item.commercial_changed")
    assert changed["changedFields"] == ["odometerKm"]


@pytest.mark.parametrize("left_out", ["odometerKm", "keyCount"])
def test_a_booking_without_the_km_or_the_keys_is_refused_and_writes_nothing(client, engine, left_out):
    """Ruling bb (KAN-1265 PR 12b): the take-over km and the number of keys are needed to book, on every car."""

    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, odometer_km=30_000)
    version = _read(client, headers, item_id)["version"]

    response = _book(client, engine, headers, betrieb, item_id, **{left_out: _LEFT_OUT})

    assert response.status_code == 422, response.text
    assert [e["loc"][-1] for e in response.json()["error"]["details"]["errors"]] == [left_out]
    after = _read(client, headers, item_id)
    assert (after["version"], after["lifecycleStatus"], after["odometerKm"]) == (version, "pipeline", 30_000)
    assert _events(engine, item_id, "inventory.stock_item.commercial_changed") == []


def test_a_booking_at_the_cars_own_km_publishes_no_change(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, odometer_km=30_000)

    response = _book(client, engine, headers, betrieb, item_id, odometerKm=30_000)

    assert response.status_code == 200, response.text
    assert response.json()["odometerBelowEarlier"] is None
    assert _events(engine, item_id, "inventory.stock_item.commercial_changed") == []


def test_a_km_below_the_one_recorded_is_booked_marked_and_shown_until_corrected(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, odometer_km=50_000)

    response = _book(client, engine, headers, betrieb, item_id, odometerKm=48_000, keyCount=1)

    assert response.status_code == 200, response.text
    assert response.json()["odometerBelowEarlier"] == {"earlierKm": 50_000, "source": "recorded"}
    [mark] = _rows(engine, item_id, "odometer_below_at_purchase")
    assert (mark.before, mark.after) == ({"odometerKm": 50_000, "source": "recorded"}, {"odometerKm": 48_000})
    [entry] = [e for e in _history(client, headers, item_id) if e["kind"] == "odometer_below_at_purchase"]
    assert {k: entry["params"][k] for k in ("odometerKm", "earlierOdometerKm", "earlierOdometerSource")} == {
        "odometerKm": 48_000, "earlierOdometerKm": 50_000, "earlierOdometerSource": "recorded",
    }

    version = _read(client, headers, item_id)["version"]
    patched = client.patch(
        f"/v1/inventory/stock-items/{item_id}", json={"odometerKm": 50_500}, headers={**headers, "If-Match": str(version)}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["odometerBelowEarlier"] is None


def test_a_trade_ins_valuation_km_is_the_one_compared(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    below, above = _car(engine, betrieb, odometer_km=30_000), _car(engine, betrieb, odometer_km=30_000)

    def valued(session):
        valuation = create_valuation(
            session,
            tenant_id=uuid.UUID(betrieb),
            group_id=dealer_group_of(betrieb),
            data=ValuationCreate(
                vin=unique_vin(), vehicle_make="Škoda", vehicle_model="Kodiaq", mileage=60_000,
                source=ValuationSource.MANUAL, final_offer=Decimal("18000.00"),
            ),
            actor_id=uuid.uuid4(),
        )
        for item_id in (below, above):
            session.get(StockItem, item_id).valuation_ref_id = valuation.id
        session.commit()
        return valuation.id

    valuation_id = _in_session(engine, valued)

    assert _book(client, engine, headers, betrieb, below, odometerKm=55_000, keyCount=2).json()[
        "odometerBelowEarlier"
    ] == {"earlierKm": 60_000, "source": "valuation"}
    assert _book(client, engine, headers, betrieb, above, odometerKm=60_000, keyCount=2).json()["odometerBelowEarlier"] is None
    assert _rows(engine, above, "odometer_below_at_purchase") == []
    # Tenant-private (ADR-029): another Betrieb's valuation reads as none.
    assert _in_session(engine, lambda s: valuation_mileage(s, tenant_id=uuid.uuid4(), valuation_id=valuation_id)) is None


def _earlier(client, headers, item_id):
    return client.get(f"/v1/inventory/stock-items/{item_id}/earlier-odometer", headers=headers)


def test_the_purchase_reads_the_km_the_booking_compares_with(client, engine):
    """PR 12b (rulings ii, jj): the form's hint and amber line read the booking's own comparison, never a guess."""

    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    unknown, recorded, valued = _car(engine, betrieb), _car(engine, betrieb, odometer_km=30_000), _car(
        engine, betrieb, odometer_km=30_000
    )

    def with_valuation(session):
        valuation = create_valuation(
            session,
            tenant_id=uuid.UUID(betrieb),
            group_id=dealer_group_of(betrieb),
            data=ValuationCreate(
                vin=unique_vin(), vehicle_make="Škoda", vehicle_model="Kodiaq", mileage=45_000,
                source=ValuationSource.MANUAL, final_offer=Decimal("18000.00"),
            ),
            actor_id=uuid.uuid4(),
        )
        session.get(StockItem, valued).valuation_ref_id = valuation.id
        session.commit()

    _in_session(engine, with_valuation)

    assert _earlier(client, headers, unknown).json() == {"km": None, "source": None}
    assert _earlier(client, headers, recorded).json() == {"km": 30_000, "source": "recorded"}
    assert _earlier(client, headers, valued).json() == {"km": 45_000, "source": "valuation"}
    # Another Betrieb's car is not found (rule 7), and an unknown id neither.
    other = _headers(engine, _garage(client, engine))
    assert _earlier(client, other, recorded).status_code == 404
    assert _earlier(client, headers, uuid.uuid4()).status_code == 404


def test_keys_tyres_and_the_condition_change_later_each_audited(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb)

    refused = _take_over(client, headers, item_id, {"keyCount": 1})
    assert refused.status_code == 409, refused.text
    assert refused.json()["error"]["details"]["reason"] == "take_over_needs_purchase"

    assert _book(client, engine, headers, betrieb, item_id, odometerKm=20_000, keyCount=2, tyres="summer_mounted").status_code == 200
    version = _read(client, headers, item_id)["version"]
    changed = _take_over(client, headers, item_id, {"keyCount": 1, "tyres": "summer_and_winter", "takeOverCondition": "Delle"})
    assert changed.status_code == 200, changed.text
    assert (changed.json()["keyCount"], changed.json()["tyres"], changed.json()["takeOverCondition"]) == (
        1, "summer_and_winter", "Delle",
    )
    assert changed.json()["version"] == version + 1
    rows = _rows(engine, item_id, "key_count_changed", "tyres_changed", "take_over_condition_changed")
    assert sorted((r.action, r.before, r.after) for r in rows) == [
        ("key_count_changed", {"keyCount": 2}, {"keyCount": 1}),
        ("take_over_condition_changed", {"takeOverCondition": None}, {"takeOverCondition": "Delle"}),
        ("tyres_changed", {"tyres": "summer_mounted"}, {"tyres": "summer_and_winter"}),
    ]
    [keys] = [e for e in _history(client, headers, item_id) if e["kind"] == "key_count_changed"]
    assert (keys["params"]["fromKeyCount"], keys["params"]["keyCount"]) == (2, 1)

    # The same again changes nothing: no version, no row. A blank condition clears it; the keys cannot be cleared.
    same = _take_over(client, headers, item_id, {"keyCount": 1, "tyres": "summer_and_winter"})
    assert same.json()["version"] == version + 1
    assert _take_over(client, headers, item_id, {"takeOverCondition": "  "}).json()["takeOverCondition"] is None
    assert _take_over(client, headers, item_id, {"keyCount": None}).status_code == 422
    assert _take_over(client, headers, item_id, {"keyCount": 21}).status_code == 422


def test_the_storno_clears_the_take_over_and_keeps_the_km(client, engine):
    betrieb = _garage(client, engine)
    headers = _headers(engine, betrieb)
    item_id = _car(engine, betrieb, odometer_km=50_000)
    assert _book(
        client, engine, headers, betrieb, item_id, odometerKm=45_000, keyCount=2, tyres="winter_mounted",
        takeOverCondition="Steinschlag",
    ).status_code == 200

    _storno(engine, item_id, actor_id=uuid.uuid4())

    read = _read(client, headers, item_id)
    assert (read["keyCount"], read["tyres"], read["takeOverCondition"], read["odometerBelowEarlier"]) == (None,) * 4
    assert read["odometerKm"] == 45_000
    [storno] = _rows(engine, item_id, "purchase_storno")
    assert (storno.before["keyCount"], storno.before["tyres"], storno.before["takeOverCondition"]) == (
        2, "winter_mounted", "Steinschlag",
    )


def test_the_purchase_request_needs_the_km_and_the_keys():
    """The service's own callers (the consumers' tests, the sample script) send them too: no default stands in."""

    body = {"supplierContactId": str(uuid.uuid4()), "supplierIsVatRegistered": False,
            "purchasePrice": "1.00", "purchaseDate": "2026-12-20"}
    with pytest.raises(ValidationError) as refused:
        RecordPurchaseRequest.model_validate(body)
    assert sorted(e["loc"][-1] for e in refused.value.errors()) == ["keyCount", "odometerKm"]
    assert RecordPurchaseRequest.model_validate({**body, "odometerKm": 0, "keyCount": 0}).key_count == 0


def test_the_km_takes_the_spas_one_mileage_bound():
    """0 to 9'999'999 km, the bound the shared mileage field says («Höchstens …», `MAX_MILEAGE_KM`), so the field and
    the booking never disagree (ADR-432, addendum (10)); the keys 0 to 20."""

    body = {"supplierContactId": str(uuid.uuid4()), "supplierIsVatRegistered": False,
            "purchasePrice": "1.00", "purchaseDate": "2026-12-20", "keyCount": 2}
    assert RecordPurchaseRequest.model_validate({**body, "odometerKm": 9_999_999}).odometer_km == 9_999_999
    for refused in ({"odometerKm": 10_000_000}, {"odometerKm": -1}, {"odometerKm": 0, "keyCount": 21}):
        with pytest.raises(ValidationError):
            RecordPurchaseRequest.model_validate({**body, **refused})


def test_the_website_follows_the_booked_km(db_session):
    """A car not yet bought may be listed on the website (KAN-1264): the booking's km is restated there, as the
    PATCH's is — every write that changes the snapshot restates it."""

    dealership = website_ready_dealership(db_session)
    item = ready_item(db_session, dealership)
    list_on_website(db_session, item=item, actor_id=uuid.uuid4())
    contact = supplier_contact(db_session, tenant_id=dealership.id, name="Peter Graf")
    db_session.commit()
    before = item.odometer_km
    record_purchase(
        db_session,
        item=item,
        data=RecordPurchaseRequest(
            supplier_contact_id=contact, supplier_is_vat_registered=False, purchase_price=Decimal("15000.00"),
            purchase_date=dt.date(2026, 12, 20), odometer_km=(before or 0) + 1_000, key_count=2,
        ),
        actor_id=uuid.uuid4(),
    )

    statements = db_session.scalars(
        select(OutboxMessage)
        .where(
            OutboxMessage.event_type == "inventory.stock_item.website_listing_changed",
            OutboxMessage.aggregate_id == item.id,
        )
        .order_by(OutboxMessage.occurred_at)
    ).all()
    assert statements[-1].payload["listing"]["odometerKm"] == (before or 0) + 1_000


def test_the_configurations_km_counts_when_the_car_records_none(db_session):
    """Without a valuation and with no km on the car, the configuration's is the one recorded before (ruling cc)."""

    dealership = website_ready_dealership(db_session)
    item = ready_item(db_session, dealership)
    item.odometer_km = None
    configuration = SimpleNamespace(mileage_km=25_000)
    with patch("app.inventory.services.odometer_mark.get_configuration_for_host", return_value=configuration):
        item.configuration_id = uuid.uuid4()
        assert earlier_odometer(db_session, item) == (25_000, EarlierOdometerSource.RECORDED)
        configuration.mileage_km = None
        assert earlier_odometer(db_session, item) is None
