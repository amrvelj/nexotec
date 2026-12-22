"""What any listing of a stock item needs before it exists (WP-7 PR-8,
ADR-062), named before send — shared by the marketplace channels
(`publishing.py`) and the Betrieb's website (`website_listing.py`, KAN-225).
Each refusal names the marketplace's own field (AS24i's, which drives the
canonical mapping).

KAN-1265 PR 5: `listing_checks` yields every check that applies to the car,
met or not — the car page draws them as ✓/✗ chips. The blocking conditions
are its unmet checks, in its order (`unmet`), so the two can never disagree.
A check that applies only while it fails is yielded only then: the website's
car that left stock and its publishing profile's missing items
(`website_listing.py`); a car not yet bought has none since KAN-1264.
"""

import dataclasses

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.inventory.models.stock_item import StockItem, StockItemCondition
from app.inventory.models.stock_item_publishing import StockItemMedia
from app.inventory.schemas.publishing import BlockingCondition, ListingCheck
from app.vehicle.public import has_current_energy_rating

_NEW_CAR_ENERGY_LABEL_ODOMETER_THRESHOLD_KM = 2000


@dataclasses.dataclass(frozen=True)
class Check:
    """One condition a listing needs: the marketplace's field, the refusal's
    sentence while it is not met, and whether it is."""

    field: str
    message: str
    met: bool
    code: str | None = None

    def as_blocking(self) -> BlockingCondition:
        return BlockingCondition(field=self.field, message=self.message, code=self.code)

    def as_read(self) -> ListingCheck:
        return ListingCheck(field=self.field, met=self.met, code=self.code)


def unmet(checks: list[Check]) -> list[BlockingCondition]:
    """The blocking conditions: the checks not met, in their order."""

    return [check.as_blocking() for check in checks if not check.met]


def listing_checks(db: Session, item: StockItem) -> list[Check]:
    checks: list[Check] = []

    # KAN-1264 (ADR-380 (6); Anto, 2026-12-10): a car not yet bought (an
    # ordered new car in pipeline) may be listed like any other, so the
    # lifecycle is no condition. AS24i v34.0 §4.8.1 names no mandatory field a
    # car without a VIN cannot fill (the chassis number is an additional field,
    # §4.8.2, which the feed does not send).
    media_id = db.scalar(select(StockItemMedia.id).where(StockItemMedia.stock_item_id == item.id).limit(1))
    checks.append(Check(field="Bilder", message="Keine eigenen Fotografien vorhanden.", met=media_id is not None))
    checks.append(Check(field="Preis", message="Kein Effektivpreis hinterlegt.", met=item.effective_price is not None))
    checks.append(Check(field="Aussenfarbe", message="Keine Farbe hinterlegt.", met=bool(item.exterior_colour)))
    checks.append(Check(field="Aufbau", message="Keine Karosserieform hinterlegt.", met=bool(item.body_style)))
    checks.append(Check(field="Kilometer", message="Kein Kilometerstand hinterlegt.", met=item.odometer_km is not None))

    # AS24i's own carve-out (Schnittstellenbeschrieb v34 p8): a NEW car
    # ships InvSetzJahr from its model year instead, since it may not have
    # been registered yet — so this only applies to a used/demo/Tageszulassung
    # item, which the spec's own wording requires a real date for.
    if item.condition != StockItemCondition.NEW:
        checks.append(
            Check(
                field="InvSetzJahr",
                message="Keine Erstinverkehrsetzung hinterlegt.",
                met=item.first_registration_date is not None,
            )
        )

    if (
        item.condition == StockItemCondition.NEW
        and item.odometer_km is not None
        and item.odometer_km < _NEW_CAR_ENERGY_LABEL_ODOMETER_THRESHOLD_KM
        and item.vehicle_id is not None
    ):
        checks.append(
            Check(
                field="Energieetikette",
                message="Energieetikette fehlt für Neuwagen unter 2000 km.",
                met=has_current_energy_rating(db, item.vehicle_id),
            )
        )

    return checks


def compute_blocking_conditions(db: Session, item: StockItem) -> list[BlockingCondition]:
    return unmet(listing_checks(db, item))
