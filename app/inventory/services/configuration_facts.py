"""A configured stock car's colour and body are its configuration's
(KAN-1310, ADR-NEW-1310, extending ADR-117 (2) from the car's name).

`stock_item.exterior_colour` and `stock_item.body_style` are Stock's copies
of two facts the configuration owns (rule 1): the list's columns, the listing
checks, the marketplace feed and the website read them here, and Vehicle's
tables are never joined (rule 2). The colour is the text the advisor typed;
the body is the canonical `body_style` reference code (ADR-044), labelled by
whoever shows it. They are written when the car gets its configuration
(create, a contract's pipeline item, «Konfiguration zuordnen») and follow it
from then on (`services/configuration_label.py`: the consumer of
`configuration.updated` and the nightly job). A PATCH may resend them, never
set another.

A configuration that names no colour or no body says nothing about the car:
Stock keeps what it has, and that field stays the dealer's to edit. So a
colour emptied in the configurator leaves the last one named on the stock
car — never an empty one, which a listed car's feed would be refused for.
"""

import dataclasses
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import UnprocessableEntityError
from app.inventory.models.stock_item import StockItem
from app.vehicle.public import ConfigurationLabel, HostConfiguration, get_configuration_labels

# The configuration takes a colour of 120 characters, the stock item 100: cut, as its label is.
_COLOUR_MAX = 100


def _named(value: object) -> str | None:
    text = str(value).strip() if value is not None else ""
    return text or None


@dataclasses.dataclass(frozen=True)
class ConfigurationFacts:
    """What a configuration names of the two; None for one it leaves empty."""

    exterior_colour: str | None = None
    body_style: str | None = None

    @classmethod
    def of(cls, *, exterior_colour: object, body_style: object) -> "ConfigurationFacts":
        colour = _named(exterior_colour)
        return cls(exterior_colour=colour[:_COLOUR_MAX].rstrip() if colour else None, body_style=_named(body_style))

    @classmethod
    def of_host_view(cls, configuration: HostConfiguration) -> "ConfigurationFacts":
        return cls.of(exterior_colour=configuration.exterior_colour, body_style=configuration.spec.get("bodyStyle"))

    @classmethod
    def of_label(cls, configuration: ConfigurationLabel) -> "ConfigurationFacts":
        return cls.of(exterior_colour=configuration.exterior_colour, body_style=configuration.body_style)

    def shown_by(self, item: StockItem) -> bool:
        """The item carries every fact the configuration names."""

        return (self.exterior_colour or item.exterior_colour, self.body_style or item.body_style) == (
            item.exterior_colour,
            item.body_style,
        )

    def apply_to(self, item: StockItem) -> tuple[dict[str, str], dict[str, str]]:
        """Sets each fact named; returns the texts of the item's own it
        replaced and what replaced them, for the attach's audit row (both
        empty when nothing the item said is lost)."""

        before: dict[str, str] = {}
        after: dict[str, str] = {}
        for field, key, value in (
            ("exterior_colour", "exteriorColour", self.exterior_colour),
            ("body_style", "bodyStyle", self.body_style),
        ):
            own = getattr(item, field)
            if value is None or value == own:
                continue
            if own:
                before[key], after[key] = own, value
            setattr(item, field, value)
        return before, after


def read_configuration_facts(db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID) -> ConfigurationFacts:
    """The facts of a configuration of this Betrieb; none of another's, or of an id naming nothing."""

    configuration = get_configuration_labels(db, {configuration_id: tenant_id}).get(configuration_id)
    return ConfigurationFacts() if configuration is None else ConfigurationFacts.of_label(configuration)


def refuse_other_configuration_facts(db: Session, *, item: StockItem, changes: dict[str, Any]) -> None:
    """On a configured car a PATCH may resend the colour and the body — the
    item's, or the configuration's current ones, which a copy not yet
    refreshed may trail — and never set others. A fact the configuration does
    not name stays free."""

    def differs(field: str) -> bool:
        return field in changes and changes[field] != getattr(item, field)

    if item.configuration_id is None or not (differs("exterior_colour") or differs("body_style")):
        return
    facts = read_configuration_facts(db, tenant_id=item.tenant_id, configuration_id=item.configuration_id)
    if differs("exterior_colour") and facts.exterior_colour not in (None, changes["exterior_colour"]):
        raise UnprocessableEntityError(
            "This car's colour is its configuration's and follows it; change the configuration instead.",
            details={"reason": "exterior_colour_follows_configuration", "field": "exteriorColour"},
        )
    if differs("body_style") and facts.body_style not in (None, changes["body_style"]):
        raise UnprocessableEntityError(
            "This car's body style is its configuration's and follows it; change the configuration instead.",
            details={"reason": "body_style_follows_configuration", "field": "bodyStyle"},
        )
