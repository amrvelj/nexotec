"""KAN-893 (ADR-047's own session): work committed on a session of its own stays committed
whatever the caller does next — also when the caller's session is bound to a Connection already
in a transaction, not to the Engine. `db.get_bind()` was that Connection: the own session joined
the caller's transaction (SQLAlchemy's `join_transaction_mode="conservative_savepoint"`), its
commit committed nothing, and the caller's rollback took its rows with it."""

from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.own_session import own_bind, own_session, own_session_factory
from app.vehicle import public as vehicle
from app.vehicle.models.vehicle_mdm import VehicleMdm
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vin_support import unique_vin


def _records_with(engine, vin: str) -> int:
    with Session(bind=engine) as fresh:
        return fresh.scalar(select(func.count()).select_from(VehicleMdm).where(VehicleMdm.vin == vin))


@NEEDS_ITS_OWN_CONNECTION
def test_a_record_resolved_on_vehicles_own_session_stays_when_a_connection_bound_caller_rolls_back(engine):
    """The example was the in-house plate read's audit row until KAN-1129 made that read a plain
    one; the VIN resolution (KAN-337) commits the record it creates on Vehicle's own session."""

    vin = unique_vin()
    with engine.connect() as connection:
        connection.begin()
        caller = Session(bind=connection)
        try:
            resolved = vehicle.resolve_vehicle_mdm_by_vin(caller, vin=vin, actor_id=None)
            assert resolved.vin == vin
            caller.rollback()
        finally:
            caller.close()
        connection.rollback()

    assert _records_with(engine, vin) == 1


def test_the_own_session_binds_the_engine_whatever_the_caller_is_bound_to(engine):
    with engine.connect() as connection:
        on_connection = Session(bind=connection)
        on_engine = Session(bind=engine)
        try:
            for caller in (on_connection, on_engine):
                assert own_bind(caller) is engine
                assert isinstance(own_bind(caller), Engine)
                with own_session(caller) as own:
                    assert own.get_bind() is engine
                assert own_session_factory(caller).kw["bind"] is engine
        finally:
            on_connection.close()
            on_engine.close()
