"""KAN-1636: offer and contract numbers are unique per Betrieb in the database itself.

Before, only the number range's row lock kept a number from being given twice. Sales migration
`c8e4a1f7b2d5` adds a unique constraint on (tenant_id, number) to `sales_offer` and `sales_contract`,
after counting the numbers already held twice: any such number stops the upgrade unchanged.

Each test runs DDL (the migration's downgrade() and upgrade()), so it takes a migrated database of its
own (KAN-1122), which is at the heads and so already carries the constraints."""

import importlib.util
import os
import pathlib
import uuid

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from tests.migration_support import migrated_test_engine
from tests.sales.test_sales_lifecycle_reservation import _dealership
from tests.sales.test_sales_trade_in_valuation_use import _trade_in_contract, _valuation

_VERSIONS = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "sales"
_postgres_only = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")
_CONSTRAINTS = {"uq_sales_offer_tenant_id_offer_number", "uq_sales_contract_tenant_id_contract_number"}


def _load():
    (path,) = sorted(_VERSIONS.glob("c8e4a1f7b2d5_*.py"))
    spec = importlib.util.spec_from_file_location("kan1636_unique_numbers", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MIGRATION = _load()


@pytest.fixture
def engine():
    with migrated_test_engine() as eng:
        yield eng


def _run(engine, step) -> None:
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        step()


def _constraints(engine) -> set[str]:
    with engine.connect() as conn:
        return set(
            conn.scalars(
                sa.text("SELECT conname FROM pg_constraint WHERE conname = ANY(:names)"),
                {"names": sorted(_CONSTRAINTS)},
            )
        )


def _two_contracts(db_session):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    first, _ = _trade_in_contract(db_session, dealership.id, group_id, _valuation(db_session, dealership.id, group_id))
    second, _ = _trade_in_contract(db_session, dealership.id, group_id, _valuation(db_session, dealership.id, group_id))
    ids = (first.id, first.offer_id, second.id, second.offer_id)
    db_session.commit()
    return ids


def _copy_numbers(conn, first_contract, first_offer, second_contract, second_offer, *, contract: bool, offer: bool):
    if contract:
        conn.execute(
            sa.text(
                "UPDATE sales_contract SET contract_number = "
                "(SELECT contract_number FROM sales_contract WHERE id = :first) WHERE id = :second"
            ),
            {"first": first_contract, "second": second_contract},
        )
    if offer:
        conn.execute(
            sa.text(
                "UPDATE sales_offer SET offer_number = (SELECT offer_number FROM sales_offer WHERE id = :first) "
                "WHERE id = :second"
            ),
            {"first": first_offer, "second": second_offer},
        )


@_postgres_only
@pytest.mark.parametrize("which", ["contract", "offer"])
def test_a_second_row_with_a_number_already_given_in_the_betrieb_is_refused(db_session, engine, which):
    ids = _two_contracts(db_session)
    assert _constraints(engine) == _CONSTRAINTS

    with pytest.raises(sa.exc.IntegrityError, match="uq_sales_"), engine.begin() as conn:
        _copy_numbers(conn, *ids, contract=which == "contract", offer=which == "offer")


@_postgres_only
def test_the_same_number_in_another_betrieb_is_allowed(db_session, engine):
    first_contract, first_offer, second_contract, second_offer = _two_contracts(db_session)
    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE sales_contract SET tenant_id = :t WHERE id = :id"), {"t": uuid.uuid4(), "id": second_contract})
        conn.execute(sa.text("UPDATE sales_offer SET tenant_id = :t WHERE id = :id"), {"t": uuid.uuid4(), "id": second_offer})
        _copy_numbers(conn, first_contract, first_offer, second_contract, second_offer, contract=True, offer=True)


@_postgres_only
def test_the_upgrade_stops_on_a_duplicate_and_changes_nothing_then_adds_both_constraints(db_session, engine):
    ids = _two_contracts(db_session)
    _run(engine, _MIGRATION.downgrade)
    assert _constraints(engine) == set()
    with engine.begin() as conn:
        _copy_numbers(conn, *ids, contract=True, offer=False)

    with pytest.raises(RuntimeError, match="sales_offer 0, sales_contract 1"):
        _run(engine, _MIGRATION.upgrade)
    assert _constraints(engine) == set()

    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE sales_contract SET contract_number = 'V-DUP-1' WHERE id = :id"), {"id": ids[2]})
    _run(engine, _MIGRATION.upgrade)
    assert _constraints(engine) == _CONSTRAINTS
