"""KAN-926 (ADR-NEW-926): the two migrations behind a deleted pipeline car, on Postgres, both ways.

`6b2f0c9d41e7` adds who deleted a car and when, and the CHECK that only a free car never bought is
deleted; `d17a5e8c3f60` frees a deleted car's VIN and configuration. Rows already there are kept as they
are; the downgrade refuses to bring a deleted car back, and the narrower indexes hold throughout."""

import uuid

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from tests.migration_support import migrated_copy, run_alembic
from tests.postgres_only import POSTGRES_SQL

pytestmark = POSTGRES_SQL

_BEFORE = "inventory@40d23521f852"
_VIN = "WBA3A5C50CF256789"


def _car(connection, *, vin=None, configuration_id=None, tenant_id, number, **columns) -> uuid.UUID:
    item_id = uuid.uuid4()
    values = {
        "id": item_id, "tenant_id": tenant_id, "stock_number": number, "vehicle_label": "BMW 320d",
        "vin": vin, "configuration_id": configuration_id, "condition": "used", "lifecycle_status": "pipeline",
        "reservation_state": "none", "is_invoiceable": False, "notional_input_tax_overridden": False,
        "version": 1, **columns,
    }  # fmt: skip
    names = ", ".join(values)
    binds = ", ".join(f":{name}" for name in values)
    connection.execute(
        sa.text(f"INSERT INTO stock_item ({names}, created_at, updated_at) VALUES ({binds}, now(), now())"), values
    )
    return item_id


def _indexes(connection) -> dict[str, str]:
    return dict(
        connection.execute(
            sa.text("SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'stock_item'")
        ).all()
    )


@pytest.fixture()
def url():
    with migrated_copy() as copy:
        yield copy


def test_down_and_up_again_with_cars_in_the_table(url):
    engine = sa.create_engine(url)
    tenant = uuid.uuid4()
    try:
        run_alembic(url, "downgrade", _BEFORE).expect_ok()
        with engine.begin() as db:
            car = _car(db, tenant_id=tenant, number="S-1", vin=_VIN, configuration_id=uuid.uuid4())
            assert "deleted_at" not in {c["name"] for c in sa.inspect(db).get_columns("stock_item")}
            assert "deleted_at" not in "".join(_indexes(db).values())

        run_alembic(url, "upgrade", "heads").expect_ok()
        with engine.begin() as db:
            row = db.execute(sa.text("SELECT vin, deleted_at, deleted_by FROM stock_item WHERE id = :i"), {"i": car}).one()
            assert row == (_VIN, None, None)
            indexes = _indexes(db)
            assert not [name for name in indexes if name.endswith("_new")]
            for name in ("uq_stock_item_tenant_id_iso_vin_in_stock", "uq_stock_item_tenant_id_configuration_id"):
                assert "deleted_at IS NULL" in indexes[name]
            assert "deleted_at" not in indexes["uq_stock_item_tenant_id_pipeline_ref"]
    finally:
        engine.dispose()


def test_a_deleted_car_frees_its_vin_and_configuration_and_blocks_the_downgrade(url):
    engine = sa.create_engine(url)
    tenant, configuration = uuid.uuid4(), uuid.uuid4()
    try:
        with engine.begin() as db:
            first = _car(db, tenant_id=tenant, number="S-1", vin=_VIN, configuration_id=configuration)
        with pytest.raises(IntegrityError), engine.begin() as db:
            _car(db, tenant_id=tenant, number="S-2", vin=_VIN)
        with engine.begin() as db:
            db.execute(sa.text("UPDATE stock_item SET deleted_at = now() WHERE id = :i"), {"i": first})
            _car(db, tenant_id=tenant, number="S-2", vin=_VIN, configuration_id=configuration)

        # The indexes' downgrade cannot hold two rows of one VIN; it stops there and says why.
        refused = run_alembic(url, "downgrade", _BEFORE)
        assert refused.returncode == 1 and "could not create unique index" in refused.output

        # Without the second car the index goes back, and the columns' downgrade refuses.
        with engine.begin() as db:
            db.execute(sa.text("DELETE FROM stock_item WHERE stock_number = 'S-2'"))
        refused = run_alembic(url, "downgrade", _BEFORE)
        assert refused.returncode == 1 and "would be back in stock" in refused.output
        with engine.begin() as db:
            assert db.execute(sa.text("SELECT count(*) FROM stock_item WHERE deleted_at IS NOT NULL")).scalar() == 1
        # The refused run is repaired by the next upgrade.
        run_alembic(url, "upgrade", "heads").expect_ok()
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    "broken",
    [
        {"lifecycle_status": "in_stock"},
        {"reservation_state": "reserved"},
        {"active_reservation_id": uuid.uuid4()},
        {"reserved_by_contract_id": uuid.uuid4()},
        {"vehicle_id": uuid.uuid4()},
        {"in_stock_at": "2026-12-01T00:00:00+00:00"},
        {"purchase_price": 1},
        {"left_stock_at": "2026-12-01T00:00:00+00:00"},
    ],
    ids=lambda broken: next(iter(broken)),
)
def test_the_check_refuses_a_deleted_car_that_is_anything_but_free(url, broken):
    engine = sa.create_engine(url)
    try:
        with pytest.raises(IntegrityError, match="ck_stock_item_deleted_is_a_free_pipeline_car"), engine.begin() as db:
            _car(db, tenant_id=uuid.uuid4(), number="S-1", deleted_at="2026-12-26T10:00:00+00:00", **broken)
    finally:
        engine.dispose()
