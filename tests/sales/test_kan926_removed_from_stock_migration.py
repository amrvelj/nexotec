"""KAN-926: `a3f7c1e58b26` adds «Fahrzeug nicht mehr im Lager» to the offer, the contract and the deal row,
null everywhere, and takes it away again. On Postgres, both ways."""

import sqlalchemy as sa

from tests.migration_support import migrated_copy, run_alembic
from tests.postgres_only import POSTGRES_SQL

pytestmark = POSTGRES_SQL

_TABLES = ("sales_offer", "sales_contract", "sales_deal")


def _nullable(engine) -> dict[str, bool | None]:
    """Whether the column is nullable, per table; None where it is absent."""

    inspector = sa.inspect(engine)
    return {
        table: next(
            (c["nullable"] for c in inspector.get_columns(table) if c["name"] == "vehicle_removed_from_stock_at"), None
        )
        for table in _TABLES
    }


def test_down_and_up_again():
    with migrated_copy() as url:
        engine = sa.create_engine(url)
        try:
            assert _nullable(engine) == dict.fromkeys(_TABLES, True)
            run_alembic(url, "downgrade", "sales@cf27666017a8").expect_ok()
            assert _nullable(engine) == dict.fromkeys(_TABLES)
            run_alembic(url, "upgrade", "heads").expect_ok()
            assert _nullable(engine) == dict.fromkeys(_TABLES, True)
        finally:
            engine.dispose()
