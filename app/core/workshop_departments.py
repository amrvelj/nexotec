"""The three departments of a garage's workshop (slice 6, P-9; ADR-518).

Werkstatt, Carrosserie and Lackiererei are one fixed list, here in the shared
core, so Planning (a person's or a workplace's departments, ruling 293),
Aftersales (a job's department, the one of its order) and Finance (the order's
department, built with Finance stage 1) name them the same without reaching
into each other. A Betrieb neither adds nor renames one; the labels the user
reads are the frontend's, in four languages, keyed by the value.

They are not platform's `LocationDepartment` (sales, service, parts: whose
opening hours a location keeps) and not a `LocationType`: all three workshop
departments follow the hours of «Service» (P-8).

Written as if it were an external package: it imports nothing from a bounded
context. A stored value never changes; a fourth department is an ADR.
"""

from __future__ import annotations

import enum
from collections.abc import Iterable


class WorkshopDepartment(enum.StrEnum):
    """A workshop department, in the order the board shows its tabs."""

    # «Werkstatt»
    WORKSHOP = "workshop"
    # «Carrosserie»
    BODY_SHOP = "body_shop"
    # «Lackiererei»
    PAINT_SHOP = "paint_shop"


# What a resource or an order belongs to while nobody said otherwise (slice 6, section 5).
DEFAULT_WORKSHOP_DEPARTMENT = WorkshopDepartment.WORKSHOP


def in_list_order(departments: Iterable[str]) -> list[WorkshopDepartment]:
    """The departments named, once each, in the list's order."""

    named = {WorkshopDepartment(value) for value in departments}
    return [department for department in WorkshopDepartment if department in named]
