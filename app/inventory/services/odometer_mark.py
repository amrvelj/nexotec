"""The low-km mark of a purchase (KAN-1265 PR 12, ADR-432; Anto, 25.12.2026, rulings cc, hh).

A booking whose take-over km is below the km known of the car before is booked and marked, never
refused — on every car with such a km (ruling hh). The km known before is a trade-in's valuation's
(`valuation.public.valuation_mileage`), else the km recorded on the car (its intake's, a later edit's
or an earlier booking's), else its configuration's. The booking stores the higher km and its source
(`odometer_earlier_*`); the read derives the mark from it while the car's km stays below.
"""

from sqlalchemy.orm import Session

from app.inventory.models.stock_item import EarlierOdometerSource, StockItem
from app.inventory.schemas.stock_item import OdometerBelowEarlierRead
from app.valuation.public import valuation_mileage
from app.vehicle.public import get_configuration_for_host


def earlier_odometer(db: Session, item: StockItem) -> tuple[int, EarlierOdometerSource] | None:
    """The km known of the car before its booking, and where it came from; None when none is."""

    if item.valuation_ref_id is not None:
        km = valuation_mileage(db, tenant_id=item.tenant_id, valuation_id=item.valuation_ref_id)
        if km is not None:
            return km, EarlierOdometerSource.VALUATION
    if item.odometer_km is not None:
        return item.odometer_km, EarlierOdometerSource.RECORDED
    if item.configuration_id is not None:
        configuration = get_configuration_for_host(db, tenant_id=item.tenant_id, configuration_id=item.configuration_id)
        if configuration.mileage_km is not None:
            return configuration.mileage_km, EarlierOdometerSource.RECORDED
    return None


def odometer_below_earlier(item: StockItem) -> OdometerBelowEarlierRead | None:
    """The mark while the car's km stays below the km the booking went below — gone once the km is
    corrected upwards."""

    earlier, source = item.odometer_earlier_km, item.odometer_earlier_source
    if earlier is None or source is None or item.odometer_km is None or item.odometer_km >= earlier:
        return None
    return OdometerBelowEarlierRead(earlier_km=earlier, source=source)
