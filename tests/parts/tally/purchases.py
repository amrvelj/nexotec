"""The tallies against Nexotec: a part bought for an order (KAN-1006 PR-1; slice 2, sections 3.5
and 3.11; checks 111, 112, 131, 220; ADR-260, ADR-274 (6)).

Each action does one thing the order does — through `app.parts.public`, as the order's calls
will, each with its own key and the line's rising sequence — and records the same thing in the
pieces tally and the money tally, from what **the action typed**: the quantity ordered and for
which lines, the quantity that arrived, the price. Where the pieces of an arrival go is section
3.5's rule, worked out here on the action's own notes: first what the line still waits for, the
rest onto the list «Teile ohne Auftrag» (ruling 93, check 111).

`NexotecPurchases` is the reader (`runner.ValueReader`): `parts.public.purchase_places`, the state
of where each bought piece lies, never the journal.

Places and references: owed by the supplier — the purchase order; on the order shelf — the
order's line; on the list — the purchase order (`pieces` leaves the list's reference to the
ticket that builds it; this one names the purchase order the surplus came from).
"""

from __future__ import annotations

import datetime as dt
import random
import uuid
from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction
from typing import Any

from app.parts import public as parts
from tests.parts.tally.pieces import Key, Place, Spot
from tests.parts.tally.runner import World

_PLACES = {
    parts_place: place
    for parts_place, place in (
        ("owed_by_supplier", Place.OWED_BY_SUPPLIER),
        ("order_shelf", Place.ORDER_SHELF),
        ("without_order", Place.WITHOUT_ORDER),
        ("written_off", Place.WRITTEN_OFF),
    )
}


@dataclass
class Garage:
    """What the run buys with, as plain values (set up outside this package)."""

    db: Any
    dealership_id: uuid.UUID
    group_id: uuid.UUID
    supplier_contact_id: uuid.UUID
    location_id: uuid.UUID
    # article id → whether its unit takes decimals
    articles: dict[uuid.UUID, bool]
    expected_date: dt.date


class NexotecPurchases:
    """Nexotec's own figures for bought pieces (`runner.ValueReader`)."""

    def __init__(self, garage: Garage) -> None:
        self.garage = garage

    def _placed(self) -> tuple[Any, ...]:
        self.garage.db.expire_all()
        return parts.purchase_places(self.garage.db, dealership_id=self.garage.dealership_id)

    def places(self) -> dict[Key, Decimal]:
        return {
            (placed.article_id, placed.location_id, _PLACES[placed.place], placed.reference): placed.quantity
            for placed in self._placed()
        }

    def averages(self) -> Mapping[tuple[Hashable, Hashable], Decimal | None]:
        return {}

    def values(self) -> dict[Key, tuple[Decimal, Decimal]]:
        return {
            (placed.article_id, placed.location_id, _PLACES[placed.place], placed.reference): (
                placed.value,
                placed.quantity_cost_unknown,
            )
            for placed in self._placed()
            if placed.place != "owed_by_supplier"
        }


# --- the action's own notes --------------------------------------------------------------------


@dataclass
class _Line:
    line_id: uuid.UUID
    purchase_order_id: uuid.UUID
    article_id: uuid.UUID
    ordered: Fraction
    unit_price: Decimal | None
    # reference → [ordered for it, arrived for it]
    shares: dict[uuid.UUID, list[Fraction]]
    surplus_arrived: Fraction = Fraction()

    @property
    def beyond_shares(self) -> Fraction:
        return self.ordered - sum((share[0] for share in self.shares.values()), Fraction())

    def open_for(self, reference: uuid.UUID) -> Fraction:
        ordered, arrived = self.shares[reference]
        return ordered - arrived

    def still_owed(self) -> Fraction:
        return self.ordered - sum((share[1] for share in self.shares.values()), Fraction()) - self.surplus_arrived


@dataclass
class _Arrival:
    arrival_id: uuid.UUID
    line: _Line
    reference: uuid.UUID
    to_share: Fraction
    surplus: Fraction
    unit_price: Decimal | None
    # The price the call typed (None: the line's).
    corrected: Decimal | None
    key: str
    sequence: int
    # What of the surplus still lies on the list (KAN-1006 PR-2): written off or taken for
    # another order lowers it, and an arrival whose surplus moved on is not taken back whole.
    surplus_left: Fraction = Fraction()


@dataclass
class _Notes:
    lines: list[_Line] = field(default_factory=list)
    arrivals: list[_Arrival] = field(default_factory=list)
    sequences: dict[uuid.UUID, int] = field(default_factory=dict)
    keys: int = 0

    def sequence(self, reference: uuid.UUID) -> int:
        self.sequences[reference] = self.sequences.get(reference, 0) + 1
        return self.sequences[reference]

    def key(self, action: str) -> str:
        self.keys += 1
        return f"aftersales.tally_{action}:{self.keys}:{uuid.uuid4()}"


def _notes(world: World) -> _Notes:
    return world.notes.setdefault("purchases", _Notes())


def _garage(world: World) -> Garage:
    return world.reader.garage  # type: ignore[attr-defined, no-any-return]


def _fraction(value: Decimal) -> Fraction:
    return Fraction(str(value))


def _decimal(value: Fraction) -> Decimal:
    return Decimal(value.numerator) / Decimal(value.denominator)


def _quantity(rng: random.Random, takes_decimals: bool, *, low: int = 1, high: int = 10) -> Fraction:
    whole = Fraction(rng.randint(low, high))
    return whole + (Fraction(rng.choice((0, 1, 5)), 10) if takes_decimals else 0)


def _key(garage: Garage, article: uuid.UUID, place: Place, reference: Hashable) -> Key:
    return (article, garage.location_id, place, reference)


# --- the actions -------------------------------------------------------------------------------


@dataclass
class OrderForLines:
    """«Bestellt»: one purchase order with one or two lines, each for one or two of the order's
    lines, sometimes more than they need (packs) and sometimes without a price."""

    name: str = "order parts for an order"

    def applicable(self, world: World) -> bool:
        return len(_notes(world).lines) < 12

    def apply(self, world: World, rng: random.Random) -> None:
        garage, notes = _garage(world), _notes(world)
        orders: list[tuple[uuid.UUID, Fraction, Decimal | None, list[tuple[parts.Purpose, Fraction]]]] = []
        for article in rng.sample(sorted(garage.articles), rng.randint(1, len(garage.articles))):
            shares = []
            for _ in range(rng.randint(1, 2)):
                reference = uuid.uuid4()
                purpose = parts.Purpose(
                    reference=reference, sequence=notes.sequence(reference), order_number=f"SA-{rng.randint(1, 99999)}"
                )
                shares.append((purpose, _quantity(rng, garage.articles[article], high=6)))
            quantity = sum((q for _p, q in shares), Fraction()) + (
                _quantity(rng, garage.articles[article], low=0, high=3) if rng.random() < 0.4 else 0
            )
            price = None if rng.random() < 0.15 else Decimal(rng.randint(100, 99999)).scaleb(-4)
            orders.append((article, quantity, price, shares))
        ordered = parts.order_for_purposes(
            garage.db,
            dealership_id=garage.dealership_id,
            group_id=garage.group_id,
            actor_id=None,
            supplier_contact_id=garage.supplier_contact_id,
            location_id=garage.location_id,
            placed_via=parts.PlacedVia.PHONE,
            supplier_order_number=None,
            lines=[
                parts.PurchaseLineOrder(
                    article_id=article,
                    quantity=_decimal(quantity),
                    unit_price=price,
                    expected_date=garage.expected_date,
                    shares=tuple(parts.ShareOrder(purpose=p, quantity=_decimal(q)) for p, q in shares),
                )
                for article, quantity, price, shares in orders
            ],
            idempotency_key=notes.key("order"),
        )
        assert isinstance(ordered, parts.Ordered), ordered
        by_reference = {share.purpose_reference: share for share in ordered.shares}
        for article, quantity, price, shares in orders:
            line_id = by_reference[shares[0][0].reference].purchase_order_line_id
            notes.lines.append(
                _Line(
                    line_id=line_id,
                    purchase_order_id=ordered.purchase_order_id,
                    article_id=article,
                    ordered=quantity,
                    unit_price=price,
                    shares={p.reference: [q, Fraction()] for p, q in shares},
                )
            )
            world.pieces.move(
                article,
                quantity,
                location=garage.location_id,
                source=Spot(Place.OUTSIDE),
                target=Spot(Place.OWED_BY_SUPPLIER, ordered.purchase_order_id),
            )


@dataclass
class Arrive:
    """The tick «arrived» for one line's share: part of what is on its way, or all of it, or more
    than the share waits for while the purchase line holds more; sometimes at a corrected price."""

    name: str = "a part arrives"

    def applicable(self, world: World) -> bool:
        return any(line.still_owed() > 0 for line in _notes(world).lines)

    def apply(self, world: World, rng: random.Random) -> None:
        garage, notes = _garage(world), _notes(world)
        line = rng.choice([line for line in notes.lines if line.still_owed() > 0])
        reference = rng.choice(sorted(line.shares))
        open_beyond = line.beyond_shares - line.surplus_arrived
        most = line.open_for(reference) + open_beyond
        if most <= 0:
            return
        takes_decimals = garage.articles[line.article_id]
        step = Fraction(1, 10) if takes_decimals else Fraction(1)
        quantity = min(most, step * rng.randint(1, max(1, int(most / step))))
        corrected = Decimal(rng.randint(100, 99999)).scaleb(-4) if rng.random() < 0.2 else None
        unit_price = corrected if corrected is not None else line.unit_price
        sequence, key = notes.sequence(reference), notes.key("arrived")
        arrived = parts.mark_arrived(
            garage.db,
            dealership_id=garage.dealership_id,
            actor_id=None,
            purpose_reference=reference,
            sequence=sequence,
            purchase_order_line_id=line.line_id,
            quantity=_decimal(quantity),
            unit_price=corrected,
            idempotency_key=key,
        )
        assert isinstance(arrived, parts.Arrived), arrived
        to_share = min(quantity, line.open_for(reference))
        surplus = quantity - to_share
        line.shares[reference][1] += to_share
        line.surplus_arrived += surplus
        notes.arrivals.append(
            _Arrival(
                arrived.arrival_id, line, reference, to_share, surplus, unit_price, corrected, key, sequence, surplus
            )
        )
        owed = Spot(Place.OWED_BY_SUPPLIER, line.purchase_order_id)
        for portion, spot in (
            (to_share, Spot(Place.ORDER_SHELF, reference)),
            (surplus, Spot(Place.WITHOUT_ORDER, line.purchase_order_id)),
        ):
            if portion:
                world.pieces.move(line.article_id, portion, location=garage.location_id, source=owed, target=spot)
                world.money.buy(_key(garage, line.article_id, spot.place, spot.reference), portion, unit_price)


@dataclass
class TakeBackArrival:
    """«Not here after all»: one arrival, whole."""

    name: str = "not here after all"

    def applicable(self, world: World) -> bool:
        return any(_whole(arrival) for arrival in _notes(world).arrivals)

    def apply(self, world: World, rng: random.Random) -> None:
        garage, notes = _garage(world), _notes(world)
        whole = [index for index, arrival in enumerate(notes.arrivals) if _whole(arrival)]
        arrival = notes.arrivals.pop(rng.choice(whole))
        back = parts.take_back_arrival(
            garage.db,
            dealership_id=garage.dealership_id,
            actor_id=None,
            purpose_reference=arrival.reference,
            sequence=notes.sequence(arrival.reference),
            arrival_id=arrival.arrival_id,
            idempotency_key=notes.key("take_back"),
        )
        assert isinstance(back, parts.ArrivalTakenBack), back
        line = arrival.line
        line.shares[arrival.reference][1] -= arrival.to_share
        line.surplus_arrived -= arrival.surplus
        owed = Spot(Place.OWED_BY_SUPPLIER, line.purchase_order_id)
        for portion, spot in (
            (arrival.to_share, Spot(Place.ORDER_SHELF, arrival.reference)),
            (arrival.surplus, Spot(Place.WITHOUT_ORDER, line.purchase_order_id)),
        ):
            if portion:
                world.pieces.move(line.article_id, portion, location=garage.location_id, source=spot, target=owed)
                world.money.give_back(
                    _key(garage, line.article_id, spot.place, spot.reference), portion, arrival.unit_price
                )


def _whole(arrival: _Arrival) -> bool:
    """Taken back whole only while every piece of its surplus still lies on the list."""

    return arrival.surplus_left == arrival.surplus


def _on_the_list(world: World) -> list[_Arrival]:
    return [arrival for arrival in _notes(world).arrivals if arrival.surplus_left > 0]


def _row_of(garage: Garage, arrival: _Arrival) -> uuid.UUID:
    """Nexotec's row for an arrival's surplus: an id to name it by, never a figure."""

    garage.db.expire_all()
    for row in parts.parts_without_order(garage.db, dealership_id=garage.dealership_id):
        if row.arrival_id == arrival.arrival_id:
            return row.part_without_order_id
    raise AssertionError(f"the surplus of arrival {arrival.arrival_id} is not on Nexotec's list")


def _part_of(rng: random.Random, garage: Garage, arrival: _Arrival) -> Fraction:
    step = Fraction(1, 10) if garage.articles[arrival.line.article_id] else Fraction(1)
    return min(arrival.surplus_left, step * rng.randint(1, max(1, int(arrival.surplus_left / step))))


@dataclass
class WriteOff:
    """«Abschreiben» (ruling 193): part or all of a surplus, with a typed reason."""

    name: str = "write off from the list"

    def applicable(self, world: World) -> bool:
        return bool(_on_the_list(world))

    def apply(self, world: World, rng: random.Random) -> None:
        garage = _garage(world)
        arrival = rng.choice(_on_the_list(world))
        quantity = _part_of(rng, garage, arrival)
        done = parts.write_off(
            garage.db,
            dealership_id=garage.dealership_id,
            actor_id=None,
            part_without_order_id=_row_of(garage, arrival),
            quantity=_decimal(quantity),
            reason_text="Beschädigt",
        )
        garage.db.commit()
        arrival.surplus_left -= quantity
        line = arrival.line
        source = Spot(Place.WITHOUT_ORDER, line.purchase_order_id)
        target = Spot(Place.WRITTEN_OFF, done.write_off_id)
        world.pieces.move(line.article_id, quantity, location=garage.location_id, source=source, target=target)
        world.money.move(
            _key(garage, line.article_id, source.place, source.reference),
            _key(garage, line.article_id, target.place, target.reference),
            quantity,
            arrival.unit_price,
        )


@dataclass
class TakeForAnotherOrder:
    """«Für anderen Auftrag», the order's call: part or all of a surplus to a line of another
    order — a new line each time, so the tally's own lines stay the ones it ordered for."""

    name: str = "taken from the list for another order"

    def applicable(self, world: World) -> bool:
        return bool(_on_the_list(world))

    def apply(self, world: World, rng: random.Random) -> None:
        garage, notes = _garage(world), _notes(world)
        arrival = rng.choice(_on_the_list(world))
        quantity = _part_of(rng, garage, arrival)
        reference = uuid.uuid4()
        taken = parts.assign_to_purpose(
            garage.db,
            dealership_id=garage.dealership_id,
            actor_id=None,
            part_without_order_id=_row_of(garage, arrival),
            purpose=parts.Purpose(
                reference=reference, sequence=notes.sequence(reference), order_number=f"SA-{rng.randint(1, 99999)}"
            ),
            article_id=arrival.line.article_id,
            location_id=garage.location_id,
            quantity=_decimal(quantity),
            idempotency_key=notes.key("from_list"),
        )
        assert isinstance(taken, parts.TakenFromList), taken
        arrival.surplus_left -= quantity
        line = arrival.line
        source = Spot(Place.WITHOUT_ORDER, line.purchase_order_id)
        target = Spot(Place.ORDER_SHELF, reference)
        world.pieces.move(line.article_id, quantity, location=garage.location_id, source=source, target=target)
        world.money.move(
            _key(garage, line.article_id, source.place, source.reference),
            _key(garage, line.article_id, target.place, target.reference),
            quantity,
            arrival.unit_price,
        )


@dataclass
class RepeatLastArrival:
    """Check 220: the order's call sent again — the same key and sequence — acts once; the tallies
    are not told anything, so any piece it moved is a difference."""

    name: str = "the last arrival sent again"

    def applicable(self, world: World) -> bool:
        return bool(_notes(world).arrivals)

    def apply(self, world: World, rng: random.Random) -> None:
        garage, arrival = _garage(world), _notes(world).arrivals[-1]
        again = parts.mark_arrived(
            garage.db,
            dealership_id=garage.dealership_id,
            actor_id=None,
            purpose_reference=arrival.reference,
            sequence=arrival.sequence,
            purchase_order_line_id=arrival.line.line_id,
            quantity=_decimal(arrival.to_share + arrival.surplus),
            unit_price=arrival.corrected,
            idempotency_key=arrival.key,
        )
        assert isinstance(again, (parts.Arrived, parts.Superseded)), again


@dataclass
class LateCall:
    """Check 220: a call carrying a sequence below the last one applied does nothing."""

    name: str = "a late call"

    def applicable(self, world: World) -> bool:
        return any(line.still_owed() > 0 for line in _notes(world).lines)

    def apply(self, world: World, rng: random.Random) -> None:
        garage, notes = _garage(world), _notes(world)
        line = rng.choice([line for line in notes.lines if line.still_owed() > 0])
        reference = rng.choice(sorted(line.shares))
        if notes.sequences[reference] < 2:
            return
        late = parts.mark_arrived(
            garage.db,
            dealership_id=garage.dealership_id,
            actor_id=None,
            purpose_reference=reference,
            sequence=notes.sequences[reference] - 1,
            purchase_order_line_id=line.line_id,
            quantity=Decimal(1),
            idempotency_key=notes.key("late"),
        )
        assert isinstance(late, parts.Superseded), late


ACTIONS = (
    OrderForLines(),
    Arrive(),
    Arrive(),
    TakeBackArrival(),
    RepeatLastArrival(),
    LateCall(),
    WriteOff(),
    TakeForAnotherOrder(),
)
