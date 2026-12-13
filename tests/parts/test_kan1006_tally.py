"""KAN-1006 PR-1 and PR-2 (check 131; ADR-260, ADR-274 (6); slice 2, section 3.11): after every one
of a seeded run of random actions of the order — «Bestellt», «arrived», «not here after all», a
call sent again, a late call, and off the list «Teile ohne Auftrag» «write off» and «for another
order» — every bought piece lies in exactly one place, none was created and none lost, and every
Rappen bought is on the order shelf, on the list or written off: Nexotec's own figures
(`parts.public.purchase_places`) against the tallies the test keeps itself."""

import datetime as dt

import pytest

from tests.parts import purchase_support as b
from tests.parts.tally import purchases
from tests.parts.tally.runner import World, run


@pytest.mark.parametrize("seed", [1006, 2026, 31])
def test_check_131_every_bought_piece_and_every_rappen_lies_in_exactly_one_place(client, db_session, seed):
    g = b.garage(client, db_session)
    garage = purchases.Garage(
        db=db_session,
        dealership_id=g.dealership_id,
        group_id=g.group_id,
        supplier_contact_id=g.supplier_id,
        location_id=g.location_id,
        articles={g.pads: False, g.oil: True},
        expected_date=b.today() + dt.timedelta(days=3),
    )
    world = World(reader=purchases.NexotecPurchases(garage))

    applied = run(world, purchases.ACTIONS, seed=seed, steps=60)

    assert {"order parts for an order", "a part arrives"} <= set(applied)
    assert world.pieces.by_spot(), "the run left nothing to compare"


def test_the_comparison_is_live_a_piece_nexotec_drops_stops_the_run(client, db_session, monkeypatch):
    """Proved red: the reader answers Nexotec's figures, minus one piece on the order shelf."""

    import dataclasses

    from app.parts import public as parts
    from tests.parts.tally.runner import TallyMismatch

    real = parts.purchase_places

    def dropping(db, *, dealership_id):
        return tuple(
            dataclasses.replace(placed, quantity=placed.quantity - 1) if placed.place == "order_shelf" else placed
            for placed in real(db, dealership_id=dealership_id)
        )

    monkeypatch.setattr(parts, "purchase_places", dropping)
    g = b.garage(client, db_session)
    garage = purchases.Garage(
        db=db_session,
        dealership_id=g.dealership_id,
        group_id=g.group_id,
        supplier_contact_id=g.supplier_id,
        location_id=g.location_id,
        articles={g.pads: False},
        expected_date=b.today() + dt.timedelta(days=3),
    )
    with pytest.raises(TallyMismatch, match="order_shelf"):
        run(World(reader=purchases.NexotecPurchases(garage)), purchases.ACTIONS, seed=7, steps=40)


def test_check_131_the_ways_off_the_list_are_each_driven_and_counted(client, db_session):
    """A run long enough that both ways off the list happen, so the tallies see them."""

    g = b.garage(client, db_session)
    garage = purchases.Garage(
        db=db_session,
        dealership_id=g.dealership_id,
        group_id=g.group_id,
        supplier_contact_id=g.supplier_id,
        location_id=g.location_id,
        articles={g.pads: False, g.oil: True},
        expected_date=b.today() + dt.timedelta(days=3),
    )
    world = World(reader=purchases.NexotecPurchases(garage))

    applied = run(world, purchases.ACTIONS, seed=1193, steps=120)

    assert {"write off from the list", "taken from the list for another order"} <= set(applied)
