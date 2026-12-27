"""KAN-914 (D-A-49, ADR-NEW-914-b): every write of a standard text is behind
`require_write("standard_texts")` — the Betriebs-Admin and platform staff.

The per-category delegation of FR-A-28 (KAN-199) is gone: no gate beside the
permission matrix decides who writes a text. Read from the running
application's routes, so a new write route is held to it the day it is added:
the row it guards by is the only thing that may let a request through.
"""

import json
from pathlib import Path

from fastapi.routing import APIRoute

from app.core.permissions import CAPABILITY_MATRIX, require_read, require_write
from app.main import app
from tests.route_walk import api_routes

_MATRIX = Path(__file__).resolve().parents[1] / "fixtures" / "permission_matrix.json"
_BASE = "/v1/dealerships/{dealership_id}/standard-text"
_WRITES = {"POST", "PUT", "PATCH", "DELETE"}
# A POST that writes nothing: the editor's preview with sample data (its question is a body).
_PREVIEW = "/v1/dealerships/{dealership_id}/standard-text-previews"


def _gate(call, factory) -> str | None:
    """The matrix row a dependency made by `factory` guards, or None for another dependency."""

    if getattr(call, "__qualname__", "") != factory("standard_texts").__qualname__:
        return None
    cells = dict(zip(call.__code__.co_freevars, (cell.cell_contents for cell in call.__closure__ or ()), strict=True))
    return cells.get("capability")


def _rows(route: APIRoute, factory) -> list[str]:
    return [row for dep in route.dependant.dependencies if (row := _gate(dep.call, factory)) is not None]


def _routes() -> list[tuple[str, APIRoute]]:
    return [(path, route) for path, route in api_routes(app.routes) if path.startswith(_BASE)]


def test_every_standard_text_write_is_behind_require_write():
    writes = [(path, r) for path, r in _routes() if r.methods & _WRITES and path != _PREVIEW]
    assert len(writes) == 3, [path for path, _ in writes]  # create, change, delete
    for path, route in writes:
        assert _rows(route, require_write) == ["standard_texts"], (path, route.methods)


def test_the_list_and_the_preview_are_behind_require_read():
    reads = [(path, r) for path, r in _routes() if path == _PREVIEW or "GET" in r.methods]
    assert len(reads) == 2, [path for path, _ in reads]
    for path, route in reads:
        assert _rows(route, require_read) == ["standard_texts"], path


def test_the_row_is_the_betriebs_admins_and_no_row_delegates_it():
    row = CAPABILITY_MATRIX["standard_texts"]
    assert (row.write_roles, row.manager_can_write) == (frozenset(), True)
    assert not [name for name in CAPABILITY_MATRIX if "delegation" in name]
    assert not [row["label"] for row in json.loads(_MATRIX.read_text())["rows"] if "delegation" in row["label"].lower()]
