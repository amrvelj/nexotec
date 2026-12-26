"""FR-V-14 shared identity lookup (WP-5 PR-6, ADR-043 as amended), without a
provider call. By full VIN or Stammnummer any authenticated tenant resolves
any vehicle already identified in vehicle-mdm: a genuinely global read, a
third scoping pattern beyond app.core.tenancy's tenant-scoped get_or_404 and
group-scoped get_group_read_or_404. A vehicle number resolves only a car the
caller's group knows (KAN-1672), a plate only in that group's register
(KAN-467); any other answers as if it did not exist.

KAN-279: the answer carries the vehicle's current plate, read in the
caller's group's register only — a plain read, neither limited nor audited
(KAN-1129, superseding ADR-085).
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.validators import is_valid_vin, normalise_vin
from app.vehicle.models.vehicle_mdm import VehicleIdentifierKind, VehicleMdm
from app.vehicle.schemas.catalogue import CatalogueVariantPrice
from app.vehicle.schemas.lookup import SharedVehicleIdentity
from app.vehicle.schemas.spec_block import VehicleSpecBlockRead
from app.vehicle.services import plate as plate_service
from app.vehicle.services.group_vehicle import known_vehicle_by_number
from app.vehicle.services.plate import resolve_plate


def resolve_shared_identity(
    db: Session,
    *,
    group_id: uuid.UUID,
    vin: str | None = None,
    stammnummer: str | None = None,
    vehicle_number: str | None = None,
    plate: str | None = None,
    canton: str | None = None,
) -> SharedVehicleIdentity | None:
    """A plate resolves, and the answer's current plate is read, in the
    caller's group's register only (`group_id`, from the token; KAN-467); a
    vehicle number finds only a car that group knows (KAN-1672)."""

    vehicle: VehicleMdm | None = None

    if vin:
        # KAN-355: the spelling every write stores (`NormalisedVin`). A value
        # that is no VIN once normalised finds nothing — a read answers 404,
        # never 422 — and does not fall through to another identifier.
        typed_vin = normalise_vin(vin)
        if is_valid_vin(typed_vin):
            vehicle = db.scalar(
                select(VehicleMdm).where(
                    VehicleMdm.vin == typed_vin, VehicleMdm.identifier_kind == VehicleIdentifierKind.VIN
                )
            )
    elif stammnummer:
        vehicle = db.scalar(select(VehicleMdm).where(VehicleMdm.stammnummer == stammnummer))
    elif vehicle_number:
        vehicle = known_vehicle_by_number(db, vehicle_number, group_id=group_id)
    elif plate and canton:
        rows = resolve_plate(db, group_id=group_id, plate=plate, canton=canton)
        candidate_ids = {row.vehicle_id for row in rows}
        if len(candidate_ids) == 1:
            vehicle = db.get(VehicleMdm, next(iter(candidate_ids)))

    if vehicle is None:
        return None

    return _to_shared_identity(db, vehicle, group_id=group_id)


def _to_shared_identity(db: Session, vehicle: VehicleMdm, *, group_id: uuid.UUID) -> SharedVehicleIdentity:
    variant = vehicle.catalogue_variant
    return SharedVehicleIdentity(
        vin=vehicle.vin,
        stammnummer=vehicle.stammnummer,
        type_approval_number=vehicle.type_approval_number,
        first_registration_date=vehicle.first_registration_date,
        current_plate=plate_service.current_plates(db, group_id=group_id, vehicle_ids=[vehicle.id]).get(vehicle.id),
        fuel_type=variant.fuel_type if variant else None,
        body_style=variant.body_style if variant else None,
        drivetrain=variant.drivetrain if variant else None,
        vehicle_status=vehicle.vehicle_status.value,
        # ADR-112 (3): master data for everyone (ADR-075), never the
        # tenant-scoped details (ADR-013).
        catalogue_variant_id=variant.id if variant else None,
        list_price=(
            CatalogueVariantPrice(amount=variant.base_price, year=variant.base_price_year, is_net=bool(variant.price_is_net))
            if variant is not None and variant.base_price is not None
            else None
        ),
        specification=VehicleSpecBlockRead.model_validate(variant, from_attributes=True) if variant else None,
    )
