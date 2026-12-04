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
from tests.parts.tally.pieces import PieceTally, Place, Quantity


class Reader(Protocol):
    """Nexotec's own figures — from its state endpoints or `app.parts.public`, never its movements."""

    def places(self) -> Mapping[tuple[Hashable, Hashable, Place], Quantity]: ...

    def averages(self) -> Mapping[tuple[Hashable, Hashable], Quantity | None]: ...


@dataclass
class World:
    reader: Reader
    pieces: PieceTally = field(default_factory=PieceTally)
    prices: AveragePriceTally = field(default_factory=AveragePriceTally)
    # What the actions need to remember between steps (open orders, lines, what was booked).
    notes: dict[str, Any] = field(default_factory=dict)


class Action(Protocol):
    name: str

    def applicable(self, world: World) -> bool: ...

    def apply(self, world: World, rng: random.Random) -> None: ...


class TallyMismatch(AssertionError):
    pass


def compare(world: World) -> list[str]:
    return [*world.pieces.differences(world.reader.places()), *world.prices.differences(world.reader.averages())]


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
