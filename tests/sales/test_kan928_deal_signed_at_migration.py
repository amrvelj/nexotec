"""KAN-928: sales migration `c3799b2753db` gives every deal row naming a
signed contract that contract's `signed_at` (`sales_deal.contract_signed_at`),
so the row menu disables «Wieder öffnen» on it before the click (ADR-061).

Tests build the schema with ``create_all``, never Alembic, so the migration is
loaded by path and its own backfill statement runs against the test schema
(the real `alembic upgrade heads` run is `scripts/dev/check`'s migration
lanes)."""

import importlib.util
import os
import pathlib
import uuid

import pytest
import sqlalchemy as sa

from app.sales.models.deal import SalesDeal
from app.sales.services.contract import confirm_contract
from tests.sales.test_sales_lifecycle_reservation import _dealership, _session_factory
from tests.sales.test_sales_trade_in_valuation_use import _trade_in_contract, _valuation

_VERSIONS = pathlib.Path(__file__).resolve().parents[2] / "alembic" / "versions" / "sales"
_postgres_only = pytest.mark.skipif(not os.environ.get("DMS_TEST_DATABASE_URL"), reason="Postgres-only (ADR-011)")


def _load():
    (path,) = sorted(_VERSIONS.glob("c3799b2753db_*.py"))
    spec = importlib.util.spec_from_file_location("kan928_contract_reopen_count", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_MIGRATION = _load()


@_postgres_only
def test_the_backfill_gives_a_signed_contracts_deal_row_its_signature_and_leaves_the_rest(db_session, engine):
    dealership = _dealership(db_session)
    group_id = uuid.uuid4()
    signed, _item = _trade_in_contract(db_session, dealership.id, group_id, _valuation(db_session, dealership.id, group_id))
    signed = confirm_contract(
        db_session, contract=signed, group_id=group_id, actor_id=uuid.uuid4(), session_factory=_session_factory(engine)
    )
    pending, _other = _trade_in_contract(db_session, dealership.id, group_id, _valuation(db_session, dealership.id, group_id))
    signed_id, pending_deal_id, signed_deal_id = signed.id, pending.offer_id, signed.offer_id
    with engine.begin() as conn:  # as before the migration: no deal row knows a signature
        conn.execute(sa.text("UPDATE sales_deal SET contract_signed_at = NULL"))

    with engine.begin() as conn:
        written = conn.execute(_MIGRATION._BACKFILL).rowcount
    with engine.begin() as conn:
        again = conn.execute(_MIGRATION._BACKFILL).rowcount

    assert (written, again) == (1, 0)
    db_session.expire_all()
    assert db_session.get(SalesDeal, signed_deal_id).contract_signed_at == db_session.get(
        type(signed), signed_id
    ).signed_at
    assert db_session.get(SalesDeal, pending_deal_id).contract_signed_at is None
