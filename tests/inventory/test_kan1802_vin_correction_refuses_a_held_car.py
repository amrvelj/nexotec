"""KAN-1802: «VIN korrigieren» refuses the VIN of another car the Betrieb holds, however that car carries it.

The correction asked only whether another item carried the VIN itself. A car that carries it on its
vehicle-mdm record or only on its configuration (a pipeline car never bought) was not seen, so the one
car stood in stock twice. It now reads the car as the four intake paths of KAN-1558 do
(`stock_holding.held_with_vin`), and asks again under the (Betrieb, VIN) lock once Vehicle has committed,
so a create naming the same car meanwhile is waited for.
"""

import threading
import uuid

import pytest
from sqlalchemy.orm import Session

from app.core.auth import AccessRole, create_access_token
from app.inventory.models.stock_item import LifecycleStatus, StockItem, StockItemCondition
from app.inventory.services import stock_holding
from app.vehicle.models.configuration import VehicleConfiguration
from tests.inventory.test_inventory_purchase_promotes import VIN as BOUGHT_VIN
from tests.inventory.test_inventory_vin_correction import _audit, _bought, _correct, _events, _manager, _state
from tests.inventory.test_kan1558_no_path_names_a_held_car_twice import (
    HOLDERS,
    VIN,
    _configuration,
    _refused_for,
)
from tests.race_support import LOCK_WAIT_SECONDS, wait_until_a_backend_waits_on_a_lock
from tests.sales.test_sales_contract_edit import _postgres_only_row_locks
from tests.token_support import dealer_group_of


def _inventory_token(tenant_id: uuid.UUID) -> str:
    return create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=dealer_group_of(str(tenant_id)),
        roles=frozenset({AccessRole.INVENTORY}),
    )


def _nothing_corrected(db_session, item: dict) -> None:
    assert _state(db_session, item) == (BOUGHT_VIN, BOUGHT_VIN, BOUGHT_VIN)
    assert _events(db_session, "inventory.stock_item.vin_corrected") == []
    db_session.expire_all()
    assert db_session.get(StockItem, uuid.UUID(item["id"])).version == item["version"]


@pytest.mark.parametrize("held", HOLDERS)
def test_a_vin_another_held_car_carries_is_refused_naming_it(client, db_session, held):
    """Exit criterion 1: on the item, on its record, or only on its configuration."""

    item, tenant_id = _bought(client, db_session, configuration_vin=BOUGHT_VIN)
    holder = held(client, db_session, _inventory_token(tenant_id))

    response = _correct(client, _manager(tenant_id), item, new_vin=VIN)

    _refused_for(response, holder)
    _nothing_corrected(db_session, item)
    assert _audit(db_session, "vin_corrected") == []  # refused before Vehicle was asked


def test_the_cars_own_configuration_vin_is_still_taken(client, db_session):
    """Exit criterion 3: the configuration already carries the VIN the correction writes."""

    item, tenant_id = _bought(client, db_session, configuration_vin=BOUGHT_VIN)
    configuration = db_session.get(VehicleConfiguration, uuid.UUID(item["configurationId"]))
    configuration.vin = VIN  # the configurator corrected it first (KAN-510)
    configuration.vehicle_id = None
    db_session.commit()

    response = _correct(client, _manager(tenant_id), item, new_vin=VIN)

    assert response.status_code == 200, response.text
    assert _state(db_session, item) == (VIN, VIN, VIN)


def test_a_car_of_another_betrieb_carrying_the_vin_refuses_nothing(client, db_session):
    item, tenant_id = _bought(client, db_session, configuration_vin=BOUGHT_VIN)
    other_betrieb = _inventory_token(uuid.uuid4())
    _configuration(db_session, other_betrieb, vin=VIN)

    response = _correct(client, _manager(tenant_id), item, new_vin=VIN)

    assert response.status_code == 200, response.text


@_postgres_only_row_locks
def test_the_correction_waits_for_a_create_naming_the_same_car_and_is_then_refused(client, db_session, engine):
    """Exit criterion 2. The other car is taken in by its configuration's VIN alone and not committed yet: no
    index tells the two apart. The correction waits for the VIN's lock, sees that car and is refused; what
    Vehicle had already corrected is put back."""

    item, tenant_id = _bought(client, db_session, configuration_vin=BOUGHT_VIN)
    taken_in = _configuration(db_session, _inventory_token(tenant_id), vin=VIN)
    result: dict = {}

    holding = Session(bind=engine)
    try:
        stock_holding.lock_vin(holding, tenant_id=tenant_id, vin=VIN)
        holder = StockItem(
            tenant_id=tenant_id, stock_number="B-918021", vehicle_label="Kia Ceed", condition=StockItemCondition.USED,
            lifecycle_status=LifecycleStatus.PIPELINE, configuration_id=uuid.UUID(taken_in),
        )
        holding.add(holder)
        holding.flush()
        expected = {"id": str(holder.id), "stockNumber": "B-918021"}
        sender = threading.Thread(
            target=lambda: result.update(response=_correct(client, _manager(tenant_id), item, new_vin=VIN))
        )
        sender.start()
        wait_until_a_backend_waits_on_a_lock(engine, "the correction did not wait for the VIN's lock")
        holding.commit()
        sender.join(LOCK_WAIT_SECONDS)
    finally:
        holding.close()

    _refused_for(result["response"], expected)
    _nothing_corrected(db_session, item)
    assert len(_audit(db_session, "vin_correction_reverted")) >= 1  # Vehicle's step was undone


def test_a_failure_of_the_check_under_the_lock_puts_vehicles_step_back(client, db_session, monkeypatch):
    """The locked check runs after Vehicle has committed. Whatever stops it there — not only a car found — is
    compensated, as a failed stock write is (ADR-047): the record and the configuration get the old VIN back."""

    from app.inventory.services import stock_vin_correction

    item, tenant_id = _bought(client, db_session, configuration_vin=BOUGHT_VIN)
    asked = {"times": 0}
    real = stock_vin_correction.held_with_vin

    def held_with_vin(*args, **kwargs):
        asked["times"] += 1
        if asked["times"] == 2:  # the second asking is the one under the lock
            raise RuntimeError("the connection was lost")
        return real(*args, **kwargs)

    monkeypatch.setattr(stock_vin_correction, "held_with_vin", held_with_vin)

    with pytest.raises(RuntimeError, match="connection was lost"):
        _correct(client, _manager(tenant_id), item, new_vin=VIN)

    _nothing_corrected(db_session, item)
    assert len(_audit(db_session, "vin_correction_reverted")) >= 1
