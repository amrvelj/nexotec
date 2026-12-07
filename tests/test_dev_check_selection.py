"""KAN-997 (ADR-308): scripts/dev/check's backend lane runs the tests a diff can reach.

A change in one context reaches that context, every context that may call it (ranked above it in
the direction test's `_RANK`, or importing it through `_DEBT`), and every test that reaches one of
those by import or by an API path. Anything the selection cannot place runs the whole suite.

The planted repository below pins the rules on a known layout; the last tests run the selection on
this repository's own tests. scripts/dev/check's config lane runs this file (no database).
"""

import importlib.util
import pathlib
import sys
import textwrap

import pytest

_REPO = pathlib.Path(__file__).resolve().parents[1]
_MODULE = _REPO / "scripts" / "dev" / "backend_selection.py"


@pytest.fixture(scope="module")
def bs():
    spec = importlib.util.spec_from_file_location("dev_backend_selection_under_test", _MODULE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_DIRECTION = '''
_RANK: dict[str, int] = {"core": 0, "platform": 1, "vehicle": 4, "contact": 5, "sales": 8, "aftersales": 8,
                         "reporting": 10}
_TOP_LEVEL: dict[str, int] = {"db": 0, "main": 100, "api": 100}
_DEBT: dict[tuple[str, str, str], str] = {DEBT}
'''

_FILES = {
    "tests/__init__.py": "",
    "tests/conftest.py": "import app.platform.public\n",
    "tests/identity_support.py": "def sign_in(client):\n    return client.post('/v1/auth/login')\n",
    "tests/test_root.py": "def test_x():\n    pass\n",
    "tests/architecture/test_arch.py": "def test_x():\n    pass\n",
    "tests/cross_context/test_flow.py": "def test_x():\n    pass\n",
    "tests/platform/test_platform.py": "from tests.identity_support import sign_in\n",
    "tests/platform/test_platform_composed.py": "def test_x(client):\n    client.get(f'/v1/contacts/{1}/vehicles')\n",
    "tests/vehicle/test_vehicle.py": "def test_x(client):\n    client.get('/v1/vehicles')\n",
    "tests/vehicle/test_vehicle_calls_sales.py": "def test_x(client, i):\n    client.get(f'/v1/offers/{i}')\n",
    "tests/contact/test_contact.py": "import app.contact.public\n",
    "tests/sales/__init__.py": "",
    "tests/sales/offer_support.py": "OFFERS = 'offers'\n",
    "tests/sales/test_offers.py": "from .offer_support import OFFERS\n",
    "tests/aftersales/test_orders.py": "import app.aftersales.public\n",
    "tests/aftersales/test_orders_import_sales.py": "from app.sales.public import price\n",
    "tests/aftersales/test_orders_use_offer_support.py": "from tests.sales.offer_support import OFFERS\n",
    "tests/reporting/test_projection.py": "def test_x():\n    pass\n",
    "tests/test_seed_script.py": "import scripts.seed_demo\n",
    "tests/platform/test_reads_spa.py": "PATH = 'frontend/apps/dms/src'\n",
    "app/api/v1/contact_vehicles.py": "from app.contact.public import a\nfrom app.vehicle.public import b\n",
}
_ROUTES = [
    ("/v1/auth/login", "app.platform.identity.api.auth"),
    ("/v1/vehicles", "app.vehicle.api.vehicles"),
    ("/v1/offers/{offer_id}", "app.sales.api.offers"),
    ("/v1/contacts/{contact_id}/vehicles", "app.api.v1.contact_vehicles"),
]
_ALWAYS = {"tests/test_root.py", "tests/test_seed_script.py", "tests/architecture/test_arch.py",
           "tests/cross_context/test_flow.py"}


def _repo(tmp_path, debt="{}", extra=None):
    for path, text in {**_FILES, **(extra or {})}.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    direction = tmp_path / "tests" / "architecture" / "test_context_dependency_direction.py"
    direction.write_text(textwrap.dedent(_DIRECTION).replace("{DEBT}", debt))
    return str(tmp_path)


def _picked(bs, root, files, routes=_ROUTES, readers=None):
    selection = bs.select(root, files, routes, readers)
    assert not selection.full, selection.reason
    return set(selection.tests) - _ALWAYS - {"tests/architecture/test_context_dependency_direction.py"}


def test_a_change_in_a_low_context_selects_every_context_above_it(bs, tmp_path):
    root = _repo(tmp_path)
    assert _picked(bs, root, ["app/vehicle/services/x.py"]) == {
        "tests/vehicle/test_vehicle.py", "tests/vehicle/test_vehicle_calls_sales.py",
        "tests/contact/test_contact.py", "tests/sales/test_offers.py", "tests/aftersales/test_orders.py",
        "tests/aftersales/test_orders_import_sales.py", "tests/aftersales/test_orders_use_offer_support.py",
        "tests/reporting/test_projection.py",
        "tests/platform/test_platform_composed.py",  # its route is served by a root that imports vehicle
    }


def test_a_change_in_the_top_context_selects_no_other_context(bs, tmp_path):
    root = _repo(tmp_path)
    selection = bs.select(root, ["app/reporting/projection.py"], _ROUTES)
    assert selection.changed == ["reporting"] and selection.affected == ["reporting"]
    assert _picked(bs, root, ["app/reporting/projection.py"]) == {"tests/reporting/test_projection.py"}


def test_a_peer_is_not_selected_but_a_test_reaching_the_change_is(bs, tmp_path):
    """aftersales is sales' peer: its own tests stay out, except the ones that import sales or
    call a sales route - and a lower context's test that calls a sales route."""
    root = _repo(tmp_path)
    assert _picked(bs, root, ["app/sales/api/offers.py"]) == {
        "tests/sales/test_offers.py", "tests/reporting/test_projection.py",
        "tests/aftersales/test_orders_import_sales.py", "tests/vehicle/test_vehicle_calls_sales.py",
    }


_ROOTS = {
    "app/db.py": "from app.core.config import get_settings\n",
    "app/message_type_registry.py": "from app.sales.public import register_message_types\n",
    "app/main.py": "from app.api.v1 import router\nfrom app.message_type_registry import registry\n",
    "app/api/v1/__init__.py": "from .contact_vehicles import a\n",
    "tests/route_walk.py": "def api_routes(routes):\n    return routes\n",
    "tests/conftest.py": "import app.platform.public\nfrom app.main import app\n",  # the harness: no reach
    "tests/platform/test_uses_db.py": "from app.db import Base\n",
    "tests/platform/test_message_types.py": "from app.message_type_registry import registry\n",
    "tests/platform/test_through_main.py": "from app import main\n",
    "tests/platform/test_walks_routes.py": "from tests.route_walk import api_routes\n",
    "tests/platform/test_walks_openapi.py": "def test_x(client):\n    client.app.openapi()\n",
    "tests/platform/test_walks_app_routes.py": "def test_x(client):\n    assert client.app.routes\n",
}


def test_a_test_reaching_a_context_through_a_composition_root_is_selected(bs, tmp_path):
    """The reviewer's case (KAN-997): a test that reaches sales through `app.message_type_registry`,
    `app.main` (and on through `app.api.v1`'s relative import), or that walks every route or the
    OpenAPI document, runs for a sales change; one importing a root that reaches no context does not."""
    root = _repo(tmp_path, extra=_ROOTS)
    sales = _picked(bs, root, ["app/sales/api/offers.py"])
    assert {"tests/platform/test_message_types.py", "tests/platform/test_through_main.py",
            "tests/platform/test_walks_routes.py", "tests/platform/test_walks_openapi.py",
            "tests/platform/test_walks_app_routes.py"} <= sales
    assert "tests/platform/test_uses_db.py" not in sales
    reporting = _picked(bs, root, ["app/reporting/projection.py"])  # main reaches no reporting code
    assert "tests/platform/test_through_main.py" not in reporting
    assert "tests/platform/test_message_types.py" not in reporting
    assert {"tests/platform/test_walks_routes.py", "tests/platform/test_walks_openapi.py"} <= reporting
    vehicle = _picked(bs, root, ["app/vehicle/services/x.py"])  # main -> api.v1 -> contact_vehicles -> vehicle
    assert "tests/platform/test_through_main.py" in vehicle


def test_a_root_the_checkout_does_not_hold_reaches_every_context(bs, tmp_path):
    root = _repo(tmp_path, extra={"tests/platform/test_ghost.py": "from app.ghost_registry import x\n"})
    assert "tests/platform/test_ghost.py" in _picked(bs, root, ["app/reporting/projection.py"])


def test_a_debt_entry_makes_the_importing_context_a_dependent(bs, tmp_path):
    root = _repo(tmp_path, debt='{("app/vehicle/x.py", "app.sales.public", ""): "KAN-1"}')
    picked = _picked(bs, root, ["app/sales/api/offers.py"])
    assert {"tests/vehicle/test_vehicle.py", "tests/contact/test_contact.py"} <= picked  # vehicle, and above it


@pytest.mark.parametrize("path", [
    "app/core/outbox.py", "app/db.py", "app/main.py", "app/api/v1/contact_vehicles.py", "app/x_registry.py",
    "app/newcontext/x.py", "tests/conftest.py", "tests/identity_support.py", "tests/fixtures/a.json",
    "pyproject.toml", "alembic/env.py", "alembic.ini", "alembic/versions/abc_root_chain.py",
    "alembic/versions/customer/abc.py", ".github/workflows/test.yml",
])
def test_a_file_the_selection_cannot_place_runs_every_test(bs, tmp_path, path):
    selection = bs.select(_repo(tmp_path), ["app/sales/x.py", path], _ROUTES)
    assert selection.full and selection.reason, path
    assert selection.record() == ""


def test_without_the_routes_or_the_layer_order_every_test_runs(bs, tmp_path):
    root = _repo(tmp_path)
    assert bs.select(root, ["app/sales/x.py"], None).full
    (tmp_path / "tests" / "architecture" / "test_context_dependency_direction.py").write_text("_RANK = 1\n")
    assert bs.select(root, ["app/sales/x.py"], _ROUTES).full


def test_a_changed_test_runs_itself_and_a_changed_support_module_its_importers(bs, tmp_path):
    root = _repo(tmp_path)
    assert _picked(bs, root, ["tests/contact/test_contact.py"]) == {"tests/contact/test_contact.py"}
    assert _picked(bs, root, ["tests/sales/offer_support.py"]) == {
        "tests/sales/test_offers.py", "tests/aftersales/test_orders_use_offer_support.py"}
    assert _picked(bs, root, ["tests/aftersales/conftest.py"]) == {
        "tests/aftersales/test_orders.py", "tests/aftersales/test_orders_import_sales.py",
        "tests/aftersales/test_orders_use_offer_support.py"}


def test_a_migration_of_a_context_runs_that_context_and_above(bs, tmp_path):
    root = _repo(tmp_path)
    assert "tests/sales/test_offers.py" in _picked(bs, root, ["alembic/versions/sales/abc_x.py"])
    assert "tests/vehicle/test_vehicle.py" not in _picked(bs, root, ["alembic/versions/sales/abc_x.py"])


def test_a_conftest_reach_counts_for_every_test_below_it(bs, tmp_path):
    """The root conftest imports platform: a platform change reaches every test."""
    selection = bs.select(_repo(tmp_path), ["app/platform/identity/x.py"], _ROUTES)
    assert selection.full and "every test module" in selection.reason


def test_scripts_and_the_spa_select_the_tests_that_name_them(bs, tmp_path):
    root = _repo(tmp_path)
    readers = ["tests/platform/test_reads_spa.py"]
    assert _picked(bs, root, ["frontend/apps/dms/src/x.tsx"], readers=readers) == set(readers)
    assert _picked(bs, root, ["scripts/seed_demo.py"]) == set()  # its test sits at the root and always runs
    assert "tests/test_seed_script.py" in bs.select(root, ["scripts/seed_demo.py"], _ROUTES).tests


def test_the_record_says_what_ran_and_which_context_tests_did_not(bs, tmp_path):
    selection = bs.select(_repo(tmp_path), ["app/sales/api/offers.py"], _ROUTES)
    # 4 picked, 5 always (the root tests, architecture/ with the direction test, cross_context/); the
    # lower contexts' directories ran none of their modules, lowest first (criterion 2, like `not-run=`)
    assert selection.record() == f"backend: sales and above, 9/{selection.total} test modules; not run: tests/{{platform,contact}}"
    assert bs.select(_repo(tmp_path), ["app/platform/x.py"], _ROUTES).record() == ""  # full: nothing left out


def test_a_directory_with_one_module_selected_is_not_named_as_not_run(bs, tmp_path):
    # vehicle sits below sales, but tests/vehicle/test_vehicle_calls_sales.py calls a sales route: vehicle's
    # directory ran in part, so it is not "not run"
    selection = bs.select(_repo(tmp_path), ["app/sales/api/offers.py"], _ROUTES)
    assert "tests/vehicle/test_vehicle_calls_sales.py" in selection.tests
    assert "tests/vehicle/test_vehicle.py" not in selection.tests
    assert selection.not_run == ["platform", "contact"]


# ---------------------------------------------------------------- this repository

@pytest.fixture(scope="module")
def routes():
    loader = importlib.machinery.SourceFileLoader("dev_check_for_selection", str(_REPO / "scripts" / "dev" / "check"))
    check = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(check)
    check.PY = sys.executable
    found = check.route_table()
    assert found and len(found) > 100
    return found


def test_on_this_repository_a_sales_change_leaves_lower_contexts_out(bs, routes):
    selection = bs.select(str(_REPO), ["app/sales/services/offer.py"], routes)
    assert not selection.full, selection.reason
    assert selection.changed == ["sales"] and {"finance", "reporting", "compliance"} <= set(selection.affected)
    assert "aftersales" not in selection.affected and "vehicle" not in selection.affected
    picked = set(selection.tests)
    assert any(p.startswith("tests/sales/") for p in picked) and any(p.startswith("tests/reporting/") for p in picked)
    assert "tests/test_frontend_knows_backend_refusals.py" in picked  # KAN-732's twin always runs
    assert {p for p in picked if p.startswith(("tests/architecture/", "tests/cross_context/"))} == {
        str(p.relative_to(_REPO)) for d in ("architecture", "cross_context")
        for p in (_REPO / "tests" / d).rglob("test_*.py")}
    assert len(picked) < selection.total
    # The reviewer's composition-root cases (KAN-997) run for a sales change.
    assert {"tests/platform/test_kan217_message_types.py", "tests/platform/test_kan221_impersonation_exclusions.py",
            "tests/platform/test_platform_ui_translations.py", "tests/platform/test_kan806_labour_rates_api.py",
            "tests/aftersales/test_kan813_stay.py"} <= picked


def test_on_this_repository_a_platform_or_core_change_runs_everything(bs, routes):
    assert bs.select(str(_REPO), ["app/platform/identity/services/x.py"], routes).full
    assert bs.select(str(_REPO), ["app/core/list_query.py"], routes).full
