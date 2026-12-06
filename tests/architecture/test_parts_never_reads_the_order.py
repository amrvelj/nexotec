"""KAN-963 (ADR-257, ADR-273, ADR-275; Aftersales build slice 2, section 10, decision 92): Parts
never reads the order, and nothing reaches it from the order but a call.

Aftersales calls `parts.public` to search, hold, release, order, book out and take back. Parts
keeps what a share is for as it was given — an opaque purpose reference and the order number —
and the car by the three-column pattern, refreshed from Vehicle's facts, which lie below Parts
(ADR-275 (3)). It never looks the order up. **Effects travel one way (ADR-273):** what changes
on the order reaches Parts by a call of the order; Parts consumes no Aftersales event, and the
composition root `app/worker.py` hands it none — the exception ADR-257 (3) made for the worker
is withdrawn.

`test_context_dependency_direction.py` already refuses an import up the layers, but it exempts
every context's `reconciliation.py` (ADR-107). **For this pair the exemption is closed:**
integrity between the two is checked from Aftersales' reconciliation, which reads down.

The scan reads every file under `app/parts` as Python (no import of the code under test) and
fails on:

- an import of `app.aftersales` in any form — `import app.aftersales…`, `from app.aftersales… import`,
  `from app import aftersales`, a relative `from ..aftersales import …` / `from .. import aftersales`,
  at any depth (an import inside a function counts), `reconciliation.py` included;
- a string that names an Aftersales table (raw SQL, `text("… FROM service_order …")`,
  `sa.table("service_order")`) — the table names are read from Aftersales' own mapped classes;
- a string that names something of Aftersales by its dotted name: an event
  (`aftersales.service_order_job.accepted`) or a setting (`aftersales.addition_limit_amount`).

Table names are matched whatever their case (Postgres folds an unquoted name). A module named in
a string — `importlib.import_module("app.aftersales.public")`, `import_module("app.aftersales")`,
`import_module(".aftersales", "app")` — is caught as a string that names the package.

**The worker** (`test_the_worker_hands_parts_no_aftersales_event`): of what `register_handlers`
registers on an event named `aftersales.…` (any case), no consumer is named `parts.…`, no handler
lives under `app.parts`, and no handler's module reaches `app.parts` — which is how a composition
module at the root (`app/<name>.py`) would carry an Aftersales event into Parts. The handler's
module is read after unwrapping `functools.partial` and `functools.wraps`, from the class of a
callable object; a handler whose module is not under `app` (a library callable, a class object)
is refused, since it cannot be told where it lives. «Reaches»: imports `app.parts` in any form,
names it in a string that is no docstring (`import_module("app.parts…")`), or imports a module
inside `app` that does — any context's or the root's, the parent packages on the way included
(importing a module runs their `__init__.py`), followed to any depth. So a lambda or closure
defined in `app/worker.py`, which imports Parts' consumers, is refused too; and a handler of a
context below Parts that imported a composition registry (`app.setting_registry` …) would be
refused, which the layers forbid anyway. Not seen there: a
handler of Aftersales itself (`app.aftersales.…`) that calls `parts.public` when it consumes its
own event — the order calling Parts is the ruled direction, and whether it does so from an
instruction row (ADR-273 (2)) is the reviewer's; a wrapper under `app` without `functools.wraps`
around a Parts handler (it reads as the wrapper's module), and a closure a handler factory made
around one (its free variables are not read); an import by a name built at run time, or through a
library outside `app`; `import app.x` followed by `app.parts.…` as an attribute chain; and an event
of Aftersales whose name does not start with `aftersales.` (rule 5 and ADR-202 name every event by
its context). What a handler carries is read too (`_handler_modules`): what a `functools.partial`
binds, the object behind a bound method, what a callable object or an object of a class inside
`app` holds in its attributes or `__slots__`, the items of containers among them — each counted
where it lives (a module by its name, a function or class by its module, an object by its
class's) when that lies inside `app`; a built-in bound method's object and a function's default
arguments count too (also behind a bound method or a `functools.wraps`
wrapper). Among what it does not read: a closure's free variables, a class's or a
module's own attributes, what a non-callable object of a class outside `app` (a
`SimpleNamespace`) holds.

This is a guard against a wiring mistake in the composition root, not a proof against every
construct Python allows: the lists above name the blind spots known when it was written, not
all there are, and the reviewer reads the worker's registrations beside it. Two refusals to know before they come:
a string naming `app.parts` in a module a handler's imports reach counts as a reach (one is in
`app/platform/identity/session_guard.py`, which only `app.main` imports today); and once
Aftersales calls `parts.public`, a root module registered on an Aftersales event that imports
`aftersales.public` reads as reaching Parts — the order calling Parts is the ruled direction, so
such a handler belongs to Aftersales itself.

Docstrings are prose and are not judged. Not seen (stated, not hidden): a name built at run
time; `import app` followed by `app.aftersales.…` as an attribute chain; a mapped class looked up
by its class name in a string (`registry["ServiceOrder"]`); and the bare prefix `"aftersales."`
with nothing after it. Each needs a second step that an import or a table name would show — and
the import-linter's layer contract refuses the import itself.
"""

from __future__ import annotations

import ast
import functools
import importlib.util
import inspect
import re
import types
from collections.abc import Callable, Iterable
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
_PARTS_ROOT = _REPO_ROOT / "app" / "parts"
# `aftersales.x` (an event, a setting, a module path) or `.aftersales` (the package itself, as
# `app.aftersales` or as a relative name handed to importlib). The module code `"aftersales"`
# alone is Parts' own to say.
_DOTTED_NAME = re.compile(r"\baftersales\.[a-z_]|\.aftersales\b", re.IGNORECASE)


def _aftersales_tables() -> frozenset[str]:
    import app.model_registry  # noqa: F401 — maps every context's models
    from app.db import Base

    return frozenset(
        mapper.local_table.name
        for mapper in Base.registry.mappers
        if mapper.class_.__module__.startswith("app.aftersales.")
    )


def _docstrings(tree: ast.AST) -> set[int]:
    return {
        id(node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
    }


def _imports_aftersales(node: ast.AST, *, package: tuple[str, ...]) -> bool:
    """`package` is the dotted package the module lives in (`("app", "parts", "services")`)."""

    if isinstance(node, ast.Import):
        return any(alias.name == "app.aftersales" or alias.name.startswith("app.aftersales.") for alias in node.names)
    if not isinstance(node, ast.ImportFrom):
        return False
    if node.level:
        base = package[: len(package) - (node.level - 1)]
        module = (*base, *(node.module.split(".") if node.module else ()))
    else:
        module = tuple((node.module or "").split("."))
    if module[:2] == ("app", "aftersales"):
        return True
    return module == ("app",) and any(alias.name == "aftersales" for alias in node.names)


def offences(sources: dict[str, str], *, tables: frozenset[str]) -> list[str]:
    """Every place in `sources` ({path relative to the repository: source}) where Parts reads the order."""

    table_names = (
        re.compile(r"\b(" + "|".join(sorted(map(re.escape, tables))) + r")\b", re.IGNORECASE) if tables else None
    )
    found: list[tuple[str, int, int, str]] = []
    for name, source in sorted(sources.items()):
        tree = ast.parse(source, filename=name)
        package = tuple(Path(name).with_suffix("").parts[:-1])
        prose = _docstrings(tree)
        for node in ast.walk(tree):
            line = getattr(node, "lineno", 0)
            what = None
            if _imports_aftersales(node, package=package):
                what = "imports app.aftersales"
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose:
                if _DOTTED_NAME.search(node.value):
                    what = f"names something of Aftersales ({node.value!r})"
                elif table_names is not None and (match := table_names.search(node.value)):
                    what = f"names the Aftersales table {match.group(1).lower()!r}"
            if what is not None:
                found.append((name, line, len(found), f"{name}:{line}: {what}"))
    # In reading order: file, then line.
    return [message for _name, _line, _order, message in sorted(found)]


def _parts_sources() -> dict[str, str]:
    return {
        str(path.relative_to(_REPO_ROOT)): path.read_text(encoding="utf-8")
        for path in sorted(_PARTS_ROOT.rglob("*.py"))
        if "__pycache__" not in path.parts
    }


def test_nothing_under_app_parts_reads_the_order():
    tables = _aftersales_tables()
    assert "service_order" in tables and len(tables) >= 5, f"Aftersales' tables were not found: {sorted(tables)}"
    sources = _parts_sources()
    assert "app/parts/ownership.py" in sources, "the scan saw no file of app/parts"

    found = offences(sources, tables=tables)

    assert not found, (
        "Parts never reads the order (ADR-257, decision 92): keep what the caller gave "
        "(purpose reference, order number; the car by the three-column pattern, ADR-275). What "
        "changes on the order reaches Parts by a call of the order, never by an Aftersales event "
        "(ADR-273).\n" + "\n".join(found)
    )


# --- the worker hands Parts no Aftersales event (ADR-273 (1)) -----------------------


_NAMES_PARTS = re.compile(r"\bapp\.parts\b")


def _imported(node: ast.AST, package: tuple[str, ...]) -> list[tuple[str, ...]]:
    """The dotted modules an import statement names (for `from x import a, b` also `x.a`, `x.b`)."""

    if isinstance(node, ast.Import):
        return [tuple(alias.name.split(".")) for alias in node.names]
    if not isinstance(node, ast.ImportFrom):
        return []
    if node.level:
        base = package[: len(package) - (node.level - 1)]
        module = (*base, *(node.module.split(".") if node.module else ()))
    else:
        module = tuple((node.module or "").split("."))
    return [module, *((*module, alias.name) for alias in node.names)]


def _origin(name: str) -> str | None:
    """The file of a module, found without importing it (its parent packages are imported)."""

    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return None
    if spec is None or spec.origin is None or not spec.origin.endswith(".py"):
        return None
    return spec.origin


def _imports_parts(module_name: str, *, _seen: set[str] | None = None) -> bool:
    """Whether the module reaches `app.parts`: imports it in any form, at any depth of its code;
    names it in a string that is no docstring; or imports — directly or through any chain of
    modules inside `app`, any context's or the root's — a module that does. A module's parent
    packages are on the chain too: importing a module runs their `__init__.py`."""

    # One visited set for the whole search: reachability needs each module read once, and
    # whether an import is followed depends on the import alone, never on the path.
    seen = _seen if _seen is not None else set()
    seen.add(module_name)
    origin = _origin(module_name)
    if origin is None:
        return False
    parts = module_name.split(".")
    package = tuple(parts) if origin.endswith("__init__.py") else tuple(parts[:-1])
    tree = ast.parse(Path(origin).read_text(encoding="utf-8"), filename=origin)
    prose = _docstrings(tree)
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in prose
            and _NAMES_PARTS.search(node.value)
        ):
            return True
        for module in _imported(node, package):
            if module[:2] == ("app", "parts"):
                return True
            if len(module) < 2 or module[0] != "app":
                continue
            # The module named and every package above it inside `app` (`from x import name`
            # also names `x.name`, which may be a module or only a name — `_origin` tells).
            for depth in range(2, len(module) + 1):
                name = ".".join(module[:depth])
                if name not in seen and _origin(name) is not None and _imports_parts(name, _seen=seen):
                    return True
    return False


def _handler_module(handler: object) -> str:
    """Where a registered handler lives: unwrapped from `functools.partial` and from
    `functools.wraps`; a callable object by its class."""

    while isinstance(handler, functools.partial):
        handler = handler.func
    handler = inspect.unwrap(handler) if callable(handler) else handler
    if inspect.isfunction(handler) or inspect.ismethod(handler) or inspect.isbuiltin(handler):
        return getattr(handler, "__module__", None) or ""
    return type(handler).__module__


def _carried(value: object, _seen: set[int] | None = None) -> list[object]:
    """What a value holds that could reach Parts: itself, or the items of a tuple, list, set or
    dict (its values), nested; a container seen once is not opened again."""

    seen = _seen if _seen is not None else set()
    if not isinstance(value, dict | tuple | list | set | frozenset):
        return [value]
    if id(value) in seen:
        return []
    seen.add(id(value))
    items = list(value.values()) if isinstance(value, dict) else list(value)
    return [held for item in items for held in _carried(item, seen)]


def _in_app(module: str) -> bool:
    return module == "app" or module.startswith("app.")


def _home(value: object) -> str:
    """Where a carried value lives: a module by its name, a function or class by its module,
    any other object by its class's."""

    if isinstance(value, types.ModuleType):
        return value.__name__
    if isinstance(value, type):
        return value.__module__
    return _handler_module(value)


def _slots(owner: object) -> list[object]:
    """The values of an object's `__slots__`, declared on its class or any base."""

    names: list[str] = []
    for cls in type(owner).__mro__:
        declared = cls.__dict__.get("__slots__", ())
        for name in [declared] if isinstance(declared, str) else declared:
            # A private slot is stored under its mangled name.
            private = name.startswith("__") and not name.endswith("__") and cls.__name__.strip("_") != ""
            names.append(f"_{cls.__name__.lstrip('_')}{name}" if private else name)
    return [getattr(owner, name) for name in names if hasattr(owner, name)]


def _handler_modules(handler: object) -> list[str]:
    """Where a handler lives, and where what it carries lives inside `app`.

    Carried: what a `functools.partial` binds (positional and keyword), the object behind a
    bound method (a built-in one's too), a function's default arguments (a bound method's and a
    wrapped function's too), what a callable
    object — or any object whose class lives inside `app` — holds in its attributes and
    `__slots__` (its class's and its bases', private ones by their mangled name), and the items
    of a tuple, list, set or dict among those, nested. Each counts where it lives (`_home`: a
    module by its name, a function or class by its module, any other object by its class's)
    when that lies inside `app`. Among what is not read: a closure's free variables, a class's
    or a module's own attributes, what a non-callable object of a class outside `app` holds."""

    found: list[str] = [_handler_module(handler)]
    todo: list[object] = [handler]
    done: set[int] = set()
    while todo:
        item = todo.pop()
        if id(item) in done:
            continue
        done.add(id(item))
        if item is not handler and _in_app(home := _home(item)):
            found.append(home)
        if isinstance(item, type | types.ModuleType):
            continue
        held: list[object] = []
        while isinstance(item, functools.partial):
            held.extend((*item.args, *item.keywords.values()))
            item = item.func
        continue_with: object | None
        if inspect.ismethod(item):
            # The object behind the method is carried: counted where its class lives, walked
            # below when it is pushed; so is the function, for its defaults.
            held.extend((item.__self__, item.__func__))
            continue_with = None
        elif inspect.isbuiltin(item):
            # A built-in bound method (`{…}.get`, `[…].copy`) carries its object too.
            behind = getattr(item, "__self__", None)
            if behind is not None and not isinstance(behind, types.ModuleType):
                held.append(behind)
            continue_with = None
        elif inspect.isfunction(item):
            # A function's default arguments are carried, and the function a `functools.wraps`
            # wrapper wraps; its closure is not read.
            held.extend((*(item.__defaults__ or ()), *(item.__kwdefaults__ or {}).values()))
            if (wrapped := getattr(item, "__wrapped__", None)) is not None:
                held.append(wrapped)
            continue_with = None
        else:
            continue_with = item
        if continue_with is not None and (callable(continue_with) or _in_app(type(continue_with).__module__)):
            held.extend(vars(continue_with).values() if hasattr(continue_with, "__dict__") else ())
            held.extend(_slots(continue_with))
        todo.extend(value for each in held for value in _carried(each))
    return found


def handed_to_parts(
    registrations: Iterable[tuple[str, str, str]], *, imports_parts: Callable[[str], bool]
) -> list[str]:
    """Every registration (event type, consumer name, the handler's module) that carries an
    Aftersales event into Parts."""

    found: list[str] = []
    for event_type, consumer_name, module in registrations:
        if not event_type.lower().startswith("aftersales."):
            continue
        if consumer_name.lower().startswith("parts."):
            found.append(f"{event_type} → {consumer_name}: a consumer of Parts")
        elif module == "app.parts" or module.startswith("app.parts."):
            found.append(f"{event_type} → {consumer_name}: its handler, or what it carries, lives in {module}")
        elif module != "app" and not module.startswith("app."):
            found.append(f"{event_type} → {consumer_name}: where its handler lives cannot be told ({module or 'no module'})")
        elif not module.startswith("app.aftersales.") and imports_parts(module):
            found.append(f"{event_type} → {consumer_name}: its handler's module {module} imports app.parts")
    return found


def test_the_worker_hands_parts_no_aftersales_event():
    from app.core.consumer import Handler
    from app.core.outbox_transport import InProcessTransport
    from app.worker import register_handlers

    class _Recording(InProcessTransport):
        def __init__(self) -> None:
            super().__init__(session_factory=None)  # type: ignore[arg-type]
            self.registrations: list[tuple[str, str, str]] = []

        def register(self, event_type: str, *, consumer_name: str, handler: Handler) -> None:
            super().register(event_type, consumer_name=consumer_name, handler=handler)
            for module in _handler_modules(handler):
                self.registrations.append((event_type, consumer_name, module))

    transport = _Recording()
    register_handlers(transport)
    registrations = transport.registrations
    # The scan saw the worker: Parts' own consumers are registered, on events from below.
    assert any(consumer.startswith("parts.") for _event, consumer, _module in registrations)

    found = handed_to_parts(registrations, imports_parts=_imports_parts)

    assert not found, (
        "Parts consumes no Aftersales event (ADR-273 (1)): what changes on the order reaches Parts "
        "by a call of the order through parts.public.\n" + "\n".join(found)
    )


def test_the_worker_rule_refuses_every_way_an_aftersales_event_reaches_parts():
    composed = {"app.parts_order_changes"}

    found = handed_to_parts(
        [
            ("aftersales.service_order_job.accepted", "parts.job_accepted", "app.parts.consumers"),
            ("aftersales.service_order.cancelled", "shelf.order_cancelled", "app.parts.consumers"),
            ("Aftersales.service_order_position.removed", "order_changes.release", "app.parts_order_changes"),
            # Let through: Aftersales' own consumer, Planning's (the event is handed in, ADR-242),
            # and Parts' consumers of facts from below.
            ("aftersales.service_order.vehicle_identified", "aftersales.own", "app.aftersales.consumers"),
            ("aftersales.service_order.vehicle_identified", "planning.order_vehicle", "app.planning.consumers"),
            ("contact.merged", "parts.contact_merged", "app.parts.consumers"),
            ("platform.module_entitlement.granted", "parts.starting_units", "app.parts.consumers"),
        ],
        imports_parts=lambda module: module in composed,
    )

    assert found == [
        "aftersales.service_order_job.accepted → parts.job_accepted: a consumer of Parts",
        "aftersales.service_order.cancelled → shelf.order_cancelled: its handler, or what it carries, lives in app.parts.consumers",
        (
            "Aftersales.service_order_position.removed → order_changes.release: its handler's module "
            "app.parts_order_changes imports app.parts"
        ),
    ]


def test_the_import_reader_sees_an_import_of_parts_and_none_where_there_is_none():
    assert _imports_parts("app.worker")  # the composition root registers Parts' consumers
    assert not _imports_parts("app.planning.consumers")


# --- the scan on the shapes it must judge ------------------------------------------


def test_the_scan_refuses_every_form_of_reading_the_order():
    tables = frozenset({"service_order", "service_order_position"})
    found = offences(
        {
            "app/parts/services/holds.py": (
                '"""A docstring may speak of the service_order and of aftersales.public freely."""\n'
                "import app.aftersales.public\n"
                "from app.aftersales.public import order_label\n"
                "from app import aftersales\n"
                "from ...aftersales import public\n"
                "from ... import aftersales as a\n"
                "def f(db):\n"
                "    from app.aftersales.services import positions\n"
                "    db.execute(text('SELECT id FROM service_order_position WHERE x'))\n"
                "    db.execute(text('SELECT 1 FROM SERVICE_ORDER'))\n"
                "    importlib.import_module('app.aftersales.public')\n"
                "    importlib.import_module('app.aftersales')\n"
                "    importlib.import_module('.aftersales', 'app')\n"
            ),
            "app/parts/reconciliation.py": "from app.aftersales.models.service_order import ServiceOrder\n",
            "app/parts/consumers.py": "JOB_ACCEPTED = 'aftersales.service_order_job.accepted'\n",
            "app/parts/services/limit.py": "KEY = 'aftersales.addition_limit_amount'\n",
        },
        tables=tables,
    )

    assert found == [
        "app/parts/consumers.py:1: names something of Aftersales ('aftersales.service_order_job.accepted')",
        "app/parts/reconciliation.py:1: imports app.aftersales",
        "app/parts/services/holds.py:2: imports app.aftersales",
        "app/parts/services/holds.py:3: imports app.aftersales",
        "app/parts/services/holds.py:4: imports app.aftersales",
        "app/parts/services/holds.py:5: imports app.aftersales",
        "app/parts/services/holds.py:6: imports app.aftersales",
        "app/parts/services/holds.py:8: imports app.aftersales",
        "app/parts/services/holds.py:9: names the Aftersales table 'service_order_position'",
        "app/parts/services/holds.py:10: names the Aftersales table 'service_order'",
        "app/parts/services/holds.py:11: names something of Aftersales ('app.aftersales.public')",
        "app/parts/services/holds.py:12: names something of Aftersales ('app.aftersales')",
        "app/parts/services/holds.py:13: names something of Aftersales ('.aftersales')",
        "app/parts/services/limit.py:1: names something of Aftersales ('aftersales.addition_limit_amount')",
    ]


def test_the_scan_lets_parts_own_words_and_what_it_was_given_through():
    """Parts' own names, the module code and a purpose kept as given are not a read."""

    found = offences(
        {
            "app/parts/models/hold.py": (
                "from app.parts.models.article import Article\n"
                "from . import article\n"
                "from ..services import units\n"
                "MODULE = 'aftersales'\n"
                "purpose_number = 'the order number, as given'\n"
                "TABLE = 'parts_hold'\n"
            ),
        },
        tables=frozenset({"service_order"}),
    )

    assert found == []


def test_the_handler_is_read_through_its_wrappers():
    from app.parts.consumers import handle_contact_merged_message

    @functools.wraps(handle_contact_merged_message)
    def wrapped(*args, **kwargs):
        return handle_contact_merged_message(*args, **kwargs)

    class Handler:
        def __call__(self, db, message):
            return None

    assert _handler_module(functools.partial(handle_contact_merged_message)) == "app.parts.consumers"
    assert _handler_module(functools.partial(functools.partial(handle_contact_merged_message))) == "app.parts.consumers"
    assert _handler_module(wrapped) == "app.parts.consumers"
    assert _handler_module(Handler()) == __name__
    assert _handler_module(lambda db, message: None) == __name__


def test_a_handler_whose_home_cannot_be_told_is_refused_on_an_aftersales_event():
    found = handed_to_parts(
        [
            ("aftersales.service_order.cancelled", "order_changes.release", "functools"),
            ("aftersales.service_order.cancelled", "order_changes.close", ""),
            ("platform.dealership.updated", "anything", "functools"),
        ],
        imports_parts=lambda module: False,
    )

    assert found == [
        "aftersales.service_order.cancelled → order_changes.release: where its handler lives cannot be told (functools)",
        "aftersales.service_order.cancelled → order_changes.close: where its handler lives cannot be told (no module)",
    ]


def test_the_import_reader_follows_root_modules_and_strings(tmp_path, monkeypatch):
    """A module at `app`'s root that reaches Parts through another root module, or by a string
    handed to importlib, reaches it."""

    import app

    root = tmp_path / "app"
    root.mkdir()
    (root / "kan963_probe_far.py").write_text("import importlib\nimportlib.import_module('app.parts.consumers')\n")
    (root / "kan963_probe_near.py").write_text("from app import kan963_probe_far\n")
    (root / "kan963_probe_none.py").write_text("from app.core import errors\n")
    monkeypatch.setattr(app, "__path__", [*app.__path__, str(root)])

    assert _imports_parts("app.kan963_probe_far")
    assert _imports_parts("app.kan963_probe_near")
    assert not _imports_parts("app.kan963_probe_none")


def test_the_import_reader_follows_every_import_inside_app_and_skips_docstrings(tmp_path, monkeypatch):
    """A handler reaches Parts through its own context's services, through another context's
    `public` (a context ranked above Parts may import `parts.public`), through a module at the
    root, or through a package's `__init__.py` on the way. A docstring that speaks of
    `app.parts` reaches nothing."""

    import sys

    import app

    root = tmp_path / "app"

    def write(path: str, text: str) -> None:
        file = root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    write("kan963_low/__init__.py", "")
    write("kan963_low/services/__init__.py", "")
    write("kan963_low/services/lines.py", "from app.parts import public\n")
    write("kan963_low/public.py", "from app.kan963_low.services.lines import public\n")
    write("kan963_low/consumers.py", "from app.kan963_low.services.lines import public\n")
    write("kan963_low/relative.py", "from .services import lines\n")
    write("kan963_up/__init__.py", "")
    write("kan963_up/consumers.py", "from app.kan963_low.public import public\n")
    write("kan963_bridge.py", "from app.kan963_low import public\n")
    write("kan963_pkg/__init__.py", "")
    write("kan963_pkg/services/__init__.py", "from . import wiring\n")
    write("kan963_pkg/services/wiring.py", "from app.parts import public as _parts\n")
    write("kan963_pkg/services/plain.py", "VALUE = 1\n")
    write("kan963_pkg/consumers.py", "from app.kan963_pkg.services.plain import VALUE\n")
    write("kan963_deep/__init__.py", "from app.parts import public\n")
    write("kan963_deep/a/__init__.py", "")
    write("kan963_deep/a/b.py", "VALUE = 1\n")
    write("kan963_deep_consumers.py", "from app.kan963_deep.a.b import VALUE\n")
    write("kan963_quiet/__init__.py", "")
    write("kan963_quiet/consumers.py", '"""Parts refreshes its labels from these facts (app.parts)."""\nfrom app.core import errors\n')
    monkeypatch.setattr(app, "__path__", [*app.__path__, str(root)])
    try:
        assert _imports_parts("app.kan963_low.consumers")  # its own context's services
        assert _imports_parts("app.kan963_low.relative")  # the same, by a relative import
        assert _imports_parts("app.kan963_up.consumers")  # another context's public
        assert _imports_parts("app.kan963_bridge")  # a root module through a context
        assert _imports_parts("app.kan963_pkg.consumers")  # a package's __init__ on the way
        assert _imports_parts("app.kan963_deep_consumers")  # one two levels up
        assert not _imports_parts("app.kan963_quiet.consumers")  # a docstring is prose
    finally:
        # `find_spec` imported the probe packages: they leave with the test.
        for name in [name for name in sys.modules if name.startswith("app.kan963_")]:
            del sys.modules[name]


def test_a_packages_own_relative_import_resolves_inside_the_package(tmp_path, monkeypatch):
    import sys

    import app

    package = tmp_path / "app" / "kan963_init"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("from .wiring import public\n", encoding="utf-8")
    (package / "wiring.py").write_text("from app.parts import public\n", encoding="utf-8")
    monkeypatch.setattr(app, "__path__", [*app.__path__, str(tmp_path / "app")])
    try:
        assert _imports_parts("app.kan963_init")
    finally:
        for name in [name for name in sys.modules if name.startswith("app.kan963_")]:
            del sys.modules[name]


def test_a_parts_callable_bound_into_another_handler_is_read_too():
    from app.parts.consumers import handle_contact_merged_message
    from app.planning import consumers as planning_consumers

    planner = next(
        value
        for name, value in vars(planning_consumers).items()
        if name.startswith("handle_") and callable(value) and value.__module__ == planning_consumers.__name__
    )

    class Bridge:
        def __init__(self) -> None:
            self.after = handle_contact_merged_message

        def __call__(self, db, message):
            return None

    class Hooks:
        __slots__ = ("hooks",)

        def __init__(self) -> None:
            self.hooks = {"after": [handle_contact_merged_message]}

        def __call__(self, db, message):
            return None

    class Clean:
        def __init__(self) -> None:
            self.then = planner
            self.clock = __import__("datetime").datetime.now

        def __call__(self, db, message):
            return None

    bound = functools.partial(planner, on_change=handle_contact_merged_message)
    assert "app.parts.consumers" in _handler_modules(bound)
    assert "app.parts.consumers" in _handler_modules(functools.partial(planner, handle_contact_merged_message))
    assert "app.parts.consumers" in _handler_modules(Bridge())
    assert "app.parts.consumers" in _handler_modules(Bridge().__call__)
    assert "app.parts.consumers" in _handler_modules(functools.partial(planner, hooks=(handle_contact_merged_message,)))
    assert "app.parts.consumers" in _handler_modules(Hooks())
    # A callable object carrying only a lower context's handler and a clock reads clean.
    assert _handler_modules(Clean()) == [__name__, planning_consumers.__name__]
    # A Parts class handed in (calling it runs Parts), a Parts object that is not callable, and
    # a Parts callable inside a holder whose class lives inside `app`.
    from app.parts.services import data_export as parts_export
    from app.parts.services.articles import SupplierNumber

    parts_class = next(
        value for value in vars(parts_export).values() if isinstance(value, type) and value.__module__ == parts_export.__name__
    )
    assert parts_export.__name__ in _handler_modules(functools.partial(planner, exporter=parts_class))
    assert "app.parts.services.articles" in _handler_modules(functools.partial(planner, SupplierNumber(None, "N-1")))
    holder = type("Holder", (), {"__module__": "app.planning.kan963_probe"})()
    holder.after = handle_contact_merged_message
    assert "app.parts.consumers" in _handler_modules(functools.partial(planner, holder))
    # A Parts module handed in; the object behind a bound method whose method is inherited from
    # a base outside Parts; a callable object of a class outside `app` holding a Parts function;
    # a slot declared on a base class, and a single slot named by a string.
    from app.parts import public as parts_public

    assert "app.parts.public" in _handler_modules(functools.partial(planner, parts=parts_public))

    class Base:
        def run(self, db, message):
            return None

    parts_object = type("PartsService", (Base,), {"__module__": "app.parts.kan963_probe"})()
    assert "app.parts.kan963_probe" in _handler_modules(parts_object.run)
    assert "app.parts.kan963_probe" in _handler_modules(functools.partial(planner, parts_object.run))

    class Outside:
        def __init__(self) -> None:
            self.after = handle_contact_merged_message

        def __call__(self):
            return None

    assert "app.parts.consumers" in _handler_modules(functools.partial(planner, Outside()))

    class SlotBase:
        __slots__ = "hook"  # noqa: PLC0205 — a single slot named by a string is what is read here

    class SlotChild(SlotBase):
        __slots__ = ()

        def __call__(self, db, message):
            return None

    slotted = SlotChild()
    slotted.hook = handle_contact_merged_message
    assert "app.parts.consumers" in _handler_modules(slotted)

    # A built-in bound method's object, a private slot, a function's default argument.
    assert "app.parts.consumers" in _handler_modules(
        functools.partial(planner, resolve={"after": handle_contact_merged_message}.get)
    )
    assert "app.parts.consumers" in _handler_modules(functools.partial(planner, [handle_contact_merged_message].copy))

    class Private:
        __slots__ = ("__hook",)

        def __init__(self) -> None:
            self.__hook = handle_contact_merged_message

        def __call__(self, db, message):
            return None

    assert "app.parts.consumers" in _handler_modules(Private())

    def with_default(db, message, after=handle_contact_merged_message):
        return None

    assert "app.parts.consumers" in _handler_modules(functools.partial(planner, with_default))

    class Service:
        def handle(self, db, message, after=handle_contact_merged_message):
            return None

    assert "app.parts.consumers" in _handler_modules(Service().handle)
    assert "app.parts.consumers" in _handler_modules(functools.partial(planner, Service().handle))

    @functools.wraps(with_default)
    def wrapping(*args, **kwargs):
        return with_default(*args, **kwargs)

    assert "app.parts.consumers" in _handler_modules(functools.partial(planner, wrapping))

    looping: list[object] = []
    looping.extend([looping] * 10)
    looping.append(handle_contact_merged_message)
    assert "app.parts.consumers" in _handler_modules(functools.partial(planner, looping))
    assert _handler_modules(planner) == [planning_consumers.__name__]
    assert handed_to_parts(
        [("aftersales.service_order.cancelled", "planning.release", module) for module in _handler_modules(bound)],
        imports_parts=lambda module: False,
    ) == ["aftersales.service_order.cancelled → planning.release: its handler, or what it carries, lives in app.parts.consumers"]
