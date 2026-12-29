"""KAN-1587 (ADR-420 (4)): the migration behind the car a contract names, on Postgres, both ways.

`e5b93c47a1d8` fills the contracts the projection already holds from Stock's own reservations: exactly one
reserved car is the car the contract names; none, or more than one, stays unknown."""

import uuid

import sqlalchemy as sa

from tests.migration_support import migrated_copy, run_alembic
from tests.postgres_only import POSTGRES_SQL

pytestmark = POSTGRES_SQL

_BEFORE = "inventory@d17a5e8c3f60"


def _insert(db, table: str, **values) -> uuid.UUID:
    values = {"id": uuid.uuid4(), **values}
    names, binds = ", ".join(values), ", ".join(f":{name}" for name in values)
    db.execute(sa.text(f"INSERT INTO {table} ({names}, created_at, updated_at) VALUES ({binds}, now(), now())"), values)
    return values["id"]


def _contract(db, tenant_id) -> uuid.UUID:
    contract_id = uuid.uuid4()
    _insert(
        db, "inventory_sales_contract", tenant_id=tenant_id, contract_id=contract_id, status="pending", reopen_count=0
    )
    return contract_id


def _car(db, tenant_id, number: str, reserved_by: uuid.UUID | None) -> uuid.UUID:
    return _insert(
        db, "stock_item", tenant_id=tenant_id, stock_number=number, vehicle_label="BMW 320d", condition="used",
        lifecycle_status="pipeline", reservation_state="reserved" if reserved_by else "none",
        reserved_by_contract_id=reserved_by, active_reservation_id=uuid.uuid4() if reserved_by else None,
        is_invoiceable=False, notional_input_tax_overridden=False, version=1,
    )  # fmt: skip


def test_a_contract_takes_the_one_car_it_reserves_and_the_columns_go_again():
    with migrated_copy() as url:
        engine = sa.create_engine(url)
        betrieb, other = uuid.uuid4(), uuid.uuid4()
        try:
            run_alembic(url, "downgrade", _BEFORE).expect_ok()
            with engine.begin() as db:
                one, none, two = (_contract(db, betrieb) for _ in range(3))
                car = _car(db, betrieb, "S-1", one)
                _car(db, betrieb, "S-2", None)
                _car(db, betrieb, "S-3", two)
                _car(db, betrieb, "S-4", two)
                _car(db, other, "S-1", none)  # another Betrieb's reservation is not this contract's

            run_alembic(url, "upgrade", "heads").expect_ok()
            with engine.begin() as db:
                rows = {
                    row.contract_id: (row.named_stock_item_id, row.named_stock_item_known, row.named_stock_item_stated_at)
                    for row in db.execute(
                        sa.text(
                            "SELECT contract_id, named_stock_item_id, named_stock_item_known, named_stock_item_stated_at"
                            " FROM inventory_sales_contract"
                        )
                    )
                }
            unknown = (None, False, None)
            assert rows == {one: (car, True, None), none: unknown, two: unknown}

            run_alembic(url, "downgrade", _BEFORE).expect_ok()
            with engine.begin() as db:
                columns = {column["name"] for column in sa.inspect(db).get_columns("inventory_sales_contract")}
            assert not {name for name in columns if name.startswith("named_")}
        finally:
            engine.dispose()
