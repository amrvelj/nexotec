"""The money search of check 25 (KAN-814) and KAN-869: a response model is searched field by
field, nested models too, for anything that names or holds money.

A field whose name holds a money word (`unit_price`, `line_net`, `vat_rate`) is found, and so is
every `Decimal` that is not one of the times a technician reads. The search over-finds on purpose:
a field it finds that is no money is listed, with its reason, by the guard that walks it."""

from __future__ import annotations

import typing

from pydantic import BaseModel

MONEY_WORDS = ("price", "amount", "net", "gross", "vat", "rate", "total", "cost", "rounding", "chf", "money")

# The Decimals a technician reads, each a time (never money); `days`: of an absence (KAN-1873).
TIME_FIELDS = {"days", "quantity", "work_units_per_hour", "hours", "clocked_minutes", "counted_minutes"}


def models_in(annotation: typing.Any) -> typing.Iterator[type[BaseModel]]:
    """Every pydantic model an annotation names (`list[X]`, `X | None`, `Page[X]` …)."""

    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation
        return
    for argument in typing.get_args(annotation):
        yield from models_in(argument)


def money_fields(model: type[BaseModel], seen: set[type] | None = None, path: str = "") -> list[str]:
    """`Outer.field → Inner.price` for each field of the model, nested ones too, that looks like money."""

    seen = seen if seen is not None else set()
    if model in seen:
        return []
    seen.add(model)
    found = []
    for name, field in model.model_fields.items():
        words = name.lower()
        if any(word in words.split("_") or words.startswith(word) or words.endswith(word) for word in MONEY_WORDS):
            found.append(f"{path}{model.__name__}.{name}")
        if field.annotation is not None and "Decimal" in repr(field.annotation) and name not in TIME_FIELDS:
            found.append(f"{path}{model.__name__}.{name} (a Decimal that is not a time)")
        for nested in models_in(field.annotation):
            found += money_fields(nested, seen, f"{path}{model.__name__}.{name} → ")
    return found
