"""«Ohne Preise»: the private figures a role reading a module without prices never receives
(KAN-872 PR-3; ADR-348, ADR-370; the Dealer Administration PRD, «Read access per role»).

A private figure — purchase price, cost, margin, commission, discount granted, a valuation —
is marked once, in its response schema, with the modules it belongs to; it is hidden only from
a reader who has every one of them «ohne Preise» or closed (the looser setting decides):

    purchase_price: Annotated[Decimal | None, PrivateFigure("stock")]

The mark adds a serializer to the field. While a request is answered for a principal who reads
none of those modules with prices, the field is serialised as `null` — the
key stays, never a hidden column. The set of such modules is put on the request's context by the
module read gate (`app.core.permissions.require_module_read`), the one place every route of a
module passes; outside a request (a document, an event, a stored copy) nothing is set and the
figure is serialised as it is. A marked field is always nullable, so the contract says what can
arrive (`tests/platform/test_kan872_private_figures.py` holds both, and that every figure-like
field reachable from a route is marked or declared public).

Written as if it were an external package: it imports nothing from a bounded context and knows
the modules only by their names.
"""

from __future__ import annotations

import contextlib
import contextvars
import dataclasses
import types
import typing
from collections.abc import Iterable, Iterator
from typing import Any

from pydantic import GetCoreSchemaHandler
from pydantic_core import core_schema

# The modules whose private figures this request withholds; None outside a gated request.
_WITHHELD: contextvars.ContextVar[frozenset[str] | None] = contextvars.ContextVar(
    "nexotec.withheld_figure_modules", default=None
)


def withhold_figures_of(modules: Iterable[str]) -> None:
    """Called by the module read gate, in the request's own context (an async dependency, so the
    response's serialisation, which runs in the same task, sees it)."""

    _WITHHELD.set(frozenset(str(getattr(m, "value", m)) for m in modules))


def withheld_modules() -> frozenset[str] | None:
    return _WITHHELD.get()


def reset_withheld(token: contextvars.Token[frozenset[str] | None]) -> None:
    _WITHHELD.reset(token)


def withholding(modules: Iterable[str]) -> contextvars.Token[frozenset[str] | None]:
    """Set the withheld modules and return the token to reset them (tests, and code that answers
    outside FastAPI's response flow)."""

    return _WITHHELD.set(frozenset(str(getattr(m, "value", m)) for m in modules))


@contextlib.contextmanager
def full_figures() -> Iterator[None]:
    """Serialise every figure as it is, whoever the request is for — for a copy that is stored
    (an idempotent call's kept answer), never for an answer the reader receives."""

    token = _WITHHELD.set(None)
    try:
        yield
    finally:
        _WITHHELD.reset(token)


def _is_optional(source: Any) -> bool:
    origin = typing.get_origin(source)
    if origin is typing.Annotated:
        return _is_optional(typing.get_args(source)[0])
    if origin in (typing.Union, types.UnionType):
        return type(None) in typing.get_args(source)
    return source is None or source is type(None)


@dataclasses.dataclass(frozen=True)
class PrivateFigure:
    """The mark: the module names (`ReadModule` values) the figure belongs to; it is hidden while
    every one of them is withheld."""

    modules: frozenset[str]

    def __init__(self, *modules: str) -> None:
        if not modules:
            raise ValueError("A private figure names at least one module.")
        object.__setattr__(self, "modules", frozenset(str(getattr(m, "value", m)) for m in modules))

    def hidden(self) -> bool:
        """Withheld only when every module the mark names is withheld: the looser setting decides
        (Anto, 24.12.2026) — a figure the reader sees with prices in one of its modules is shown
        everywhere it appears."""

        withheld = _WITHHELD.get()
        return withheld is not None and self.modules <= withheld

    def __get_pydantic_core_schema__(self, source: Any, handler: GetCoreSchemaHandler) -> core_schema.CoreSchema:
        if not _is_optional(source):
            raise TypeError(f"A private figure must be nullable (it is sent as null): {source!r}")
        schema = handler(source)

        def serialize(value: Any, nxt: core_schema.SerializerFunctionWrapHandler) -> Any:
            if value is None or self.hidden():
                return None
            return nxt(value)

        inner = dict(schema)
        schema = dict(schema)
        schema["serialization"] = core_schema.wrap_serializer_function_ser_schema(
            serialize, schema=inner, when_used="always"
        )
        # The contract (OpenAPI, schema.d.ts) keeps the field's own type: a nullable decimal stays
        # a nullable decimal (the serializer alone would make it «any»).
        schema.setdefault("metadata", {})
        schema["metadata"] = {**schema["metadata"], "nexotec_private_figure_inner": inner}
        return typing.cast(core_schema.CoreSchema, schema)

    def __get_pydantic_json_schema__(self, schema: core_schema.CoreSchema, handler: Any) -> Any:
        inner = schema.get("metadata", {}).get("nexotec_private_figure_inner")
        return handler(inner if inner is not None else schema)


@dataclasses.dataclass(frozen=True)
class PrivateFigureKeys:
    """The mark of an untyped JSON block (`dict[str, Any]`, a frozen snapshot, a version's pricing):
    which of its keys are private figures, and of which modules. Those keys are serialised as
    `null` exactly as a `PrivateFigure` field is; the other keys and the block's shape stay."""

    keys: types.MappingProxyType[str, PrivateFigure]

    def __init__(self, keys: dict[str, PrivateFigure]) -> None:
        if not keys:
            raise ValueError("A keyed mark names at least one key.")
        object.__setattr__(self, "keys", types.MappingProxyType(dict(keys)))

    def __get_pydantic_core_schema__(self, source: Any, handler: GetCoreSchemaHandler) -> core_schema.CoreSchema:
        schema = handler(source)

        def serialize(value: Any, nxt: core_schema.SerializerFunctionWrapHandler) -> Any:
            out = nxt(value)
            if not isinstance(out, dict):
                return out
            hidden = [key for key, mark in self.keys.items() if key in out and mark.hidden()]
            if not hidden:
                return out
            return {key: (None if key in hidden else item) for key, item in out.items()}

        inner = dict(schema)
        schema = dict(schema)
        schema["serialization"] = core_schema.wrap_serializer_function_ser_schema(
            serialize, schema=inner, when_used="always"
        )
        schema["metadata"] = {**schema.get("metadata", {}), "nexotec_private_figure_inner": inner}
        return typing.cast(core_schema.CoreSchema, schema)

    def __get_pydantic_json_schema__(self, schema: core_schema.CoreSchema, handler: Any) -> Any:
        inner = schema.get("metadata", {}).get("nexotec_private_figure_inner")
        return handler(inner if inner is not None else schema)


def private_keys_of(metadata: Iterable[Any]) -> PrivateFigureKeys | None:
    for item in metadata:
        if isinstance(item, PrivateFigureKeys):
            return item
    return None


def private_figure_of(metadata: Iterable[Any]) -> PrivateFigure | None:
    """The mark among a field's metadata, if any — for the walk of the response schemas."""

    for item in metadata:
        if isinstance(item, PrivateFigure):
            return item
    return None
