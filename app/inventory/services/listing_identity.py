"""What a marketplace listing names about the car (KAN-925): make, model,
the additional model designation, the vehicle kind, the model year and the
equipment features — from the car's configuration, else from its vehicle
record. Never from splitting `vehicle_label`, which broke every multi-word
make («Alfa Romeo», «Land Rover»).

**Which source** (all or nothing, so a make and a model never come from two
different cars): the configuration when it names both a make and a model
(its brand, model group and variant); else the vehicle record when its
catalogue match names both (make, model, variant); else what the
configuration names, so a blocking condition says which of the two is
missing. **The vehicle kind** is the configuration's, else the vehicle
record's catalogue variant's — so a motorcycle without a configuration is
still known as one; unknown when neither says (the adapter then sends a
car, the shape of every stock item before the configurator). The model year
and the equipment features are the configuration's only: a vehicle record
carries no options, and its own year is its first registration's.

Both readers are batched: one configuration read and one vehicle read for
however many cars a feed holds.

`marketplace_blocking_conditions` is what publishing to one channel needs on
top of what any listing needs (`listing_conditions.compute_blocking_conditions`):
a make, a model, and a vehicle kind the channel takes (Anto, 2026-12-03: a
motorcycle is refused on AutoScout24 until MotoScout24 is connected). The
adapter refuses the same listing again when it builds the feed. And a body the
channel's file can word (KAN-1665): a code of the `body_style` list the channel
has no word for (one a platform admin added at run time) leaves «Aufbau» unmet
with the code `body_style_not_worded` (ADR-530), at publishing and again in the
feed; a body typed by hand is no code of the list and goes as it was typed.
"""

import dataclasses
import uuid
from collections.abc import Iterable

from sqlalchemy.orm import Session

from app.core.i18n import SwissLanguage
from app.integration.public import marketplace_lacks_body_style_word, marketplace_refuses_vehicle_kind
from app.inventory.models.stock_item import StockItem
from app.inventory.models.stock_item_publishing import MarketplaceChannel
from app.inventory.schemas.publishing import BlockingCondition
from app.inventory.services.listing_conditions import Check, listing_checks, unmet
from app.platform.public import get_reference_value_label
from app.vehicle.public import (
    ConfigurationListingFacts,
    get_configuration_listing_facts,
    get_vehicle_listing_facts,
)


@dataclasses.dataclass(frozen=True)
class ListingIdentity:
    make: str | None
    model: str | None
    model_detail: str | None
    vehicle_kind: str | None
    model_year: int | None
    equipment_features: tuple[str, ...] = ()


def listing_identities(db: Session, items: Iterable[StockItem]) -> dict[uuid.UUID, ListingIdentity]:
    """Each stock item's listing identity, by stock item id."""

    items = list(items)
    facts = get_configuration_listing_facts(
        db, {item.configuration_id: item.tenant_id for item in items if item.configuration_id is not None}
    )

    def fact_of(item: StockItem) -> ConfigurationListingFacts | None:
        return facts.get(item.configuration_id) if item.configuration_id is not None else None

    def configuration_names_car(item: StockItem) -> bool:
        fact = fact_of(item)
        return fact is not None and bool(fact.brand) and bool(fact.model)

    def needs_vehicle_record(item: StockItem) -> bool:
        fact = fact_of(item)
        return not configuration_names_car(item) or fact is None or fact.vehicle_kind is None

    records = get_vehicle_listing_facts(
        db, [item.vehicle_id for item in items if item.vehicle_id is not None and needs_vehicle_record(item)]
    )

    identities: dict[uuid.UUID, ListingIdentity] = {}
    for item in items:
        fact = fact_of(item)
        record = records.get(item.vehicle_id) if item.vehicle_id is not None else None
        if fact is not None and configuration_names_car(item):
            make, model, detail = fact.brand, fact.model, fact.variant
        elif record is not None and record.make and record.model:
            make, model, detail = record.make, record.model, record.trim
        elif fact is not None:
            make, model, detail = fact.brand, fact.model, fact.variant
        else:
            make = model = detail = None
        identities[item.id] = ListingIdentity(
            make=make,
            model=model,
            model_detail=detail,
            vehicle_kind=(fact.vehicle_kind if fact else None) or (record.vehicle_kind if record else None),
            model_year=fact.model_year if fact else None,
            equipment_features=fact.equipment_features if fact else (),
        )
    return identities


def identity_checks(identity: ListingIdentity, channel: MarketplaceChannel) -> list[Check]:
    """What the listing's identity needs for this channel, met or not, by the
    field the channel's file names (AS24i's, which drives the canonical
    mapping)."""

    return [
        Check("Marke", "Keine Marke hinterlegt.", met=bool(identity.make)),
        Check("Typ", "Kein Modell hinterlegt.", met=bool(identity.model)),
        Check(
            "VehicleType",
            "Dieser Marktplatz nimmt diese Fahrzeugart nicht an.",
            met=not marketplace_refuses_vehicle_kind(channel.value, identity.vehicle_kind),
        ),
    ]


def marketplace_listing_checks(db: Session, item: StockItem, channel: MarketplaceChannel) -> list[Check]:
    """Every check publishing the item to this channel makes, met or not:
    what any listing needs, then what this channel's file needs (KAN-1265 PR 5)."""

    identity = listing_identities(db, [item])[item.id]
    checks = [_body_worded(db, check, item, channel) for check in listing_checks(db, item)]
    return [*checks, *identity_checks(identity, channel)]


BODY_STYLE_NOT_WORDED = "body_style_not_worded"


def _body_worded(db: Session, check: Check, item: StockItem, channel: MarketplaceChannel) -> Check:
    """Any listing's «Aufbau» check, for this channel (KAN-1665): a body there is, but a code of the
    `body_style` list the channel's file has no word for, is not met. One check, so the car page draws one chip."""

    if check.field != "Aufbau" or not check.met or not body_style_not_worded(db, item, channel):
        return check
    return Check("Aufbau", BODY_STYLE_NOT_WORDED_MESSAGE, met=False, code=BODY_STYLE_NOT_WORDED)


BODY_STYLE_NOT_WORDED_MESSAGE = "Für diese Karosserieform kennt der Marktplatz keine Bezeichnung."


def body_style_not_worded(db: Session, item: StockItem, channel: MarketplaceChannel) -> bool:
    """Whether the car's body is a code of the `body_style` list the channel's file has no word for (KAN-1665).
    Publishing asks it (`_body_worded`), and so does the feed for every car it carries
    (`marketplace_transmission.assemble_and_transmit`), so a car published before its body became such a code
    is held back too. A body typed by hand is no code of the list: sent as it was typed."""

    body = item.body_style
    if not body or not marketplace_lacks_body_style_word(channel.value, body):
        return False
    return get_reference_value_label(db, list_code="body_style", value_code=body, language=SwissLanguage.DE) is not None


def marketplace_blocking_conditions(
    db: Session, item: StockItem, channel: MarketplaceChannel
) -> list[BlockingCondition]:
    """Everything that blocks publishing the item to this channel: what
    any listing needs, then what this channel's file needs."""

    return unmet(marketplace_listing_checks(db, item, channel))
