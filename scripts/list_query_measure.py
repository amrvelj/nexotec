"""KAN-461 exit criterion 4: the harness that times a list-query grid at ten
times the largest expected business, against Anto's budget (2026-11-15):
**p95 ≤ 250 ms server-side per list request** (the first page with its count,
any sort or filter). It knows no context: each grid's script
(`measure_list_query_performance.py` for Stock,
`measure_contact_list_query_performance.py` for Contacts,
`measure_vehicle_list_query_performance.py` for Vehicles,
`measure_valuation_list_query_performance.py` for Valuations,
`measure_deal_list_query_performance.py` for Sales,
`measure_user_list_query_performance.py` for Users) seeds its own
context's rows and hands its registry here (ADR-047: a script writes one
context).

What it does, on a throwaway Postgres database (never the dev or test one):

1. creates `dms_perf_<random>` on the server of `--database-url` and migrates
   it with `alembic upgrade heads` — the measured schema is the real one;
2. seeds `--items` rows for the measured business (or group), plus
   `--other-tenants` × `--items` for others, so the planner sees a table of a
   realistic size; then ANALYZE;
3. calls the grid's endpoint in-process (FastAPI's TestClient, a minted
   token), for every registry field sorted both ways and every condition it
   serves (the first page, limit 50, with its count): `--warmup` untimed
   calls, then `--runs` timed ones each;
4. prints p50 / p95 / max per case and whether every p95 is within the
   budget; drops the database. Exits 1 when a case is over budget.
"""

import argparse
import dataclasses
import json
import os
import random
import statistics
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BUDGET_MS = 250.0


@dataclasses.dataclass(frozen=True)
class Grid:
    """One measured grid: its endpoint, the registry behind it, how one
    business (or group) is seeded, the tables to ANALYZE (the counted one
    first) and the role that reads it."""

    path: str
    # A function, called once the database is chosen: importing a context's registry imports
    # `app`, whose engine is built from `DMS_DATABASE_URL` at that moment (KAN-461 review).
    registry: Callable[[], Sequence[Any]]
    seed: Callable[[Any, uuid.UUID, int, random.Random], None]
    items: int
    other_tenants: int
    tables: tuple[str, ...]
    role: str
    scoped_by_group: bool = False
    # Where the page's rows are in the response (Vehicles answers `filtered.items`, KAN-461 PR-3).
    items_path: tuple[str, ...] = ("items",)
    # A path naming the measured business (`{scope}`, the Users list, KAN-461 PR-4b) and a reader
    # who is its manager rather than a role holder.
    dealer_manager: bool = False


def _admin_url(url: str, database: str) -> str:
    base, _, _ = url.rpartition("/")
    return f"{base}/{database}"


def main(grid: "Grid", doc: str) -> int:
    parser = argparse.ArgumentParser(description=doc.split("\n\n")[0])
    parser.add_argument("--database-url", default="postgresql+psycopg://dms:dms@localhost:5432/postgres")
    parser.add_argument("--items", type=int, default=None, help=f"rows of the measured business or group (default {grid.items})")
    parser.add_argument("--other-tenants", type=int, default=None, help="other businesses or groups of that size")
    parser.add_argument("--warmup", type=int, default=3)
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--keep", action="store_true", help="keep the database afterwards")
    parser.add_argument("--text-value", default="a", help="the value a text condition is timed with (default «a»)")
    parser.add_argument(
        "--fields", default=None,
        help="comma-separated registry fields to time (default: every field) — one column's cases at full size",
    )
    args = parser.parse_args()
    args.items = grid.items if args.items is None else args.items
    args.other_tenants = grid.other_tenants if args.other_tenants is None else args.other_tenants

    import psycopg

    name = f"dms_perf_{uuid.uuid4().hex[:10]}"
    admin_dsn = args.database_url.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    url = _admin_url(args.database_url, name)
    try:
        env = {**os.environ, "DMS_DATABASE_URL": url}
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "heads"], cwd=ROOT, env=env, check=True, capture_output=True
        )
        os.environ["DMS_DATABASE_URL"] = url
        return _measure(grid, args, url)
    finally:
        if not args.keep:
            with psycopg.connect(admin_dsn, autocommit=True) as conn:
                conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _cases(spec, text_value: str = "a") -> list[tuple[str, dict]]:
    """(label, query params) for every sort direction and condition; a text condition takes
    `text_value` (`--text-value`: «a» is a narrow match on most columns, «1» a broad one on a
    plate)."""

    cases = [(f"sort {spec.api_name}:{d}", {"sort": f"{spec.api_name}:{d}"}) for d in ("asc", "desc")]
    sample = {
        "text": text_value,
        "number": "50000",
        "money": "30000",
        "boolean": "true",
    }
    for op in spec.allowed_operators:
        kind = spec.value_type
        if op == "isEmpty":
            value = None
        elif kind == "text" and op == "in":
            # KAN-1204 (ADR-377): a text set is a JSON array.
            value = json.dumps([text_value, text_value.upper()])
        elif kind == "enum":
            codes = spec.enum_codes
            value = ",".join(codes[:2]) if op == "in" else codes[0]
        elif kind in ("number", "money"):
            value = "10000,60000" if op == "between" else sample[kind]
        elif kind in ("date", "datetime"):
            value = "30" if op in ("inTheLastDays", "moreThanDaysAgo") else (
                "2025-06-01" if op in ("on", "before", "after", "atLeast", "atMost") else (
                    "2025-01-01,2025-06-01" if op == "between" else None
                )
            )
        else:
            value = sample[kind]
        predicate = f"{spec.api_name}:{op}" + (f":{value}" if value is not None else "")
        cases.append((f"filter {predicate}", {"filter": predicate}))
    return cases


def _measure(grid: "Grid", args, url: str) -> int:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, make_url, text
    from sqlalchemy.orm import sessionmaker

    from app.core.auth import AccessRole, create_access_token
    from app.db import engine as app_engine
    from app.main import app

    # The API under test must read the seeded database, or every case times an empty scope
    # and the run passes falsely.
    if app_engine.url.database != make_url(url).database:
        raise SystemExit(f"the API reads {app_engine.url.database}, not the seeded {make_url(url).database}")
    registry = grid.registry()

    engine = create_engine(url)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    rng = random.Random(461)
    tenant_id = uuid.uuid4()
    group_id = uuid.uuid4()
    scope = group_id if grid.scoped_by_group else tenant_id
    path = grid.path.replace("{scope}", str(scope))
    started = time.perf_counter()
    grid.seed(session_factory, scope, args.items, rng)
    for _ in range(args.other_tenants):
        grid.seed(session_factory, uuid.uuid4(), args.items, rng)
    with engine.begin() as conn:
        for table in grid.tables:
            conn.execute(text(f"ANALYZE {table}"))
        rows = conn.execute(text(f"SELECT count(*) FROM {grid.tables[0]}")).scalar()
    print(f"Seeded {rows} {grid.tables[0]} rows ({args.items} in the measured scope) in {time.perf_counter() - started:.0f} s")

    token = create_access_token(
        user_id=uuid.uuid4(), tenant_id=tenant_id, group_id=group_id, roles=frozenset({AccessRole(grid.role)}),
        is_dealer_manager=grid.dealer_manager,
    )
    headers = {"Authorization": f"Bearer {token}"}
    results: list[tuple[str, float, float, float, dict]] = []
    with TestClient(app) as client:
        first = client.get(path, params={"limit": 1}, headers=headers)
        body = first.json() if first.status_code == 200 else {}
        for key in grid.items_path:
            body = body.get(key, {}) if isinstance(body, dict) else {}
        if first.status_code != 200 or not body:
            raise SystemExit(f"the measured scope reads no rows ({first.status_code}): not the seeded database")
        wanted = set(args.fields.split(",")) if args.fields else None
        unknown = (wanted or set()) - {spec.api_name for spec in registry}
        if unknown:
            raise SystemExit(f"--fields names no registry field: {sorted(unknown)}")
        for spec in registry:
            if wanted is not None and spec.api_name not in wanted:
                continue
            for label, params in _cases(spec, args.text_value):
                query = {**params, "limit": 50}
                for _ in range(args.warmup):
                    response = client.get(path, params=query, headers=headers)
                    assert response.status_code == 200, (label, response.text)
                timings = []
                for _ in range(args.runs):
                    t0 = time.perf_counter()
                    client.get(path, params=query, headers=headers)
                    timings.append((time.perf_counter() - t0) * 1000)
                timings.sort()
                p95 = timings[max(0, round(0.95 * len(timings)) - 1)]
                results.append((label, statistics.median(timings), p95, timings[-1], query))

    results.sort(key=lambda r: r[2], reverse=True)
    print(f"\n{len(results)} cases, {args.runs} timed runs each — slowest p95 first (ms):")
    print(f"{'case':58} {'p50':>7} {'p95':>7} {'max':>7}")
    for label, p50, p95, worst, _ in results[:15]:
        print(f"{label:58} {p50:7.1f} {p95:7.1f} {worst:7.1f}")
    all_p95 = [r[2] for r in results]
    print(
        f"\nAcross all cases: median p95 {statistics.median(all_p95):.1f} ms, worst p95 {max(all_p95):.1f} ms "
        f"(budget {BUDGET_MS:.0f} ms)"
    )
    over = [r for r in results if r[2] > BUDGET_MS]
    print("WITHIN BUDGET" if not over else f"OVER BUDGET: {len(over)} case(s)")
    for label, *_ in over:
        print(f"  {label}")
    engine.dispose()
    return 0 if not over else 1


