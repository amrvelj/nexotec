"""KAN-893 (ADR-047's own session): work committed on a session of its own stays committed
whatever the caller does next — also when the caller's session is bound to a Connection already
in a transaction, not to the Engine. `db.get_bind()` was that Connection: the own session joined
the caller's transaction (SQLAlchemy's `join_transaction_mode="conservative_savepoint"`), its
commit committed nothing, and the caller's rollback took its rows with it."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.audit_model import AuditEvent
from app.core.own_session import own_bind, own_session, own_session_factory
from app.vehicle import public as vehicle
from app.vehicle.services.plate_read_guard import PLATE_READ_ENTITY_TYPE
from app.vehicle.services.vehicle_mdm import create_vehicle_mdm
from tests.plate_support import seed_plate
from tests.postgres_only import NEEDS_ITS_OWN_CONNECTION
from tests.vin_support import unique_vin

GROUP = uuid.uuid4()
TENANT = uuid.uuid4()


def _audit_rows(engine) -> int:
    with Session(bind=engine) as fresh:
        return fresh.scalar(
            select(func.count()).select_from(AuditEvent).where(AuditEvent.entity_type == PLATE_READ_ENTITY_TYPE)
        )


@NEEDS_ITS_OWN_CONNECTION
def test_a_plate_read_stays_audited_when_a_connection_bound_caller_rolls_back(engine, db_session):
    car = create_vehicle_mdm(db_session, vin=unique_vin(), catalogue_variant_id=None)
    seed_plate(db_session, vehicle_id=car.id, group_id=GROUP, plate="VD 893001", recording_tenant_id=TENANT)
    db_session.commit()

    with engine.connect() as connection:
        connection.begin()
        caller = Session(bind=connection)
        try:
            plates = vehicle.current_plates_in_house(
                caller, actor_id=uuid.uuid4(), tenant_id=TENANT, group_id=GROUP, vehicle_ids=[car.id]
            )
            assert plates == {car.id: "VD 893001"}
            caller.rollback()
        finally:
            caller.close()
        connection.rollback()

    assert _audit_rows(engine) == 1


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
