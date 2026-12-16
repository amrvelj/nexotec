"""KAN-461 PR-4c, exit criterion 4 for Sales: `GET /v1/sales/deals` timed as the
Stock grid is (`list_query_measure.py` says how), on a business of `--items`
deal rows (default 100'000), beside `--other-tenants` other businesses of the same
size (the deal row is tenant-private, ADR-029). The size is an assumption, stated so
it can be corrected: a large business writes about 2'000 offers a year, about half of
them become contracts and none is ever deleted — five years of them (10'000 rows: the
contract updates its offer's row), times ten, as every grid's measurement takes it. About
a tenth are drafts the list never shows. The status is an expression on the row.

    python scripts/measure_deal_list_query_performance.py \\
        --database-url postgresql+psycopg://dms:dms@localhost:5432/postgres
"""

import datetime as dt
import random
import sys
import uuid
from decimal import Decimal

from list_query_measure import Grid, main

_CARS = ["VW Golf 1.5 TSI Life", "Škoda Octavia RS", "BMW 320d Touring", "Audi A4 Avant 40 TDI",
         "Toyota Yaris Hybrid", "Mercedes-Benz C 200", "Renault Clio TCe 90", "Volvo XC60 B4", "Ödön Ärger Élan"]
_BUYERS = ["Perrin, Didier", "Müller, Anna", "Bianchi, Luca", "Roux, Émile", "Ärni, Paul", "zürcher, Lea"]
_SELLERS = ["Meier Beat", "Brunner Eva", "Égger Max", "Rossi Chiara"]
_SEQUENCE = 0


def _seed_deals(session_factory, tenant_id: uuid.UUID, count: int, rng: random.Random) -> None:
    """`count` deal rows of one business: about half offers (a tenth of them drafts), half
    contracts (pending, confirmed, invoiced, cancelled); ~15% without a buyer, ~10% without a
    seller, ~5% with a car changed in stock; a margin on most priced rows."""

    global _SEQUENCE
    from sqlalchemy import insert

    from app.core.base import utcnow
    from app.sales.models.deal import SalesDeal

    now = utcnow()
    sellers = {name: uuid.uuid4() for name in _SELLERS}
    with session_factory() as db:
        rows: list[dict] = []
        for _ in range(count):
            _SEQUENCE += 1
            created = now - dt.timedelta(minutes=rng.randint(0, 5 * 365 * 24 * 60))
            contract = rng.random() < 0.5
            status = (rng.choice(["pending", "confirmed", "confirmed", "invoiced", "invoiced", "cancelled"]) if contract
                      else rng.choice(["draft", "open", "open", "open", "open", "cancelled"]))
            offer_number = None if contract and rng.random() < 0.2 else f"O-{_SEQUENCE:07d}"
            contract_number = f"C-{_SEQUENCE:07d}" if contract else None
            buyer = None if rng.random() < 0.15 else rng.choice(_BUYERS)
            seller = None if rng.random() < 0.1 else rng.choice(_SELLERS)
            priced = rng.random() < 0.9
            price = Decimal(rng.randint(5_000, 120_000)) if priced else None
            signed = created + dt.timedelta(days=rng.randint(1, 20)) if contract and status in ("confirmed", "invoiced") else None
            rows.append({
                "id": uuid.uuid4(), "tenant_id": tenant_id, "created_at": created,
                "updated_at": created + dt.timedelta(minutes=rng.randint(0, 60 * 24 * 30)),
                "created_by": None, "updated_by": None,
                "entity_type": "contract" if contract else "offer",
                "number": contract_number or offer_number, "status": status,
                "offer_id": uuid.uuid4() if offer_number else None, "offer_number": offer_number,
                "contract_id": uuid.uuid4() if contract else None, "contract_number": contract_number,
                "contact_id": uuid.uuid4() if buyer else None, "contact_label": buyer, "contact_locality": None,
                "contact_denorm_refreshed_at": created if buyer else None,
                "vehicle_label": None if rng.random() < 0.05 else rng.choice(_CARS),
                "stock_item_label": None if rng.random() < 0.4 else f"L-{rng.randint(1, 99_999):05d}",
                "owner_user_id": sellers[seller] if seller else None, "owner_label": seller,
                "owner_label_refreshed_at": created if seller else None,
                "gross_price": price,
                "margin": price * Decimal("0.07") - Decimal(rng.randint(0, 3_000)) if price and rng.random() < 0.8 else None,
                "documents_count": rng.choice([0, 0, 1, 1, 2, 3]),
                "vehicle_changed_at": created + dt.timedelta(days=2) if rng.random() < 0.05 else None,
                "contract_signed_at": signed,
            })
            if len(rows) >= 5000:
                db.execute(insert(SalesDeal), rows)
                db.commit()
                rows.clear()
        if rows:
            db.execute(insert(SalesDeal), rows)
            db.commit()


def _registry():
    # Imported here, after the harness has pointed `DMS_DATABASE_URL` at the seeded database.
    from app.sales.services.deal_grid import DEAL_COLUMNS

    return DEAL_COLUMNS


DEAL_GRID = Grid(
    path="/v1/sales/deals", registry=_registry, seed=_seed_deals, items=100_000, other_tenants=4,
    tables=("sales_deal",), role="sales",
)


if __name__ == "__main__":
    sys.exit(main(DEAL_GRID, __doc__ or ""))
