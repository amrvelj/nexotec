"""KAN-1630 (ADR-441, ADR-447): the plate typed at the desk stays the customer's car's when its VIN is
corrected on the workshop order: the order, its stay and the wrong car's own orders are named right.
"""

import uuid

import pytest
from sqlalchemy import select

from app.aftersales.consumers import PLATE_CONSUMERS, handle_plate_fact_message
from app.aftersales.models.service_order import ServiceOrder
from app.aftersales.models.service_stay import ServiceStay
from app.aftersales.services import vin_correction
from app.core.outbox_model import OutboxMessage
from app.vehicle.models.plate import VehiclePlate
from tests.aftersales.service_order_support import headers, make_betrieb
from tests.aftersales.test_kan862_order_without_vin import _ok
from tests.aftersales.test_kan935_vin_correction import _correct, _order_for, _read, _wrongly_entered
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vin_support import unique_vin

pytestmark = NEEDS_ITS_OWN_CONNECTION

PLATE = "ZH 862001"  # as the register spells the «ZH 862 001» typed at the desk


@pytest.fixture()
def betrieb(client, db_session):
    return make_betrieb(client, db_session)


def _register(db_session) -> list[tuple[str, str]]:
    db_session.expire_all()
    return [(row.plate, str(row.vehicle_id)) for row in db_session.scalars(select(VehiclePlate))]


def _deliver_plate_facts(db_session) -> None:
    for message in db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type.in_(PLATE_CONSUMERS)).order_by(OutboxMessage.id)
    ):
        handle_plate_fact_message(db_session, message)
    db_session.commit()


def test_the_corrected_order_and_its_stay_keep_the_plate_in_their_name(client, db_session, betrieb):
    order = _wrongly_entered(client, db_session, betrieb)
    assert order["vehicleLabel"].startswith(PLATE)

    corrected = _ok(_correct(client, betrieb, order, unique_vin()))

    assert corrected["vehicleLabel"].startswith(PLATE)
    assert db_session.get(ServiceStay, uuid.UUID(order["stay"]["id"])).vehicle_label == corrected["vehicleLabel"]
    assert _register(db_session) == [(PLATE, corrected["vehicleId"])]


def test_the_wrong_cars_own_order_loses_the_plate_that_was_never_its(client, db_session, betrieb):
    order = _wrongly_entered(client, db_session, betrieb)
    others = _order_for(client, db_session, betrieb, order["vehicleId"])
    assert others["vehicleLabel"].startswith(PLATE)

    _ok(_correct(client, betrieb, order, unique_vin(), alsoOrderIds=[]))
    _deliver_plate_facts(db_session)

    db_session.expire_all()
    row = db_session.get(ServiceOrder, uuid.UUID(others["id"]))
    assert PLATE not in row.vehicle_label
    assert str(row.vehicle_id) == order["vehicleId"]


def test_the_plate_goes_back_when_the_workshops_half_fails(client, db_session, betrieb, monkeypatch):
    order = _wrongly_entered(client, db_session, betrieb)

    def fail(*args, **kwargs):
        raise RuntimeError("the database went away")

    monkeypatch.setattr(vin_correction, "_move_stays", fail)
    with pytest.raises(RuntimeError, match="the database went away"):
        _correct(client, betrieb, order, unique_vin())
    monkeypatch.undo()
    db_session.rollback()

    assert _register(db_session) == [(PLATE, order["vehicleId"])]
    assert _read(client, betrieb, order)["vehicleLabel"] == order["vehicleLabel"]


def test_the_plate_is_the_corrected_cars_for_the_next_order(client, db_session, betrieb):
    """The desk types the plate for the next visit: the corrected car is proposed, the wrong one is not."""

    order = _wrongly_entered(client, db_session, betrieb)
    corrected = _ok(_correct(client, betrieb, order, unique_vin()))

    known = _ok(client.get("/v1/service-orders/known-cars", params={"plate": PLATE}, headers=headers(betrieb)))

    assert [car["vehicleId"] for car in known] == [corrected["vehicleId"]]
