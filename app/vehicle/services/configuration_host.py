"""What a host reads from a configuration (C-F / KAN-10, FR-C-12 … FR-C-16).

Hosts store a `configurationId` — an offer and a pending contract (its car
and its trade-in), a stock item, a valuation, and (by the configuration's own
`vehicle_id`) a vehicle. They never import this context's models: they read
`HostConfiguration` through `app.vehicle.public`, a plain value with the
identity, the price lines and the ADR-071 specification block, which is what
the offer freezes into its `vehicleSnapshot` (the block's third carrier).

**Lifecycle** (KAN-270, ADR-120; `configuration_retention.py`): a host that
takes a configuration publishes its own fact (`…configuration_attached`,
`inventory.stock_item.added`, `valuation.created`), and vehicle's consumers
stamp `first_taken_at`; one no host ever took is deleted 30 days after it was
created by the daily purge, which first asks each host's read-only
`referenced_configuration_ids` (indexed on Sales' four columns, KAN-563).
Accepted residual race (ADR-120): a host attaching a 30-day-old untaken
configuration in the moment the purge deletes it keeps a dangling reference,
which that host's nightly reconciliation reports.

**Which modes a host may use is decided by the host** (PRD v1.4 mode
matrix), so each host checks `HostConfiguration.mode` itself:
offer Path B `build` only · valuation `record` only · pipeline both.

Re-sync (FR-C-16) lives here too, because it is a host-triggered action on
a configuration that may already sit under a live offer: it is never
automatic, lists every field the catalogue now disagrees on, marks the
ones the advisor overrode, and applies only the fields chosen.
"""

import dataclasses
import uuid
from decimal import Decimal
from typing import Any

from pydantic.alias_generators import to_camel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.audit import record_audit_event
from app.core.errors import ConflictError, NotFoundError, UnprocessableEntityError
from app.vehicle.models.catalogue import ModelVariant
from app.vehicle.models.configuration import (
    ConfigurationMode,
    VehicleConfiguration,
    VehicleConfigurationOption,
)
from app.vehicle.models.spec_block import spec_block_as_dict
from app.vehicle.services.configuration import (
    _ALL_SPEC_FIELDS,
    _ENTITY_TYPE,
    _audit_value,
    _publish,
    copy_configuration,
    discard_configuration_copy,
    get_configuration_or_404,
)
from app.vehicle.services.host_configuration import (
    ConfigurationLabel,
    ConfigurationListingFacts,
    ConfigurationPriceLine,
    HostConfiguration,
    PriceLineKind,
)
from app.vehicle.services.vehicle_label import vehicle_label


def configuration_label(config: VehicleConfiguration) -> str:
    """The configuration's name as hosts store it: brand, model group and
    variant, each part said once (KAN-1028: «Volkswagen Golf GTI», never
    «Volkswagen Golf Golf GTI»)."""

    label = vehicle_label([config.brand_display_name, config.model_group_name, config.variant_name])
    return (label or config.catalogue_variant_label or "—")[:200]


def get_configuration_labels(
    db: Session, tenant_by_configuration: dict[uuid.UUID, uuid.UUID]
) -> dict[uuid.UUID, ConfigurationLabel]:
    """KAN-534 — the current label of each configuration named (KAN-1310:
    with its exterior colour and its canonical body code), read only in
    the Betrieb its host says it belongs to (`configuration id -> tenant id`):
    a configuration of another Betrieb is absent, as is an id naming nothing.
    The caller passes the tenant its own host row carries — the same trust
    model as `get_configuration_for_host(tenant_id=…)`; the function never
    answers across Betriebe on its own. One SELECT, read only."""

    if not tenant_by_configuration:
        return {}
    rows = db.scalars(
        select(VehicleConfiguration).where(VehicleConfiguration.id.in_(list(tenant_by_configuration)))
    ).all()
    return {
        row.id: ConfigurationLabel(
            tenant_id=row.tenant_id,
            label=configuration_label(row),
            licence_plate=row.licence_plate,
            exterior_colour=row.exterior_colour,
            body_style=row.body_style,
        )
        for row in rows
        if tenant_by_configuration.get(row.id) == row.tenant_id
    }


def get_configuration_listing_facts(
    db: Session, tenant_by_configuration: dict[uuid.UUID, uuid.UUID]
) -> dict[uuid.UUID, ConfigurationListingFacts]:
    """KAN-925 — what a marketplace listing names about each configuration
    (`configuration id -> tenant id`), read only in the Betrieb its host row
    names, the same trust model as `get_configuration_labels`: another
    Betrieb's configuration, or an id naming nothing, is absent. One SELECT
    for the configurations and one per relationship level (selectinload),
    however many are named — never a query per car. Read only."""

    if not tenant_by_configuration:
        return {}
    rows = db.scalars(
        select(VehicleConfiguration)
        .options(
            selectinload(VehicleConfiguration.options).selectinload(
                VehicleConfigurationOption.equipment_feature_links
            )
        )
        .where(VehicleConfiguration.id.in_(list(tenant_by_configuration)))
    ).all()
    return {
        row.id: ConfigurationListingFacts(
            tenant_id=row.tenant_id,
            brand=row.brand_display_name or None,
            model=row.model_group_name or None,
            variant=row.variant_name or None,
            vehicle_kind=row.vehicle_kind,
            model_year=row.model_year,
            equipment_features=tuple(
                sorted(
                    {
                        link.feature_value_code
                        for option in row.options
                        if option.selected
                        for link in option.equipment_feature_links
                    }
                )
            ),
        )
        for row in rows
        if tenant_by_configuration.get(row.id) == row.tenant_id
    }


def _texts(option) -> dict[str, str]:
    """KAN-595 — the option's provider texts by language, the empty ones left out."""

    texts = {
        "de": option.description_de,
        "fr": option.description_fr,
        "it": option.description_it,
        "en": option.description_en,
    }
    return {language: text for language, text in texts.items() if text}


def price_lines(config: VehicleConfiguration) -> list[ConfigurationPriceLine]:
    """What a `build` configuration costs on top of its variant: each selected option with a
    price, not included, then the exterior colour, interior colour and wheels surcharges that
    are not zero (credits included). A `record` configuration has none: its prices are the
    catalogue's, not what was paid. The one rule: a host's snapshot itemises these lines
    (Sales' factory options), and the configuration read carries them as `priceLines` (the
    car page's «Bestellte Konfiguration», KAN-1265 PR 9b; ADR-417)."""

    if config.mode != ConfigurationMode.BUILD:
        return []
    lines = [
        ConfigurationPriceLine(kind="option", code=o.option_code, label=o.description, price=o.price, labels=_texts(o))
        for o in sorted(config.options, key=lambda o: (o.sequence, o.id))
        if o.selected and o.price is not None and not o.is_included
    ]
    surcharges: tuple[tuple[PriceLineKind, str | None, Decimal | None], ...] = (
        ("exterior_colour", config.exterior_colour, config.exterior_colour_surcharge),
        ("interior_colour", config.interior_colour, config.interior_colour_surcharge),
        ("wheels", config.wheels, config.wheels_surcharge),
    )
    for kind, label, price in surcharges:
        if price is not None and price != 0 and label:
            lines.append(ConfigurationPriceLine(kind=kind, code=None, label=label, price=price))
    return lines


def get_configuration_for_host(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID
) -> HostConfiguration:
    """404 for another tenant's configuration (rule 7)."""

    config = get_configuration_or_404(db, tenant_id=tenant_id, configuration_id=configuration_id)
    return _host_view(config)


def copy_configuration_for_host(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, actor_id: uuid.UUID | None
) -> HostConfiguration:
    """FR-C-11 / KAN-188 — the configurator's half of Sales' Save-and-copy
    (ADR-063): a new configuration with the source's content, so an edit on
    the copying host never reaches the source's host. 404 for another
    tenant's configuration (rule 7). Commits its own transaction (ADR-047);
    `discard_host_configuration_copy` is the compensating action."""

    source = get_configuration_or_404(db, tenant_id=tenant_id, configuration_id=configuration_id)
    return _host_view(copy_configuration(db, source=source, actor_id=actor_id))


def discard_host_configuration_copy(
    db: Session, *, tenant_id: uuid.UUID, configuration_id: uuid.UUID, actor_id: uuid.UUID | None
) -> None:
    """KAN-188 — undoes `copy_configuration_for_host` when the host's own
    write failed. Commits its own transaction (ADR-047)."""

    configuration = get_configuration_or_404(db, tenant_id=tenant_id, configuration_id=configuration_id)
    discard_configuration_copy(db, configuration=configuration, actor_id=actor_id)


def _host_view(config: VehicleConfiguration) -> HostConfiguration:
    return HostConfiguration(
        id=config.id,
        version=config.version,
        mode=config.mode.value,
        source=config.source.value,
        catalogue_match_status=config.catalogue_match_status.value,
        label=configuration_label(config),
        brand_display_name=config.brand_display_name,
        model_group_name=config.model_group_name,
        variant_name=config.variant_name,
        vin=config.vin,
        licence_plate=config.licence_plate,
        first_registration_date=config.first_registration_date,
        mileage_km=config.mileage_km,
        vehicle_id=config.vehicle_id,
        base_price=config.base_price,
        base_price_year=config.base_price_year,
        price_lines=price_lines(config),
        exterior_colour=config.exterior_colour,
        spec={
            **{k: _audit_value(v) for k, v in spec_block_as_dict(config).items()},
            "vehicleKind": config.vehicle_kind,
            "fuelType": config.fuel_type,
            "bodyStyle": config.body_style,
            "drivetrain": config.drivetrain,
            "transmission": config.transmission,
        },
    )


def find_configuration_for_vehicle(
    db: Session, *, tenant_id: uuid.UUID, vehicle_id: uuid.UUID
) -> VehicleConfiguration:
    """FR-C-15 — the configuration Vehicle 360's Specification tab renders:
    this tenant's newest configuration linked to the vehicle. 404 when the
    tenant holds none (a configuration is tenant-private, ADR-013)."""

    config_id = db.scalar(
        select(VehicleConfiguration.id)
        .where(VehicleConfiguration.tenant_id == tenant_id, VehicleConfiguration.vehicle_id == vehicle_id)
        .order_by(VehicleConfiguration.created_at.desc(), VehicleConfiguration.id.desc())
        .limit(1)
    )
    if config_id is None:
        raise NotFoundError(f"No configuration is linked to vehicle {vehicle_id}.")
    return get_configuration_or_404(db, tenant_id=tenant_id, configuration_id=config_id)


# --- FR-C-16 re-sync ---------------------------------------------------------

_FIELD_BY_API_NAME = {to_camel(field): field for field in _ALL_SPEC_FIELDS}


@dataclasses.dataclass(frozen=True)
class ResyncField:
    field: str
    current: Any
    catalogue: Any
    overridden: bool


def resync_field_of(api_name: str) -> str:
    """The model's name of a field the API names (`weightEmptyKg` → `weight_empty_kg`; KAN-1612). Any other name
    comes back as it was sent: a model's own name is taken (a page loaded before KAN-1612 sends it), and
    `apply_resync` refuses the rest by the name the caller knows."""

    return _FIELD_BY_API_NAME.get(api_name, api_name)


def _catalogue_variant_or_409(db: Session, config: VehicleConfiguration) -> ModelVariant:
    if config.catalogue_variant_id is None:
        raise ConflictError(
            "A configuration with no catalogue variant cannot be re-synced.",
            details={"reason": "no_catalogue_variant"},
        )
    variant = db.get(ModelVariant, config.catalogue_variant_id)
    if variant is None:
        raise ConflictError(
            "The configuration's catalogue variant no longer exists.", details={"reason": "catalogue_variant_missing"}
        )
    return variant


def preview_resync(db: Session, *, configuration: VehicleConfiguration) -> list[ResyncField]:
    """Every spec field on which the catalogue now disagrees. Reads only."""

    variant = _catalogue_variant_or_409(db, configuration)
    overridden = set(configuration.overridden_fields or [])
    return [
        ResyncField(
            field=field,
            current=_audit_value(getattr(configuration, field)),
            catalogue=_audit_value(getattr(variant, field)),
            overridden=field in overridden,
        )
        for field in _ALL_SPEC_FIELDS
        if getattr(configuration, field) != getattr(variant, field)
    ]


def apply_resync(
    db: Session, *, configuration: VehicleConfiguration, actor_id: uuid.UUID, fields: list[str]
) -> VehicleConfiguration:
    """Copies exactly the chosen fields from the catalogue variant. A field
    not chosen keeps its value — overridden or not. A chosen field is no
    longer overridden: it now equals the catalogue again. Never called by
    anything but an advisor's explicit request."""

    if not fields:
        raise UnprocessableEntityError("Choose at least one field to re-sync.", details={"reason": "no_fields"})
    unknown = sorted(set(fields) - set(_ALL_SPEC_FIELDS))
    if unknown:
        raise UnprocessableEntityError(
            "Unknown specification fields.", details={"reason": "unknown_fields", "fields": unknown}
        )
    variant = _catalogue_variant_or_409(db, configuration)

    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for field in dict.fromkeys(fields):
        current, catalogue = getattr(configuration, field), getattr(variant, field)
        if current == catalogue:
            continue
        before[to_camel(field)] = _audit_value(current)
        after[to_camel(field)] = _audit_value(catalogue)
        setattr(configuration, field, catalogue)
    chosen = set(fields)
    configuration.overridden_fields = [f for f in (configuration.overridden_fields or []) if f not in chosen]
    configuration.updated_by = actor_id
    configuration.version += 1
    db.flush()

    record_audit_event(
        db,
        entity_type=_ENTITY_TYPE,
        entity_id=configuration.id,
        tenant_id=configuration.tenant_id,
        action="resync",
        actor_id=actor_id,
        before=before or None,
        after=after or None,
    )
    _publish(db, configuration, "configuration.updated")
    db.commit()
    return get_configuration_or_404(db, tenant_id=configuration.tenant_id, configuration_id=configuration.id)
