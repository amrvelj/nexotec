"""KAN-1075: the per-test coverage that scripts/coverage_map.py turns into the check's test map.

Loaded only by the run that records the map (`pytest -p tests.coverage_map_plugin --cov=app
--cov=scripts --cov-context=test`, the nightly job on main, ADR-354). pytest-cov names each test's
lines `<nodeid>|setup`, `|run` and `|teardown`. A fixture wider than one test runs once, inside the
setup of whichever test asks for it first, yet every later test that uses it depends on what it
built - so its lines would be credited to that one test alone. This plugin labels them
`shared|<scope>|<path>` instead (`path` the module of the requesting test, or its package folder
for a package-scoped fixture). The map builder treats a session-wide one like import-time code: a
change there runs the whole suite; a module- or package-wide one runs every test under its path.

Teardown of a wide fixture is not relabelled: it runs after the last test that uses it, so no test
result depends on it.

The session check loads it too, to run a selection (scripts/dev/check's backend lane): with
NEXOTEC_TEST_SELECTION naming the plan scripts/coverage_map.py wrote, the tests the plan leaves out
are deselected - only tests the map knows; a test it does not know always runs.
"""

from __future__ import annotations

import json
import os

import pytest

SHARED = "shared"
SELECTION_ENV = "NEXOTEC_TEST_SELECTION"


def pytest_collection_modifyitems(config, items):
    path = os.environ.get(SELECTION_ENV)
    if not path:
        return
    with open(path, encoding="utf-8") as fh:
        skip = set(json.load(fh)["skip"])
    kept = [item for item in items if item.nodeid not in skip]
    if len(kept) != len(items):
        config.hook.pytest_deselected(items=[item for item in items if item.nodeid in skip])
        items[:] = kept


def shared_context(scope: str, nodeid: str) -> str:
    """The label for a `scope`-wide fixture first requested by the test `nodeid`."""
    module = nodeid.split("::", 1)[0]
    if scope == "session":
        return f"{SHARED}|session|"
    if scope == "package":
        return f"{SHARED}|package|{os.path.dirname(module)}"
    return f"{SHARED}|{scope}|{module}"  # module or class: the module's tests


@pytest.hookimpl(hookwrapper=True)
def pytest_fixture_setup(fixturedef, request):
    try:
        import coverage
    except ImportError:  # the plugin without coverage: nothing to label
        cov = None
    else:
        cov = coverage.Coverage.current()
    if cov is None or fixturedef.scope == "function":
        yield
        return
    node = getattr(request, "node", None)
    previous = cov.switch_context(shared_context(fixturedef.scope, getattr(node, "nodeid", "") or ""))
    try:
        yield
    finally:
        cov.switch_context(previous or "")
