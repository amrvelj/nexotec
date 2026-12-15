"""Walk the response models of the API for private figures (KAN-872 PR-3, ADR-370).

`figure_fields(model)` yields every field reachable from a response model — nested models, lists,
unions — as `(dotted path, field name, the field's type, its PrivateFigure mark or None)`.
"""

from __future__ import annotations

import types
import typing
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from app.core.private_figures import PrivateFigure, private_figure_of


def _models_in(annotation: Any) -> Iterator[type[BaseModel]]:
    origin = typing.get_origin(annotation)
    if origin is typing.Annotated:
        yield from _models_in(typing.get_args(annotation)[0])
        return
    if origin is not None:
        for arg in typing.get_args(annotation):
            yield from _models_in(arg)
        return
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation


def carries_decimal(annotation: Any) -> bool:
    origin = typing.get_origin(annotation)
    if origin is typing.Annotated:
        return carries_decimal(typing.get_args(annotation)[0])
    if origin in (typing.Union, types.UnionType, list, tuple):
        return any(carries_decimal(a) for a in typing.get_args(annotation))
    return annotation is Decimal or (isinstance(annotation, type) and issubclass(annotation, Decimal))


def figure_fields(
    model: Any, prefix: str = "", seen: frozenset[type] = frozenset()
) -> Iterator[tuple[str, str, Any, PrivateFigure | None]]:
    for cls in _models_in(model):
        if cls in seen:
            continue
        for name, info in cls.model_fields.items():
            path = f"{prefix}{cls.__name__}.{name}"
            mark = private_figure_of(info.metadata)
            yield path, name, info.annotation, mark
            yield from figure_fields(info.annotation, f"{path}>", seen | {cls})
