"""KAN-938 — «VIN eintragen» on a car before its VIN is one entry at a time, Vehicle's half
included.

Before, Vehicle's half of another desk's entry took none of Aftersales' locks: a VIN that desk
committed after this entry's under-lock check had read the configuration was not seen, and the
orders told apart ended on a configuration with a VIN and a record while they had neither. Now the
whole entry — from before it reads the car to its commit — holds `aftersales.vin_entry:<configuration>`,
so another desk's entry on the same car cannot start its Vehicle half inside that window. Checked
from a second connection at the two points of the window: while Vehicle's half runs, and after the
under-lock check. On Postgres.
"""

import hashlib
import uuid

import pytest
from sqlalchemy import text

from app.aftersales.services import vin_arrival
from tests.aftersales.service_order_support import make_car_before_vin
from tests.aftersales.test_kan862_order_without_vin import PLATE, _order_before_vin
from tests.aftersales.test_kan862_vin_arrives import _read, betrieb  # noqa: F401
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vin_support import unique_vin

pytestmark = NEEDS_ITS_OWN_CONNECTION


def _key(configuration_id: uuid.UUID) -> int:
    digest = hashlib.sha256(f"aftersales.vin_entry:{configuration_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big", signed=True)


def _another_desk_could_start(engine, configuration_id: uuid.UUID) -> bool:
    with engine.connect() as other:
        got = other.execute(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": _key(configuration_id)}).scalar_one()
        other.rollback()
    return bool(got)


@pytest.mark.parametrize("told_apart", [False, True])
def test_no_other_entry_on_the_car_can_start_inside_the_window(client, db_session, betrieb, engine, monkeypatch, told_apart):  # noqa: F811
    configuration_id = make_car_before_vin(db_session, betrieb, plate=PLATE)
    order = _order_before_vin(client, db_session, betrieb, configuration_id)
    _order_before_vin(client, db_session, betrieb, configuration_id)
    seen: dict[str, bool] = {}

    real_assign = vin_arrival.assign_vin_to_record_configuration
    real_names = vin_arrival.names_of_recorded_cars

    def assign(db, **kwargs):
        seen["during Vehicle's half"] = _another_desk_could_start(engine, configuration_id)
        return real_assign(db, **kwargs)

    def names(db, cars):
        seen["after the under-lock check"] = _another_desk_could_start(engine, configuration_id)
        return real_names(db, cars)

    monkeypatch.setattr(vin_arrival, "assign_vin_to_record_configuration", assign)
    monkeypatch.setattr(vin_arrival, "names_of_recorded_cars", names)
    vin_arrival.enter_vin(
        db_session, tenant_id=betrieb.id, group_id=betrieb.group_id, order_id=uuid.UUID(order["id"]),
        expected_version=order["version"], vin=unique_vin(), actor_id=betrieb.user_id, also_order_ids=[] if told_apart else None,
    )

    assert seen == {"during Vehicle's half": False, "after the under-lock check": False}
    assert _another_desk_could_start(engine, configuration_id) is True  # released by the commit
    assert _read(client, betrieb, order)["vinMissing"] is False
