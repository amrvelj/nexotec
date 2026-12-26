"""Vehicle 360 detail-screen endpoints (WP-5 PR-9, FR-V-16): plates,
odometer and accessories, each scoped by a known vehicle id — never a bare
browse. The party roles (contact's holders) are served from the composition
root, `app/api/v1/vehicle_parties.py` (KAN-634). Same "vehicle_mdm" write capability as the rest of
this context's endpoints.
"""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.concurrency import require_if_match
from app.core.errors import NotFoundError
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import require_read, require_write
from app.db import get_db
from app.vehicle.api.catalogue import specification_read
from app.vehicle.models.vehicle_history import VehicleAccessory
from app.vehicle.schemas.vehicle_mdm import (
    CatalogueSpecificationRead,
    VehicleAccessoryCreate,
    VehicleAccessoryRead,
    VehicleOdometerReadingCreate,
    VehicleOdometerReadingRead,
    VehiclePlateCreate,
    VehiclePlateEnd,
    VehiclePlateRead,
)
from app.vehicle.services import catalogue_entitlements
from app.vehicle.services import plate as plate_service
from app.vehicle.services import vehicle_history as history_service
from app.vehicle.services import vehicle_mdm as vehicle_mdm_service

router = APIRouter(tags=["vehicle-mdm-detail"], route_class=IdempotentRoute)


@router.get("/vehicle-mdm/{vehicle_id}/plates", response_model=list[VehiclePlateRead])
def list_plates(
    vehicle_id: uuid.UUID,
    principal: Principal = Depends(require_read("vehicle_mdm")),
    db: Session = Depends(get_db),
):
    """This car's plate history in the caller's group's register (`group_id`,
    from the token — KAN-467). A plain read, neither limited nor audited
    (KAN-1129, superseding ADR-085)."""

    vehicle_mdm_service.get_vehicle_mdm_or_404(db, vehicle_id)
    rows = plate_service.list_plates_for_vehicle(db, vehicle_id=vehicle_id, group_id=principal.group_id)
    return [VehiclePlateRead.model_validate(r, from_attributes=True) for r in rows]


@router.post("/vehicle-mdm/{vehicle_id}/plates", response_model=VehiclePlateRead, status_code=201)
def record_plate(
    vehicle_id: uuid.UUID,
    body: VehiclePlateCreate,
    principal: Principal = Depends(require_write("vehicle_mdm")),
    db: Session = Depends(get_db),
):
    """KAN-467 — «Kontrollschild erfassen», in the caller's group's register
    (ADR-039 as amended). 409 `plate_current_on_other_vehicle` names the
    group's car(s) the plate is on (KAN-1129: named plainly, no plate-read
    limit); the same POST with `moveFrom` or `wechselschildWith` (each
    other assignment at the version the refusal showed) is the user's
    confirmation. Audited with
    the plate (KAN-1169); an `Idempotency-Key` makes a retry answer the first
    recording."""

    vehicle_mdm_service.get_vehicle_mdm_or_404(db, vehicle_id)
    row = plate_service.record_plate(
        db,
        vehicle_id=vehicle_id,
        group_id=principal.group_id,
        recording_tenant_id=principal.tenant_id,
        actor_id=principal.user_id,
        plate=body.plate,
        canton=body.canton,
        valid_from=body.valid_from,
        valid_to=body.valid_to,
        move_from=[plate_service.PlateVersionRef(r.plate_id, r.version) for r in body.move_from],
        wechselschild_with=(
            plate_service.PlateVersionRef(body.wechselschild_with.plate_id, body.wechselschild_with.version)
            if body.wechselschild_with is not None
            else None
        ),
    )
    db.commit()
    db.refresh(row)
    return VehiclePlateRead.model_validate(row, from_attributes=True)


@router.post("/vehicle-mdm/{vehicle_id}/plates/{plate_id}/end", response_model=VehiclePlateRead)
def end_plate(
    vehicle_id: uuid.UUID,
    plate_id: uuid.UUID,
    body: VehiclePlateEnd,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write("vehicle_mdm")),
    db: Session = Depends(get_db),
):
    """KAN-467 — «beenden»: sets `validTo`; the row is never deleted. 404 for
    an assignment of another group's register."""

    vehicle_mdm_service.get_vehicle_mdm_or_404(db, vehicle_id)
    row = plate_service.get_vehicle_plate_or_404(
        db, vehicle_id=vehicle_id, plate_id=plate_id, group_id=principal.group_id
    )
    plate_service.end_plate(
        db,
        row=row,
        valid_to=body.valid_to,
        expected_version=if_match,
        actor_id=principal.user_id,
        tenant_id=principal.tenant_id,
    )
    db.commit()
    db.refresh(row)
    return VehiclePlateRead.model_validate(row, from_attributes=True)


@router.get("/vehicle-mdm/{vehicle_id}/catalogue-specification", response_model=CatalogueSpecificationRead)
def get_catalogue_specification(
    vehicle_id: uuid.UUID,
    principal: Principal = Depends(require_read("vehicle_mdm")),
    db: Session = Depends(get_db),
):
    """WP-6 PR-5 — degrades per capability against the CALLING tenant's
    own contract (ADR-013's own per-dealer mirror means two dealers can
    legitimately see two different degraded views of the same global
    vehicle). Since KAN-211 (ADR-123) opening the car is what loads its
    details: the ones this Betrieb has not stored are asked of its provider
    once, the second read sends nothing.
    """

    vehicle_mdm = vehicle_mdm_service.get_vehicle_mdm_or_404(db, vehicle_id)
    result = catalogue_entitlements.get_catalogue_specification(
        db,
        tenant_id=principal.tenant_id,
        model_variant_id=vehicle_mdm.catalogue_variant_id,
        actor_id=principal.user_id,
    )
    return specification_read(result)


@router.get("/vehicle-mdm/{vehicle_id}/odometer-readings", response_model=list[VehicleOdometerReadingRead])
def list_odometer_readings(
    vehicle_id: uuid.UUID, principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)
):
    """Every reading, implausible ones included and clearly flagged — the
    amended FR-V-07 rule enforced at the response boundary: there is no
    query parameter here that could exclude one.
    """

    vehicle_mdm_service.get_vehicle_mdm_or_404(db, vehicle_id)
    rows = history_service.list_odometer_readings(db, vehicle_id=vehicle_id)
    return [VehicleOdometerReadingRead.model_validate(r, from_attributes=True) for r in rows]


@router.post("/vehicle-mdm/{vehicle_id}/odometer-readings", response_model=VehicleOdometerReadingRead, status_code=201)
def record_odometer_reading(
    vehicle_id: uuid.UUID,
    body: VehicleOdometerReadingCreate,
    principal: Principal = Depends(require_write("vehicle_mdm")),
    db: Session = Depends(get_db),
):
    vehicle_mdm_service.get_vehicle_mdm_or_404(db, vehicle_id)
    reading = history_service.record_odometer_reading(
        db,
        vehicle_id=vehicle_id,
        value=body.value,
        reading_date=body.reading_date,
        source=body.source,
        recording_tenant_id=principal.tenant_id,
    )
    return VehicleOdometerReadingRead.model_validate(reading, from_attributes=True)


@router.get("/vehicle-mdm/{vehicle_id}/accessories", response_model=list[VehicleAccessoryRead])
def list_accessories(
    vehicle_id: uuid.UUID, principal: Principal = Depends(get_current_principal), db: Session = Depends(get_db)
):
    vehicle_mdm_service.get_vehicle_mdm_or_404(db, vehicle_id)
    rows = list(
        db.scalars(
            select(VehicleAccessory)
            .where(VehicleAccessory.vehicle_id == vehicle_id)
            .order_by(VehicleAccessory.valid_from.desc())
        ).all()
    )
    return [VehicleAccessoryRead.model_validate(r, from_attributes=True) for r in rows]


@router.post("/vehicle-mdm/{vehicle_id}/accessories", response_model=VehicleAccessoryRead, status_code=201)
def add_accessory(
    vehicle_id: uuid.UUID,
    body: VehicleAccessoryCreate,
    principal: Principal = Depends(require_write("vehicle_mdm")),
    db: Session = Depends(get_db),
):
    vehicle_mdm_service.get_vehicle_mdm_or_404(db, vehicle_id)
    accessory = history_service.add_accessory(
        db,
        vehicle_id=vehicle_id,
        accessory_type=body.accessory_type,
        description=body.description,
        valid_from=body.valid_from,
        recording_tenant_id=principal.tenant_id,
    )
    return VehicleAccessoryRead.model_validate(accessory, from_attributes=True)


@router.delete("/vehicle-mdm/{vehicle_id}/accessories/{accessory_id}", status_code=204)
def remove_accessory(
    vehicle_id: uuid.UUID,
    accessory_id: uuid.UUID,
    principal: Principal = Depends(require_write("vehicle_mdm")),
    db: Session = Depends(get_db),
):
    """Sets valid_to; the row is never deleted (FR-V-13). KAN-427: any
    Betrieb may end it (the car is shared; Anto, option B), always audited;
    the end date is today in Switzerland, never the UTC day."""

    accessory = db.get(VehicleAccessory, accessory_id, with_for_update=True)
    if accessory is None or accessory.vehicle_id != vehicle_id:
        raise NotFoundError(f"Accessory {accessory_id} was not found.")
    history_service.remove_accessory(
        db,
        accessory=accessory,
        valid_to=plate_service.swiss_today(),
        actor_id=principal.user_id,
        tenant_id=principal.tenant_id,
    )
