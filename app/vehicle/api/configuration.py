"""Configuration endpoints (C-C / KAN-41) — `/v1/configurations`.

**No standalone surface** (ADR-068): there is **no `GET /v1/configurations`
list**, no nav entry and no human-readable number. Hosts (an offer, a
stock item, a valuation, a vehicle — wired in C-F) create a configuration,
store its `id`, and read / patch it by id.

Tenant-scoped (ADR-013): every read is filtered by `principal.tenant_id`
and a cross-tenant id is **404, never 403** (rule 7).
"""

import dataclasses
import uuid

from fastapi import APIRouter, Depends
from pydantic.alias_generators import to_camel
from sqlalchemy.orm import Session

from app.core.auth import Principal, get_current_principal
from app.core.concurrency import check_version, require_if_match
from app.core.errors import ConflictError, ForbiddenError, NotFoundError, UnprocessableEntityError
from app.core.idempotent_route import IdempotentRoute
from app.core.permissions import ModuleCode, may_write, require_any_entitlement, require_write
from app.core.validators import normalise_vin
from app.db import get_db
from app.vehicle.models.configuration import ConfigurationMode
from app.vehicle.schemas.configuration import (
    ConfigurationCreate,
    ConfigurationEnergyLabelRead,
    ConfigurationEnergyRatingRead,
    ConfigurationOptionRead,
    ConfigurationOptionsReplace,
    ConfigurationPriceLineRead,
    ConfigurationRead,
    ConfigurationTyreSpecRead,
    ConfigurationUpdate,
    ConfigurationVehicleLinkRead,
    ResyncFieldRead,
    ResyncRequest,
)
from app.vehicle.schemas.localised import ProviderTextsRead, provider_texts
from app.vehicle.schemas.spec_block import VehicleSpecBlockRead
from app.vehicle.schemas.unmapped_code import UnmappedCodeRead
from app.vehicle.services import configuration as configuration_service
from app.vehicle.services import configuration_host
from app.vehicle.services.catalogue_entitlements import stored_tyre_specs
from app.vehicle.services.energy_rating import energy_labels_for_configuration, energy_rating_for_configuration
from app.vehicle.services.host_configuration import ConfigurationNeedsBrandAndModelError
from app.vehicle.services.record_writer_fence import (
    ask_hosts_about_a_typed_vin,
    car_identity_kept_by_host,
    held_by_another_host,
    names_a_stock_car,
)
from app.vehicle.services.unmapped_codes import unmapped_codes_of_configuration

# KAN-198 (D-A-04): the entitlement gate runs before any role check; an
# unlicensed module is 404 for everyone (router-level, so every route).
router = APIRouter(tags=["configuration"], route_class=IdempotentRoute, dependencies=[Depends(require_any_entitlement(ModuleCode.SALES, ModuleCode.AFTERSALES))])

# KAN-862 (Anto, 2026-12-02, «record only»): two matrix rows. Every write route lets in whoever
# writes `record` configurations (sales, aftersales, inventory, the manager), then asks the row of
# the configuration's mode — a `build` configuration needs «configurations» (not aftersales).
_RECORD_WRITE = "record_configurations"


def _holds_sales(principal: Principal) -> bool:
    return ModuleCode.SALES.value in principal.entitlements


def _require_visible(principal: Principal, config, db: Session) -> None:
    """KAN-862 (Anto, 2026-12-02, option 1): a Betrieb without Sales reaches the identification
    and the `record` configuration only. A `build` configuration (Sales' new-car path) and one
    Sales, Stock or Valuation hold are modules it does not hold: 404, confirming nothing (D-A-04)."""

    if _holds_sales(principal):
        return
    if config.mode is ConfigurationMode.BUILD or held_by_another_host(db, config.id):
        raise NotFoundError("Not found.")


def _require_mode_write(
    principal: Principal, *modes: ConfigurationMode | None, db: Session | None = None,
    configuration_id: uuid.UUID | None = None,
) -> None:
    """The configurator's write, by what the Betrieb holds and what the user writes (KAN-862;
    Anto, 2026-12-02: option 1 opens the identification and the `record` configuration to a
    Betrieb with Aftersales — «record only» for the role aftersales). Runs after the route's
    `require_write("record_configurations")`.

    - A Betrieb without Sales: anything `build`, and a configuration Sales, Stock or Valuation
      hold, is 404 for every user who writes record configurations — modules it does not hold
      (D-A-04).
    - A Betrieb with Sales, a user who writes `record` configurations only (the role aftersales):
      `build` is 403 `configuration_build_not_permitted`, a configuration another host holds 403
      `configuration_held_by_another_host` — no «Konfiguration bearbeiten» on stock or deals, and
      the PATCH does not check its host, so the fence is here."""

    holds_sales = _holds_sales(principal)
    if holds_sales and may_write(
        "configurations", roles=principal.roles, is_dealer_manager=principal.is_dealer_manager
    ):
        return
    held = db is not None and configuration_id is not None and held_by_another_host(db, configuration_id)
    if not holds_sales and (ConfigurationMode.BUILD in modes or held):
        raise NotFoundError("Not found.")
    if ConfigurationMode.BUILD in modes:
        raise ForbiddenError(
            "Your role writes configurations of a used car as it is (mode record) only.",
            details={"reason": "configuration_build_not_permitted"},
        )
    if held:
        raise ForbiddenError(
            "This configuration belongs to a stock car, a deal or a valuation; your role does not change it.",
            details={"reason": "configuration_held_by_another_host"},
        )


def _refuse_identity_change(db: Session, config, body: ConfigurationUpdate) -> None:
    """KAN-916 (ADR-242 (1), (4)): a configuration a workshop order or stay names is a car the workshop
    knows by its plate. The PATCH, whoever sends it, neither empties that plate (422
    `configuration_plate_required`) nor writes its VIN: that arrives through the workshop's own «VIN
    eintragen» (409 `configuration_vin_through_workshop`) and, once it is in, changes only through its
    «VIN korrigieren», which takes the car's orders along (KAN-935, ruling 234; 409
    `configuration_vin_corrected_in_workshop`). A changed plate is a plate."""

    fields = body.model_fields_set
    vin_written = "vin" in fields and (body.vin or None) != (config.vin or None)
    plate_emptied = "licence_plate" in fields and not (body.licence_plate or "").strip()
    if not (vin_written or plate_emptied) or not car_identity_kept_by_host(db, config.id):
        return
    if vin_written and config.vin:
        raise ConflictError(
            "The VIN of this car was entered on a workshop order; it is corrected there with «VIN korrigieren».",
            details={"reason": "configuration_vin_corrected_in_workshop", "field": "vin"},
        )
    if vin_written:
        raise ConflictError(
            "This car is in the workshop without its VIN; its VIN is entered on the workshop order.",
            details={"reason": "configuration_vin_through_workshop", "field": "vin"},
        )
    raise UnprocessableEntityError(
        "The workshop knows this car by its plate; the plate cannot be emptied.",
        details={"reason": "configuration_plate_required", "field": "licencePlate"},
    )


def _refuse_unnaming_a_stock_car(db: Session, config, body: ConfigurationUpdate) -> None:
    """KAN-955 (Anto, 2026-12-15): a stock car needs at least brand and model, and a configured one
    is named by its configuration (ADR-117 (2)). The PATCH, whoever sends it, empties neither on a
    configuration a stock car holds (422 `configuration_needs_brand_and_model`). A name that was
    already empty, on a car taken in before this rule, does not hold the save."""

    emptied = [
        to_camel(field)
        for field in ("brand_display_name", "model_group_name")
        if field in body.model_fields_set
        and not (getattr(body, field) or "").strip()
        and (getattr(config, field) or "").strip()
    ]
    if emptied and names_a_stock_car(db, config.id):
        raise ConfigurationNeedsBrandAndModelError(emptied)


def _refuse_vin_of_a_car_in_stock(db: Session, config, body: ConfigurationUpdate) -> None:
    """KAN-1558 (Anto's ruling 5 on KAN-1263): a VIN the PATCH writes anew on a configuration a stock car
    holds may not be another held car's (Stock's 409 `vin_already_in_stock`, naming the holder;
    ADR-NEW-1558). A VIN cleared, or sent back as it is, asks nothing: the other fields of two trade-ins of
    one car stay editable."""

    if "vin" not in body.model_fields_set or not body.vin:
        return
    if config.vin is not None and normalise_vin(config.vin) == body.vin:
        return
    ask_hosts_about_a_typed_vin(db, tenant_id=config.tenant_id, configuration_id=config.id, vin=body.vin)


def _energy_rating(db: Session, config) -> ConfigurationEnergyRatingRead | None:
    rating = energy_rating_for_configuration(
        db,
        model_variant_id=config.catalogue_variant_id,
        first_registration_year=config.first_registration_date.year if config.first_registration_date else None,
        model_year=config.model_year,
    )
    if rating is None or rating.energy_efficiency_category is None:
        return None
    return ConfigurationEnergyRatingRead(
        category=rating.energy_efficiency_category, year=rating.rating_year, source=rating.source
    )


def _energy_labels(db: Session, config) -> list[ConfigurationEnergyLabelRead]:
    return [
        ConfigurationEnergyLabelRead(
            year=label.label_year, gearbox=label.gearbox or None, category=label.energy_efficiency_category,
            label_url=label.label_url,
        )
        for label in energy_labels_for_configuration(
            db,
            model_variant_id=config.catalogue_variant_id,
            first_registration_year=config.first_registration_date.year if config.first_registration_date else None,
            model_year=config.model_year,
        )
    ]


def _catalogue_tyre_specs(db: Session, config) -> list[ConfigurationTyreSpecRead]:
    """The configuration's own Betrieb's tyre rows for its catalogue variant —
    every route reaching `_read` scopes the configuration to the caller's
    tenant, so these are never another Betrieb's licensed rows (ADR-013)."""

    if config.catalogue_variant_id is None:
        return []
    return [
        ConfigurationTyreSpecRead.model_validate(tyre, from_attributes=True)
        for tyre in stored_tyre_specs(db, tenant_id=config.tenant_id, model_variant_id=config.catalogue_variant_id)
    ]


def _unmapped_codes(db: Session, config) -> list[UnmappedCodeRead]:
    return [
        UnmappedCodeRead.model_validate(unmapped, from_attributes=True)
        for unmapped in unmapped_codes_of_configuration(db, config)
    ]


def _read(config, db: Session | None = None) -> ConfigurationRead:
    row = {c.name: getattr(config, c.name) for c in config.__table__.columns}
    return ConfigurationRead.model_validate(
        {
            **row,
            "spec": VehicleSpecBlockRead.model_validate(config, from_attributes=True),
            # KAN-1612 (ADR-468): the column holds the model's names; the API names a field as `spec` does.
            "overridden_fields": [to_camel(field) for field in config.overridden_fields or []],
            "energy_rating": _energy_rating(db, config) if db is not None else None,
            "energy_labels": _energy_labels(db, config) if db is not None else [],
            "catalogue_tyre_specs": _catalogue_tyre_specs(db, config) if db is not None else [],
            "unmapped_codes": _unmapped_codes(db, config) if db is not None else [],
            "options": [
                ConfigurationOptionRead(
                    id=o.id,
                    sequence=o.sequence,
                    variant_option_id=o.variant_option_id,
                    option_code=o.option_code,
                    description=o.description,
                    option_group=o.option_group,
                    price=o.price,
                    is_included=o.is_included,
                    is_package=o.is_package,
                    selected=o.selected,
                    equipment_features=[link.feature_value_code for link in o.equipment_feature_links],
                    descriptions=provider_texts(o),
                )
                for o in config.options
            ],
            "price_lines": [
                ConfigurationPriceLineRead(
                    kind=line.kind, code=line.code, label=line.label, price=line.price,
                    labels=ProviderTextsRead(**line.labels),
                )
                for line in configuration_host.price_lines(config)
            ],
        }
    )


@router.post("/configurations", response_model=ConfigurationRead, status_code=201)
def create_configuration(
    body: ConfigurationCreate,
    principal: Principal = Depends(require_write(_RECORD_WRITE)),
    db: Session = Depends(get_db),
):
    _require_mode_write(principal, body.mode)
    config = configuration_service.create_configuration(
        db, tenant_id=principal.tenant_id, actor_id=principal.user_id, data=body
    )
    return _read(config, db)


# Declared before `/configurations/{configuration_id}`, which would otherwise take the path.
@router.get("/configurations/vehicle-link", response_model=ConfigurationVehicleLinkRead)
def get_configuration_vehicle_link(
    vin: str,
    principal: Principal = Depends(require_write(_RECORD_WRITE)),
    db: Session = Depends(get_db),
):
    """KAN-1090 — the record a configuration carrying `vin` would be linked to on its save
    (`configuration_service.vehicle_linked_by_vin`, the save's own rule), asked by the
    configurator before the save so a `record` mileage is checked against that car's readings.
    Whoever saves a configuration may ask it (the save would tell them by its link anyway).

    The VIN is normalised as a typed one is (FR-V-15); a value that is no VIN — a pre-1981
    chassis number included, which never links a record — or one naming no record is 404, a
    read never 422. Names **no plate**. Vehicle identity is global (ADR-043), so the answer is the same for every Betrieb."""

    vehicle = configuration_service.vehicle_linked_by_vin(db, normalise_vin(vin))
    if vehicle is None:
        raise NotFoundError("No vehicle record carries this VIN.")
    return ConfigurationVehicleLinkRead(vehicle_id=vehicle.id, vehicle_number=vehicle.vehicle_number)


@router.get("/configurations/{configuration_id}", response_model=ConfigurationRead)
def get_configuration(
    configuration_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    config = configuration_service.get_configuration_or_404(
        db, tenant_id=principal.tenant_id, configuration_id=configuration_id
    )
    _require_visible(principal, config, db)
    return _read(config, db)


@router.patch("/configurations/{configuration_id}", response_model=ConfigurationRead)
def update_configuration(
    configuration_id: uuid.UUID,
    body: ConfigurationUpdate,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_RECORD_WRITE)),
    db: Session = Depends(get_db),
):
    """KAN-1558: on a configuration a car in this Betrieb's stock holds (pipeline included), a changed
    `vin` that another held car carries is refused (409 `vin_already_in_stock`, naming the holder)."""

    config = configuration_service.get_configuration_or_404(
        db, tenant_id=principal.tenant_id, configuration_id=configuration_id
    )
    _require_mode_write(principal, config.mode, body.mode, db=db, configuration_id=config.id)
    check_version(config.version, if_match, entity_name="VehicleConfiguration")
    _refuse_identity_change(db, config, body)
    _refuse_unnaming_a_stock_car(db, config, body)
    _refuse_vin_of_a_car_in_stock(db, config, body)
    config = configuration_service.update_configuration(
        db, configuration=config, actor_id=principal.user_id, data=body
    )
    return _read(config, db)


@router.post("/configurations/{configuration_id}/copy", response_model=ConfigurationRead, status_code=201)
def copy_configuration(
    configuration_id: uuid.UUID,
    principal: Principal = Depends(require_write(_RECORD_WRITE)),
    db: Session = Depends(get_db),
):
    source = configuration_service.get_configuration_or_404(
        db, tenant_id=principal.tenant_id, configuration_id=configuration_id
    )
    # A copy carries the source's whole content: what the Betrieb may not read, it may not copy.
    _require_visible(principal, source, db)
    _require_mode_write(principal, source.mode)
    copy = configuration_service.copy_configuration(db, source=source, actor_id=principal.user_id)
    return _read(copy, db)


@router.patch("/configurations/{configuration_id}/options", response_model=ConfigurationRead)
def replace_options(
    configuration_id: uuid.UUID,
    body: ConfigurationOptionsReplace,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_RECORD_WRITE)),
    db: Session = Depends(get_db),
):
    config = configuration_service.get_configuration_or_404(
        db, tenant_id=principal.tenant_id, configuration_id=configuration_id
    )
    _require_mode_write(principal, config.mode, db=db, configuration_id=config.id)
    check_version(config.version, if_match, entity_name="VehicleConfiguration")
    config = configuration_service.replace_options(
        db, configuration=config, actor_id=principal.user_id, options=body.options
    )
    return _read(config, db)


# --- C-F (KAN-10) ------------------------------------------------------------


@router.get("/vehicle-mdm/{vehicle_id}/configuration", response_model=ConfigurationRead)
def get_vehicle_configuration(
    vehicle_id: uuid.UUID,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    """FR-C-15 — Vehicle 360's Specification tab: this tenant's newest
    configuration linked to the vehicle, read-only. Contact 360 reaches it
    through the vehicle (this route), never through a contact: a
    configuration has no contact, and giving it one would compete with
    `VehicleParty`. 404 when this tenant holds none — and in a Betrieb without Sales (KAN-862:
    option 1 opened the identification and the record configuration, not Vehicle 360's tab)."""

    if not _holds_sales(principal):
        raise NotFoundError("Not found.")
    config = configuration_host.find_configuration_for_vehicle(
        db, tenant_id=principal.tenant_id, vehicle_id=vehicle_id
    )
    return _read(config, db)


@router.get("/configurations/{configuration_id}/resync", response_model=list[ResyncFieldRead])
def preview_resync(
    configuration_id: uuid.UUID,
    principal: Principal = Depends(require_write(_RECORD_WRITE)),
    db: Session = Depends(get_db),
):
    """FR-C-16 — what re-syncing from the catalogue would change, field by
    field, with the advisor's overrides marked. Changes nothing."""

    config = configuration_service.get_configuration_or_404(
        db, tenant_id=principal.tenant_id, configuration_id=configuration_id
    )
    _require_mode_write(principal, config.mode, db=db, configuration_id=config.id)
    return [
        ResyncFieldRead.model_validate({**dataclasses.asdict(f), "field": to_camel(f.field)})
        for f in configuration_host.preview_resync(db, configuration=config)
    ]


@router.patch("/configurations/{configuration_id}/resync", response_model=ConfigurationRead)
def apply_resync(
    configuration_id: uuid.UUID,
    body: ResyncRequest,
    if_match: int = Depends(require_if_match),
    principal: Principal = Depends(require_write(_RECORD_WRITE)),
    db: Session = Depends(get_db),
):
    """FR-C-16 — applies exactly the fields the advisor chose. Never
    automatic: nothing else in the system calls this."""

    config = configuration_service.get_configuration_or_404(
        db, tenant_id=principal.tenant_id, configuration_id=configuration_id
    )
    _require_mode_write(principal, config.mode, db=db, configuration_id=config.id)
    check_version(config.version, if_match, entity_name="VehicleConfiguration")
    fields = [configuration_host.resync_field_of(name) for name in body.fields]
    config = configuration_host.apply_resync(db, configuration=config, actor_id=principal.user_id, fields=fields)
    return _read(config, db)
