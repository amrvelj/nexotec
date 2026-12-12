"""A seeded run of random actions, compared after every one (KAN-963, ADR-260; slice 2, section
3.11: «compared after every one of a run of random actions on the order and at the parts store»).

An `Action` does one thing a user can do — in Nexotec, as that user would, and in the tallies.
The `Reader` answers with Nexotec's own figures. `run` picks, applies and compares; the first
difference stops the run with the seed, so the same run can be repeated.
"""

from __future__ import annotations

import random
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from tests.parts.tally.average_price import AveragePriceTally
from tests.parts.tally.money import MoneyTally, between
from tests.parts.tally.pieces import Key, PieceTally, Place, Quantity


class Reader(Protocol):
    """Nexotec's own figures — from its state endpoints or `app.parts.public`, never its movements."""

    def places(self) -> Mapping[Key, Quantity]:
        """(article, location, place, reference) → quantity; the reference as `pieces` asks it."""
        ...

    def averages(self) -> Mapping[tuple[Hashable, Hashable], Quantity | None]: ...


class ValueReader(Reader, Protocol):
    """A reader that also answers the money tally (KAN-1006, ADR-274 (6))."""

    def values(self) -> Mapping[Key, tuple[Quantity, Quantity]]:
        """(article, location, place, reference) → (value of the pieces with a price, pieces without)."""
        ...


@dataclass
class World:
    reader: Reader
    pieces: PieceTally = field(default_factory=PieceTally)
    prices: AveragePriceTally = field(default_factory=AveragePriceTally)
    # KAN-1006 (ADR-274 (6)): compared with a reader that answers `values`.
    money: MoneyTally = field(default_factory=MoneyTally)
    # What the actions need to remember between steps (open orders, lines, what was booked).
    notes: dict[str, Any] = field(default_factory=dict)


class Action(Protocol):
    name: str

    def applicable(self, world: World) -> bool: ...

    def apply(self, world: World, rng: random.Random) -> None: ...


class TallyMismatch(AssertionError):
    pass


def between_the_tallies(world: World) -> list[str]:
    """Where the two tallies disagree with each other: the level the price tally kept is the
    pieces tally's shelf. An action that told only one of them is wrong, whatever Nexotec says."""

    levels = world.prices.levels()
    shelves = {
        (article, location): quantity
        for (article, location, place, _reference), quantity in world.pieces.by_spot().items()
        if place is Place.SHELF
    }
    return [
        f"{article!r} at {location!r}: the price tally's level is {levels.get((article, location), 0)}, the pieces "
        f"tally's shelf {shelves.get((article, location), 0)} — the action told only one of them"
        for article, location in sorted(set(levels) | set(shelves), key=repr)
        if levels.get((article, location), 0) != shelves.get((article, location), 0)
    ]


def compare(world: World) -> list[str]:
    found = [
        *between_the_tallies(world),
        *between(world.money, world.pieces.by_spot()),
        *world.pieces.differences(world.reader.places()),
        *world.prices.differences(world.reader.averages()),
    ]
    values = getattr(world.reader, "values", None)
    if values is not None:
        found.extend(world.money.differences(values()))
    return found


def run(world: World, actions: Sequence[Action], *, seed: int, steps: int) -> list[str]:
    """Apply `steps` random actions; answers the names of the actions applied. Raises
    `TallyMismatch` at the first step after which a piece or a Rappen is unaccounted for."""

    rng = random.Random(seed)
    applied: list[str] = []
    for step in range(1, steps + 1):
        possible = [action for action in actions if action.applicable(world)]
        if not possible:
            break
        action = rng.choice(possible)
        action.apply(world, rng)
        applied.append(action.name)
        differences = compare(world)
        if differences:
            raise TallyMismatch(
                f"seed {seed}, step {step}, after «{action.name}»:\n  "
                + "\n  ".join(differences)
                + "\nthe run so far: "
                + " → ".join(applied)
            )
    return applied
