"""KAN-461 exit criterion 4: the Stock grid's sort and filter times at 10× the
largest expected business (Anto, 2026-11-15: 5'000 stock items — a large
single-site Swiss dealer at ~500 cars, times ten), against the budget he set
the same day: **p95 ≤ 250 ms server-side per list request**. The harness
(`list_query_measure.py`) says what is done; this script seeds stock items
with spread values and ~30% empty optional fields.

    python scripts/measure_list_query_performance.py \\
        --database-url postgresql+psycopg://dms:dms@localhost:5432/postgres

Indexes are added only where these numbers say so (U-10 as closed by Anto).
"""

import datetime as dt
import random
import sys
import uuid
from decimal import Decimal

from list_query_measure import Grid, main


def _seed(session_factory, tenant_id: uuid.UUID, count: int, rng: random.Random) -> None:
    from app.core.base import utcnow
    from app.inventory.models.stock_item import LifecycleStatus, ReservationState, StockItem, StockItemCondition

    now = utcnow()
    words = ["Golf", "Octavia", "Model 3", "Tiguan", "Clio", "Yaris", "Kodiaq", "Polo", "Ateca", "Fabia"]
    colours = ["Schwarz", "Weiss", "Silber", "Blau", "Rot", "Grau", None]

    def maybe(value, empty=0.3):
        return None if rng.random() < empty else value

    def money(low, high):
        return Decimal(rng.randint(low * 100, high * 100)) / 100

    with session_factory() as db:
        batch = []
        for i in range(count):
            in_stock_at = maybe(now - dt.timedelta(days=rng.randint(0, 400), hours=rng.randint(0, 23)), 0.25)

            def day():
                return maybe((now - dt.timedelta(days=rng.randint(0, 2000))).date())

            batch.append(
                StockItem(
                    tenant_id=tenant_id,
                    stock_number=f"L-{i:06d}",
                    # Unique per Betrieb, as the in-stock VIN index requires.
                    vin=maybe(f"WVWZZZ1KZ{i:08d}", 0.2),
                    vehicle_label=f"{rng.choice(words)} {rng.randint(1, 9)}.{rng.randint(0, 9)} {rng.choice(['TDI', 'TSI', 'EV', 'Hybrid'])}",
                    lifecycle_status=LifecycleStatus.IN_STOCK if in_stock_at else LifecycleStatus.PIPELINE,
                    reservation_state=rng.choice(list(ReservationState)),
                    condition=rng.choice(list(StockItemCondition)),
                    odometer_km=maybe(rng.randint(0, 250_000)),
                    exterior_colour=rng.choice(colours),
                    body_style=maybe(rng.choice(["Limousine", "Kombi", "SUV", "Cabriolet"])),
                    list_price=maybe(money(5_000, 150_000), 0.1),
                    effective_price=maybe(money(5_000, 150_000), 0.1),
                    base_price=maybe(money(5_000, 120_000)),
                    first_registration_date=day(),
                    pipeline_ref=maybe(f"PR-{i:06d}"),
                    trade_in_vin=maybe(f"TMBJJ7NX{rng.randint(0, 10**9):09d}", 0.8),
                    trade_in_signed_at=maybe(now - dt.timedelta(days=rng.randint(0, 900)), 0.8),
                    order_date=day(),
                    expected_delivery=day(),
                    in_stock_at=in_stock_at,
                    configuration_label=maybe(f"{rng.choice(words)} Konfiguration {i}"),
                    supplier_label=maybe(f"Lieferant {rng.randint(1, 300)}"),
                    supplier_is_vat_registered=maybe(rng.random() < 0.7),
                    purchase_date=day(),
                    purchase_price=maybe(money(3_000, 120_000)),
                    purchase_invoice_ref=maybe(f"RE-{rng.randint(0, 10**6)}"),
                    notional_input_tax_applicable=maybe(rng.random() < 0.5),
                    notional_input_tax_rate=maybe(Decimal(rng.choice(["8.10", "7.70", "2.60"]))),
                    notional_input_tax_amount=maybe(money(0, 9_000)),
                    notional_input_tax_overridden=rng.random() < 0.05,
                    is_invoiceable=rng.random() < 0.6,
                    valuation_ref_amount=maybe(money(1_000, 90_000), 0.7),
                    valuation_ref_valued_at=maybe(now - dt.timedelta(days=rng.randint(0, 900)), 0.7),
                    valuation_ref_source=maybe(rng.choice(["eurotax", "manual"]), 0.7),
                    created_at=now - dt.timedelta(days=rng.randint(0, 900)),
                    updated_at=now - dt.timedelta(minutes=rng.randint(0, 600_000)),
                )
            )
            if len(batch) >= 1000:
                db.add_all(batch)
                db.commit()
                batch = []
        db.add_all(batch)
        db.commit()


def _registry():
    # Imported here, after the harness has pointed `DMS_DATABASE_URL` at the seeded database:
    # a module-level import would build `app.db`'s engine for the default one.
    from app.inventory.services.stock_grid import STOCK_ITEM_COLUMNS

    return STOCK_ITEM_COLUMNS


STOCK_GRID = Grid(
    path="/v1/inventory/stock-items", registry=_registry, seed=_seed, items=5000, other_tenants=19,
    tables=("stock_item",), role="inventory",
)


if __name__ == "__main__":
    sys.exit(main(STOCK_GRID, __doc__ or ""))
