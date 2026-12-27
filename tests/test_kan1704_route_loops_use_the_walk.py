"""KAN-1704: no test loops over an app's `routes` by hand.

Since FastAPI 0.141 `app.routes` holds only the top level (the docs routes, one
included-router entry per `include_router` and the app's own routes), so a guard that
iterates it sees no API route and passes whatever the routes are. KAN-241 gave such
guards `tests/route_walk.py::api_routes`; KAN-1704 found the last one that did not use
it. This guard refuses a loop or comprehension over `<anything>.routes`, and over
`list(…)`, `sorted(…)`, `tuple(…)`, `set(…)`, `filter(…)` or `iter(…)` of it, in every
Python file under `tests/` and `scripts/`.

The way out is `api_routes(app.routes)` (or `iter_route_contexts`, which also walks the
included routers) together with an assertion that the walk saw what it is about. A
walk of its own that asserts what it saw goes in `ALLOWED`, with its reason.

What it cannot see: `.routes` bound to a name first and that name looped over, a loop
inside a helper outside `tests/` and `scripts/`, or `getattr(app, "routes")`.
"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# path relative to the repository -> why its loop over `.routes` is sound
ALLOWED: dict[str, str] = {
    "tests/route_walk.py": "the walk itself: it descends into every included router",
}

_WRAPPERS = {"list", "sorted", "tuple", "set", "filter", "iter", "enumerate", "reversed"}


def _is_routes(node: ast.AST) -> bool:
    if isinstance(node, ast.Attribute) and node.attr == "routes":
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _WRAPPERS:
        return any(_is_routes(arg) for arg in node.args)
    return False


def route_loops(source: str) -> list[int]:
    """The line of every loop or comprehension that iterates `….routes` by hand."""

    lines: list[int] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.For | ast.AsyncFor) and _is_routes(node.iter):
            lines.append(node.lineno)
        elif isinstance(node, ast.comprehension) and _is_routes(node.iter):
            lines.append(node.iter.lineno)
    return sorted(lines)


def _files() -> list[Path]:
    return sorted(path for folder in ("tests", "scripts") for path in (ROOT / folder).rglob("*.py"))


def test_no_test_loops_over_app_routes_by_hand():
    found = []
    for path in _files():
        relative = path.relative_to(ROOT).as_posix()
        if relative in ALLOWED:
            continue
        found += [f"{relative}:{line}" for line in route_loops(path.read_text(encoding="utf-8"))]
    assert found == [], (
        "These loop over `.routes` by hand, which holds only the top level since FastAPI 0.141 — walk "
        f"`tests/route_walk.py::api_routes(app.routes)` and assert what the walk saw: {found}"
    )


def test_the_guard_sees_the_shapes_it_names():
    samples = {
        "comprehension": "paths = {(m, r.path) for r in app.routes for m in r.methods}\n",
        "for loop": "for route in app.routes:\n    pass\n",
        "wrapped": "for route in list(app.routes):\n    pass\n",
        "sorted": "names = [r.name for r in sorted(client.app.routes, key=str)]\n",
        "router": "paths = [r.path for r in router.routes]\n",
    }
    for name, source in samples.items():
        assert route_loops(source) == [1], name


def test_the_guard_lets_the_walk_through():
    sound = (
        "from tests.route_walk import api_routes\n"
        "paths = [p for p, r in api_routes(app.routes)]\n"
        "for path, route in api_routes(app.routes):\n    pass\n"
        "count = len(app.routes)\n"
    )
    assert route_loops(sound) == []


def test_every_allowed_file_exists():
    assert [path for path in ALLOWED if not (ROOT / path).is_file()] == []
