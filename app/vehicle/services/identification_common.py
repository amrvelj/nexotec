"""What the identification rungs share, split from `identification.py`
(KAN-670, a pure move): the candidate builders, the vehicle-mdm hit, the one
place a rung asks the provider (`_ask_provider`, through the gateway), the
store and merge of seen variants, and the Typenschein rung — which the
registered-vehicle rungs fall back to.

Imports `identification_types.py`; `identification_registered.py` and
`identification.py` import this module. Nothing here writes `vehicle-mdm`
(ADR-070).
"""

import dataclasses
import datetime as dt
import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.integration.public import (
    ProviderGatewayError,
    ProviderNotEntitledError,
    VariantMasterData,
    call_capability,
    get_entitlement,
)
from app.vehicle.models.catalogue import ModelVariant, VariantPrice
from app.vehicle.models.configuration import ConfigurationMatchMethod, VehicleConfiguration
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services import catalogue_tree
from app.vehicle.services.catalogue import find_model_variants_by_type_approval
from app.vehicle.services.catalogue_sync import (
    find_enabled_vehicle_data_connection,
    store_seen_variants,
)
from app.vehicle.services.catalogue_tree import brand_key
from app.vehicle.services.identification_types import (
    _IDENT_ENTITLEMENT,
    _TYPENSCHEIN_CALL_LABEL,
    ExistingVehicle,
    IdentificationNote,
    IdentificationOutcome,
    IdentificationResult,
    IdentifierKind,
    ObservedIdentity,
    VariantCandidate,
)

logger = logging.getLogger(__name__)


def _candidate(db: Session, variant: ModelVariant, *, first_registration_date: dt.date | None) -> VariantCandidate:
    new_price_for_year = None
    if first_registration_date is not None:
        new_price_for_year = db.scalar(
            select(VariantPrice.new_price).where(
                VariantPrice.model_variant_id == variant.id,
                VariantPrice.model_year == first_registration_date.year,
            )
        )
    return VariantCandidate(
        catalogue_variant_id=variant.id,
        brand_display_name=variant.brand_display_name,
        model_group_name=variant.model_group_name,
        variant_name=variant.name,
        trim_name=variant.trim_name,
        model_year_from=variant.model_year_from,
        model_year_to=variant.model_year_to,
        ps=variant.ps,
        kw=variant.kw,
        base_price=variant.base_price,
        base_price_year=variant.base_price_year,
        new_price_for_year=new_price_for_year,
    )


def _named_candidate(
    db: Session, model_variant_id: uuid.UUID | None, *, first_registration_date: dt.date | None
) -> "VariantCandidate | None":
    """The candidate for the stored variant a record named (KAN-592), or None
    when it named none or the catalogue no longer holds it."""

    variant = db.get(ModelVariant, model_variant_id) if model_variant_id is not None else None
    return _candidate(db, variant, first_registration_date=first_registration_date) if variant is not None else None


def _reusable_configuration_id(db: Session, *, tenant_id: uuid.UUID, vehicle_id: uuid.UUID) -> uuid.UUID | None:
    return db.scalar(
        select(VehicleConfiguration.id)
        .where(VehicleConfiguration.tenant_id == tenant_id, VehicleConfiguration.vehicle_id == vehicle_id)
        .order_by(VehicleConfiguration.created_at.desc(), VehicleConfiguration.id.desc())
        .limit(1)
    )


def _existing_vehicle_result(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    vehicle: VehicleMdm,
    kind: IdentifierKind,
    match_method: ConfigurationMatchMethod,
    observed: ObservedIdentity,
) -> IdentificationResult:
    variants = []
    if vehicle.catalogue_variant is not None:
        variants = [_candidate(db, vehicle.catalogue_variant, first_registration_date=vehicle.first_registration_date)]
    return IdentificationResult(
        kind=kind,
        match_method=match_method,
        outcome=IdentificationOutcome.EXISTING_VEHICLE,
        observed=dataclasses.replace(
            observed,
            vin=vehicle.vin,
            stammnummer=vehicle.stammnummer or observed.stammnummer,
            type_approval_number=vehicle.type_approval_number or observed.type_approval_number,
            first_registration_date=vehicle.first_registration_date or observed.first_registration_date,
        ),
        existing_vehicle=ExistingVehicle(
            vehicle_id=vehicle.id,
            vehicle_number=vehicle.vehicle_number,
            vin=vehicle.vin,
            catalogue_variant_id=vehicle.catalogue_variant_id,
            reusable_configuration_id=_reusable_configuration_id(db, tenant_id=tenant_id, vehicle_id=vehicle.id),
        ),
        variants=variants,
    )


@dataclasses.dataclass(frozen=True)
class _ProviderAnswer:
    """One rung's provider call: `value` when the call was made and answered,
    else `None` with the note that says why (no connection, not entitled,
    refused, unavailable). `asked`: a request went out, answered or not."""

    value: Any
    provider_code: str | None
    notes: list[IdentificationNote]
    asked: bool = True

    @property
    def answered(self) -> bool:
        return self.value is not None


def _ask_provider(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    label: str,
    purpose: str,
    call,
    not_entitled_note: IdentificationNote = IdentificationNote.PROVIDER_NOT_ENTITLED,
    refused_note: IdentificationNote = IdentificationNote.PROVIDER_REFUSED,
    failed_note: IdentificationNote = IdentificationNote.PROVIDER_UNAVAILABLE,
) -> _ProviderAnswer:
    """One identAPI operation on the tenant's connection. A rung that cannot
    be asked (no connection, the option not granted), that the provider
    refuses (its 403) or that fails (a transport error, a timeout) falls
    through with a note, never an error — the counter keeps working on what we
    hold. `not_entitled_note` is said only when nothing was sent,
    `refused_note` only of a request that was (KAN-933)."""

    found = find_enabled_vehicle_data_connection(db, tenant_id=tenant_id)
    if found is None:
        return _ProviderAnswer(None, None, [IdentificationNote.NO_PROVIDER_CONNECTION], asked=False)
    connection, provider_code = found
    entitlement = get_entitlement(db, connection=connection, capability_code=_IDENT_ENTITLEMENT)
    if entitlement is not None and not entitlement.granted:
        return _ProviderAnswer(None, provider_code, [not_entitled_note], asked=False)
    try:
        with call_capability(db, connection=connection, capability=label, actor_id=actor_id, purpose=purpose) as adapter:
            value = call(adapter)
    except ProviderNotEntitledError:
        return _ProviderAnswer(None, provider_code, [refused_note])
    except (ProviderGatewayError, KeyError):
        logger.warning("%s lookup failed", label, exc_info=True)
        return _ProviderAnswer(None, provider_code, [failed_note])
    return _ProviderAnswer(value, provider_code, [])


def _store_variants(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    provider_code: str,
    masters: list[VariantMasterData],
) -> list[ModelVariant]:
    """Every variant a rung returned, stored as master data (ADR-075) — the
    catalogue's own `store_seen_variants`, shared with the live browse — after
    the brand tree that gives a discontinued version its generation's end is
    made sure of (`ensure_generation_tree`, KAN-1289)."""

    ensure_generation_tree(db, tenant_id=tenant_id, actor_id=actor_id, provider_code=provider_code, masters=masters)
    return store_seen_variants(db, provider_code=provider_code, masters=masters)


def ensure_generation_tree(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    provider_code: str,
    masters: list[VariantMasterData],
) -> None:
    """KAN-1289 (Anto, 2026-12-21, «Fetch the tree»): the identAPI's answer
    names a version's own end only, and its generation's end is read from the
    stored brand tree (`catalogue_tree.stored_end_year`, KAN-1283). Before an
    identified variant with no end of its own is stored, its brand's tree is
    made sure of: `catalogue_tree.ensure_tree` — no request while it is fresh,
    one when it is absent or stale, the browse's own claim and lock.

    One request at most (guard 5, `vehicle-catalogue.md`): the masters without
    an end must share one vehicle type and one brand, else none is asked and
    their ends fill on a later browse. A Betrieb whose catalogue option is not
    granted asks nothing. A failed or refused fetch never fails the
    identification: the end stays empty, as without the tree, and the next
    identification waits before asking again (`identification_may_ask`: 15
    minutes after a failure, a day after this connection's own refusal)."""

    open_ended = [
        master for master in masters
        if master.model_year_to is None and master.vehicle_kind_code and brand_key(master.brand_display_name)
    ]
    scopes = {(master.vehicle_kind_code, brand_key(master.brand_display_name)) for master in open_ended}
    if len(scopes) != 1:
        return
    found = find_enabled_vehicle_data_connection(db, tenant_id=tenant_id)
    if found is None or found[1] != provider_code:
        return
    connection = found[0]
    entitlement = get_entitlement(db, connection=connection, capability_code=_IDENT_ENTITLEMENT)
    if entitlement is not None and not entitlement.granted:
        return
    master = open_ended[0]
    if not catalogue_tree.identification_may_ask(
        db, connection=connection, provider_code=provider_code, vehicle_kind_code=master.vehicle_kind_code,
        brand=master.brand_display_name,
    ):
        return
    try:
        catalogue_tree.ensure_tree(
            db, connection=connection, provider_code=provider_code, actor_id=actor_id,
            vehicle_kind_code=master.vehicle_kind_code, brand=master.brand_display_name,
        )
    except Exception as exc:  # noqa: BLE001 - the identification goes on without the tree
        db.rollback()
        logger.warning("brand tree for an identification not stored: %s", type(exc).__name__)


def _merge_candidates(
    db: Session, *, live: list[ModelVariant], stored: list[ModelVariant], first_registration_date: dt.date | None
) -> list[VariantCandidate]:
    seen: set[uuid.UUID] = set()
    candidates: list[VariantCandidate] = []
    for variant in [*live, *stored]:
        if variant.id in seen:
            continue
        seen.add(variant.id)
        candidates.append(_candidate(db, variant, first_registration_date=first_registration_date))
    return candidates


def _typenschein_result(
    db: Session,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    kind: IdentifierKind,
    match_method: ConfigurationMatchMethod,
    type_approval_number: str,
    observed: ObservedIdentity,
    notes: list[IdentificationNote],
    prefer_stored: bool = False,
) -> IdentificationResult:
    """Step 4: the live Typenschein lookup (one provider page), merged with
    what is stored for the number. 1..n variants; several are a picker.
    `prefer_stored` (a plate-cache hit): the stored variants answer without
    a call, and the provider is asked only when none are stored — a repeated
    plate within 30 days otherwise makes no call (KAN-42 exit criterion 5).
    Once it was asked, the answer no longer says «not billed again»."""

    stored = find_model_variants_by_type_approval(db, type_approval_number)
    live: list[ModelVariant] = []
    provider_notes: list[IdentificationNote] = []
    if not (prefer_stored and stored):
        answer = _ask_provider(
            db, tenant_id=tenant_id, actor_id=actor_id, label=_TYPENSCHEIN_CALL_LABEL, purpose="identify_typenschein",
            call=lambda adapter: adapter.find_variants_by_type_approval(type_approval_number),
        )
        provider_notes = answer.notes
        if answer.asked:
            notes = [note for note in notes if note is not IdentificationNote.PLATE_CACHE_HIT]
        if answer.answered and answer.provider_code is not None:
            live = _store_variants(
                db, tenant_id=tenant_id, actor_id=actor_id, provider_code=answer.provider_code,
                masters=list(answer.value),
            )
            if live:
                stored = find_model_variants_by_type_approval(db, type_approval_number)
    variants = _merge_candidates(db, live=live, stored=stored, first_registration_date=observed.first_registration_date)
    return IdentificationResult(
        kind=kind,
        match_method=match_method,
        outcome=IdentificationOutcome.VARIANTS if variants else IdentificationOutcome.NONE,
        observed=dataclasses.replace(observed, type_approval_number=type_approval_number),
        variants=variants,
        best_match_available=len(variants) != 1,
        notes=[*notes, *provider_notes],
    )
