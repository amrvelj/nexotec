"""KAN-461 PR-4a, exit criterion 4 for Valuations: `GET /v1/valuations` timed
as the Stock grid is (`list_query_measure.py` says how), on a business of
`--items` valuations (default 50'000), beside `--other-tenants` other businesses
of the same size (valuations are tenant-private, ADR-029). The size is an
assumption, stated so it can be corrected: a large business values about
1'000 cars a year and keeps every valuation (none is ever deleted, ADR-066) —
five years of them, times ten. Each valuation carries 0–3 deductions and ~10%
a provider quote. The worked-out columns (vehicle, status) are expressions
on the row.

    python scripts/measure_valuation_list_query_performance.py \\
        --database-url postgresql+psycopg://dms:dms@localhost:5432/postgres
"""

import datetime as dt
import random
import sys
import uuid
from decimal import Decimal

from list_query_measure import Grid, main

_CARS = [("VW", "Golf", "1.5 TSI Life"), ("Škoda", "Octavia", "RS"), ("BMW", "320d", "Touring"),
         ("Audi", "A4", "Avant 40 TDI"), ("Toyota", "Yaris", "Hybrid"), ("Mercedes-Benz", "C 200", None),
         ("Renault", "Clio", "TCe 90"), ("Ford", "Focus", "ST-Line"), ("Peugeot", "308", None),
         ("Volvo", "XC60", "B4"), ("Ödön", "Ärger", "Élan")]
_DEDUCTIONS = ["Reifen", "Steinschlag", "Service fällig", "Kratzer Heck", "Bremsen"]
_SEQUENCE = 0


def _seed_valuations(session_factory, tenant_id: uuid.UUID, count: int, rng: random.Random) -> None:
    """`count` valuations of one business: ~10% drafts, ~20% used, about a third
    expired, ~40% without a contact, ~15% without a VIN, ~30% with a configuration;
    0–3 deductions each; ~10% an auto-i-dat figure with its quote."""

    global _SEQUENCE
    from sqlalchemy import insert

    from app.core.base import utcnow
    from app.core.uuid7 import uuid7
    from app.valuation.models.valuation import Valuation, ValuationDeduction, ValuationProviderQuote, ValuationSource

    now = utcnow()
    users = [uuid.uuid4() for _ in range(12)]
    with session_factory() as db:
        quotes: list[dict] = []
        valuations: list[dict] = []
        deductions: list[dict] = []

        def flush() -> None:
            for model, rows in ((ValuationProviderQuote, quotes), (Valuation, valuations), (ValuationDeduction, deductions)):
                if rows:
                    db.execute(insert(model), rows)
                    rows.clear()
            db.commit()

        for _ in range(count):
            _SEQUENCE += 1
            created = now - dt.timedelta(minutes=rng.randint(0, 5 * 365 * 24 * 60))
            valid_from = created.date()
            valid_until = created + dt.timedelta(days=rng.choice([14, 30, 30, 60]))
            make, model, trim = rng.choice(_CARS)
            offer = Decimal(rng.randint(1_000, 80_000))
            configuration = rng.random() < 0.3
            quote_id = None
            source = ValuationSource.MANUAL
            first_registration = created.date() - dt.timedelta(days=rng.randint(200, 6000))
            mileage = rng.randint(500, 250_000)
            configuration_id = uuid.uuid4() if configuration else None
            if configuration and rng.random() < 0.35:
                quote_id = uuid7()
                source = ValuationSource.AUTO_I_DAT
                quotes.append(_quote_row(rng, quote_id, tenant_id, configuration_id, make, model, first_registration,
                                         mileage, offer, created))
            used = rng.random() < 0.2
            valuations.append({
                "id": uuid7(), "tenant_id": tenant_id, "version": 1, "created_at": created,
                "updated_at": created + dt.timedelta(minutes=rng.randint(0, 600)),
                "created_by": rng.choice(users), "updated_by": None,
                "valuation_number": f"B-{_SEQUENCE:07d}",
                "vehicle_id": None if rng.random() < 0.5 else uuid.uuid4(),
                "vehicle_make": make, "vehicle_model": model, "vehicle_trim": trim,
                "vehicle_plate": None if rng.random() < 0.4 else f"ZH {rng.randint(1000, 999999)}",
                "vehicle_vin": None if rng.random() < 0.15 else f"WVWZZZ1KZ{_SEQUENCE:08d}",
                "vehicle_first_registration": first_registration, "mileage": mileage,
                "configuration_id": configuration_id,
                "configuration_label": f"{make} {model} {trim or ''}".strip() if configuration else None,
                "configuration_label_refreshed_at": created if configuration else None,
                "contact_id": None if rng.random() < 0.4 else uuid.uuid4(),
                "contact_label": None, "contact_label_refreshed_at": None,
                "source": source, "provider_value": offer + 1500 if quote_id else None,
                "final_offer": offer, "note": None if rng.random() < 0.6 else "Kratzer am Heck, Service fällig",
                "valid_from": valid_from, "valid_until": valid_until, "is_draft": rng.random() < 0.1,
                "used_at": created + dt.timedelta(days=3) if used else None,
                "supersedes_valuation_id": None, "provider_quote_id": quote_id,
            })
            if valuations[-1]["contact_id"] is not None:
                valuations[-1]["contact_label"] = rng.choice(["Didier Perrin", "Anna Müller", "Luca Bianchi", "Émile Roux"])
                valuations[-1]["contact_label_refreshed_at"] = created
            for position in range(rng.choice([0, 0, 1, 2, 3])):
                deductions.append({
                    "id": uuid7(), "tenant_id": tenant_id, "valuation_id": valuations[-1]["id"],
                    "label": rng.choice(_DEDUCTIONS), "amount": Decimal(rng.randint(100, 2500)), "position": position,
                    "created_at": created, "updated_at": created,
                })
            if len(valuations) >= 5000:
                flush()
        flush()


def _quote_row(rng, quote_id, tenant_id, configuration_id, make, model, first_registration, mileage, offer, created) -> dict:
    """A provider quote the valuation's auto-i-dat figure came from (written once, tenant-private)."""

    from app.valuation.models.valuation import ResidualTableState

    return {
        "id": quote_id, "tenant_id": tenant_id, "configuration_id": configuration_id,
        "configuration_label": f"{make} {model}", "configuration_label_refreshed_at": created,
        "fz_key": f"FZ{rng.randint(10_000, 99_999)}", "model_year": first_registration.year,
        "first_registration": first_registration, "mileage": mileage, "option_keys": [],
        "exchange_price": offer, "purchase_price": offer - 500, "sale_price": offer + 3000,
        "provider_manual": False, "screen_messages": [], "print_messages": [],
        "residual_table_state": ResidualTableState.PRESENT, "residual_table": [],
        "provider_request_ref": uuid.uuid4(), "fetched_at": created, "created_at": created, "updated_at": created,
    }


def _registry():
    # Imported here, after the harness has pointed `DMS_DATABASE_URL` at the seeded database.
    from app.valuation.services.valuation_grid import VALUATION_COLUMNS

    return VALUATION_COLUMNS


VALUATION_GRID = Grid(
    path="/v1/valuations", registry=_registry, seed=_seed_valuations, items=50_000, other_tenants=4,
    tables=("valuation", "valuation_deduction", "valuation_provider_quote"), role="sales",
)


if __name__ == "__main__":
    sys.exit(main(VALUATION_GRID, __doc__ or ""))
