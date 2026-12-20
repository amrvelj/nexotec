"""KAN-461 PR-4d, exit criterion 4 for the catalogue grid: a page of the brand's stored tree
timed for every registry column sorted both ways and every condition it serves, against Anto's
budget (2026-11-15): **p95 ≤ 250 ms server-side per list request** (the page with its count),
on the first page and on the last (the page number is an offset, KAN-900).

The catalogue's page is not a tenant's list (`list_query_measure.py` times those through their
endpoint): it is one brand's stored tree, shared by every business (KAN-892). What grows with the
data is the tree read — the filtered, sorted page and its count (`catalogue_tree.variant_page`),
timed here with the registry bound to the seeded code map as a request binds it. The rest of a
request is independent of the tree's size: the 25 rows the page stores (`store_seen_variants`,
fill-NULL) and the connection and licence checks.

The size is an assumption, stated so it can be corrected: the largest brand tree is taken as
5'000 versions (a volume brand's passenger cars over every generation, «Gebrauchtwagen» mode,
which lists them all), times ten — `--items` 50'000 versions in the measured tree, beside
`--other-trees` trees of the same size (the table holds every stored brand).

    python scripts/measure_catalogue_grid_performance.py \\
        --database-url postgresql+psycopg://dms:dms@localhost:5432/postgres
"""

import argparse
import os
import random
import statistics
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUDGET_MS = 250.0
PROVIDER = "auto_i_dat"
KIND = "passenger_car"
KIND_CODE = "01"
_MODELS = ["Golf", "Polo", "Passat", "Tiguan", "Touran", "Arteon", "Ölmühle", "Élan", "ID.4", "T-Roc"]
_WORDS = ["TSI", "TDI", "Life", "Style", "R-Line", "4MOTION", "DSG", "GTI", "eHybrid", "Comfortline"]


def _seed_tree(session_factory, brand: str, count: int, rng: random.Random) -> uuid.UUID:
    from sqlalchemy import insert

    from app.core.base import utcnow
    from app.vehicle.models.catalogue_tree import CatalogueTreeSnapshot, CatalogueTreeVersion
    from app.vehicle.services.catalogue_tree import TREE_SHAPE

    snapshot_id = uuid.uuid4()
    with session_factory() as db:
        db.execute(insert(CatalogueTreeSnapshot), [{
            "id": snapshot_id, "provider_code": PROVIDER, "vehicle_kind_code": KIND_CODE, "brand_key": brand.lower(),
            "brand": brand, "version_count": count, "fetched_at": utcnow(), "tree_shape": TREE_SHAPE,
        }])
        rows: list[dict] = []
        for n in range(count):
            model = rng.choice(_MODELS)
            year = rng.randint(1990, 2026)
            produced_to = None if rng.random() < 0.3 else (year + rng.randint(0, 8)) * 100 + rng.randint(1, 12)
            prices = [{"year": y, "price": rng.randint(15_000, 90_000)} for y in range(year, min(year + rng.randint(0, 3), 2026) + 1)]
            rows.append({
                "id": uuid.uuid4(), "snapshot_id": snapshot_id, "fz_key": f"{n:08d}", "vehicle_type": "passenger",
                "vehicle_type_nr": KIND_CODE, "brand_nr": "911", "model_search": model.upper(), "model": model,
                "model_group_key": str(100_000 + _MODELS.index(model) * 10 + (year - 1990) // 8),
                "model_production_year_from": year, "model_production_year_to": None if produced_to is None else produced_to // 100,
                "version": " ".join(rng.sample(_WORDS, 3)) + f" {rng.randint(60, 400)} PS",
                "production_from": None if rng.random() < 0.05 else year * 100 + rng.randint(1, 12),
                "production_to": produced_to,
                "body_code": rng.choice(["1", "2", "5", "7"]), "gearbox_code": rng.choice(["1", "5"]),
                "drive_code": rng.choice(["1", "2", "5"]), "fuel_code": rng.choice(["1", "3", "4", "6"]),
                "gears": rng.choice([None, 5, 6, 7, 8]), "displacement_ccm": rng.choice([None, 999, 1498, 1968, 2995]),
                "cylinders": rng.choice([3, 4, 6]), "kw": rng.choice([None, 0, 70, 110, 150, 235]),
                "ps": rng.choice([None, 95, 150, 204, 320]), "total_kw": None, "total_ps": None,
                "doors": rng.choice([2, 3, 4, 5]), "seats": rng.choice([2, 4, 5, 7]),
                "weight_empty_kg": rng.randint(1000, 2400), "weight_total_kg": rng.randint(1500, 3000),
                "type_approval_numbers": [f"{rng.randint(1, 9)}{rng.choice('ABCDEFG')}{rng.randint(100, 999)}"],
                "catalogue_prices": prices,
                "latest_list_price": max((p["year"], p["price"]) for p in prices)[1] if prices else None,
            })
            if len(rows) >= 5000:
                db.execute(insert(CatalogueTreeVersion), rows)
                rows.clear()
        if rows:
            db.execute(insert(CatalogueTreeVersion), rows)
        db.commit()
    return snapshot_id


def _cases(spec) -> list[tuple[str, list[str], str | None]]:
    """(label, filters, sort) for every sort direction and every condition the column serves."""

    cases: list[tuple[str, list[str], str | None]] = []
    if spec.sortable:
        cases += [(f"sort {spec.api_name}:{d}", [], f"{spec.api_name}:{d}") for d in ("asc", "desc")]
    coded = {"fuelType": "diesel", "bodyStyle": "estate", "drivetrain": "awd", "transmission": "manual"}
    for op in spec.allowed_operators:
        if op == "isEmpty":
            value = None
        elif spec.api_name in coded:
            value = coded[spec.api_name]
        elif spec.value_type == "text":
            value = '["tsi","TDI"]' if op == "in" else "tsi"
        else:
            value = "2000,2020" if op == "between" else "2010"
        predicate = f"{spec.api_name}:{op}" + (f":{value}" if value is not None else "")
        cases.append((f"filter {predicate}", [predicate], None))
    return cases


def _measure(args, url: str) -> int:
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker

    from app.core.list_query import filter_clauses, parse_filters, parse_list_sort
    from app.vehicle.services import catalogue_browse, catalogue_tree
    from app.vehicle.services.catalogue_grid import catalogue_variant_columns

    engine = create_engine(url)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    rng = random.Random(461)
    started = time.perf_counter()
    measured = _seed_tree(session_factory, "Volumenmarke", args.items, rng)
    for n in range(args.other_trees):
        _seed_tree(session_factory, f"Marke {n}", args.items, rng)
    with engine.begin() as conn:
        conn.execute(text("ANALYZE vehicle_catalogue_tree_version"))
        rows = conn.execute(text("SELECT count(*) FROM vehicle_catalogue_tree_version")).scalar()
    print(f"Seeded {rows} tree versions ({args.items} in the measured tree) in {time.perf_counter() - started:.0f} s")

    results: list[tuple[str, float, float, float]] = []
    with session_factory() as db:
        binding = catalogue_browse._code_binding(db, provider_code=PROVIDER, vehicle_kind=KIND, kind_code=KIND_CODE)
        registry = catalogue_variant_columns(binding)
        for spec in registry:
            for label, filters, sort in _cases(spec):
                def run(page: int, filters: list[str] = filters, sort: str | None = sort) -> int:
                    query = catalogue_tree.TreeQuery(
                        clauses=filter_clauses(parse_filters(filters, registry)),
                        order=parse_list_sort(sort, registry, default=()),
                    )
                    return catalogue_tree.variant_page(db, snapshot_id=measured, query=query, page=page)[1]

                # The first page and the last: the page number is an offset (KAN-900), so the
                # last page sorts the whole match before it skips to its rows.
                last = max(1, -(-run(1) // catalogue_tree.PAGE_SIZE))
                for page, where in ((1, "page 1"), (last, f"last page {last}")):
                    for _ in range(args.warmup):
                        run(page)
                    timings = []
                    for _ in range(args.runs):
                        t0 = time.perf_counter()
                        run(page)
                        timings.append((time.perf_counter() - t0) * 1000)
                    timings.sort()
                    p95 = timings[max(0, round(0.95 * len(timings)) - 1)]
                    results.append((f"{label}, {where}", statistics.median(timings), p95, timings[-1]))

    results.sort(key=lambda r: r[2], reverse=True)
    print(f"\n{len(results)} cases, {args.runs} timed runs each — slowest p95 first (ms):")
    print(f"{'case':72} {'p50':>7} {'p95':>7} {'max':>7}")
    for label, p50, p95, worst in results[:15]:
        print(f"{label:72} {p50:7.1f} {p95:7.1f} {worst:7.1f}")
    all_p95 = [r[2] for r in results]
    print(f"\nAcross all cases: median p95 {statistics.median(all_p95):.1f} ms, worst p95 {max(all_p95):.1f} ms "
          f"(budget {BUDGET_MS:.0f} ms)")
    over = [r for r in results if r[2] > BUDGET_MS]
    print("WITHIN BUDGET" if not over else f"OVER BUDGET: {len(over)} case(s)")
    engine.dispose()
    return 0 if not over else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--database-url", default="postgresql+psycopg://dms:dms@localhost:5432/postgres")
    parser.add_argument("--items", type=int, default=50_000, help="versions in the measured tree (default 50'000)")
    parser.add_argument("--other-trees", type=int, default=4, help="other brand trees of that size (default 4)")
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--runs", type=int, default=20)
    args = parser.parse_args()

    import psycopg

    name = f"dms_perf_{uuid.uuid4().hex[:10]}"
    admin_dsn = args.database_url.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    url = f"{args.database_url.rpartition('/')[0]}/{name}"
    try:
        env = {**os.environ, "DMS_DATABASE_URL": url}
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "heads"], cwd=ROOT, env=env, check=True, capture_output=True)
        os.environ["DMS_DATABASE_URL"] = url
        return _measure(args, url)
    finally:
        with psycopg.connect(admin_dsn, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


if __name__ == "__main__":
    sys.exit(main())
