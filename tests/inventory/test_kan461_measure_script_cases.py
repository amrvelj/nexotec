"""KAN-461: every case the list-query measurement times
(`scripts/list_query_measure.py`) is a request the grid it measures accepts
— every field sorted both ways and every condition it serves — so the
measurement cannot drift from the registry it measures; and each grid's
script hands the harness that grid's own registry (Stock:
`measure_list_query_performance.py`; Contacts since PR-2:
`measure_contact_list_query_performance.py`). The scripts seed a throwaway
database and are run by hand; their numbers are in the PRs and the PRDs."""

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

from app.contact.services.contact_grid import CONTACT_COLUMNS, DEFAULT_CONTACT_SORT
from app.core.list_query import parse_list_query
from app.inventory.services.stock_grid import DEFAULT_STOCK_ITEM_SORT, STOCK_ITEM_COLUMNS

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"


def _script(name: str, monkeypatch: pytest.MonkeyPatch):
    # The scripts import their harness as a sibling, as `python scripts/<name>.py` does.
    monkeypatch.syspath_prepend(str(_SCRIPTS))
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.delitem(sys.modules, "list_query_measure", raising=False)
    spec.loader.exec_module(module)  # imports the harness afresh; the monkeypatch drops it again afterwards
    return module, sys.modules["list_query_measure"]


@pytest.mark.parametrize(
    ("script", "grid", "registry", "default_sort", "path"),
    [
        ("measure_list_query_performance", "STOCK_GRID", STOCK_ITEM_COLUMNS, DEFAULT_STOCK_ITEM_SORT,
         "/v1/inventory/stock-items"),
        ("measure_contact_list_query_performance", "CONTACT_GRID", CONTACT_COLUMNS, DEFAULT_CONTACT_SORT,
         "/v1/contacts"),
    ],
)
def test_every_measured_case_is_a_request_the_grid_accepts(monkeypatch, script, grid, registry, default_sort, path):
    module, harness = _script(script, monkeypatch)
    measured = getattr(module, grid)
    assert measured.path == path
    assert measured.registry() is registry
    cases = [case for spec in registry for case in harness._cases(spec)]

    assert len(cases) == sum(2 + len(spec.allowed_operators) for spec in registry)
    for _label, params in cases:
        parse_list_query(
            registry,
            filters=[params["filter"]] if "filter" in params else None,
            sort=params.get("sort"),
            default_sort=default_sort,
            limit=50,
            cursor=None,
        )


@pytest.mark.parametrize(
    "script", ["list_query_measure", "measure_list_query_performance", "measure_contact_list_query_performance"]
)
def test_no_measurement_script_imports_the_app_before_the_database_is_chosen(script):
    """`app.db` builds its engine from `DMS_DATABASE_URL` when first imported. The harness
    points that variable at the seeded database after the scripts are loaded, so a
    module-level `app` import would time the default database's empty scope and pass falsely
    (KAN-461 review). Every `app` import is inside a function."""

    tree = ast.parse((_SCRIPTS / f"{script}.py").read_text())
    top_level = [
        node.module if isinstance(node, ast.ImportFrom) else alias.name
        for node in tree.body
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in (node.names if isinstance(node, ast.Import) else [None])
    ]
    assert not [name for name in top_level if name and (name == "app" or name.startswith("app."))]


def test_the_stock_seed_builds_rows_the_model_accepts(monkeypatch):
    """KAN-1226: the Stock script's seed ran only by hand, so a renamed column
    (`supplier_name` → `supplier_label`, KAN-465) left it dying with a TypeError before
    any measurement. Its rows are built here against a session that only collects them."""

    import random
    import uuid

    from app.inventory.models.stock_item import StockItem

    script, _harness = _script("measure_list_query_performance", monkeypatch)
    added: list = []

    class _Collecting:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def add_all(self, rows):
            added.extend(rows)

        def commit(self):
            pass

    script._seed(_Collecting, uuid.uuid4(), 25, random.Random(1226))
    assert len(added) == 25 and all(isinstance(row, StockItem) for row in added)
