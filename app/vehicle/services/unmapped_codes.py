"""KAN-1604 (Anto, 2026-12-25): which coded fields are empty because Nexotec has not mapped the provider's code yet —
as opposed to a field the provider did not send, which keeps its dash.

Read from the raw codes a lookup keeps beside the variant (`VariantProviderCode`): the field is NULL and a raw code
stands for it. Nothing is written, resolved or decoded here; correcting the value stays the mapping-gap queue's
(`catalogue_admin.resolve_gap`), which fills the variants and the configurations.

Only a number leaves this module: a provider's word has its field named with no code, because a screen shows our code
number and never provider wording (ADR-044). The Euronorm never has one: the provider sends the norm itself («6d»), so
its «5» is Euro 5 and no code. A `0` is the provider's «unknown» (`identapi_parse`): nothing was sent.
"""

import re
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Final

from pydantic.alias_generators import to_camel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.vehicle.models.catalogue import ModelVariant
from app.vehicle.models.configuration import ConfigurationSource, VehicleConfiguration
from app.vehicle.models.provider import VariantProviderCode
from app.vehicle.services.catalogue_sync import CODED_VARIANT_FIELDS, MOTORCYCLE

_NUMBER: Final = re.compile(r"[0-9]+")
_SENT_AS_THE_VALUE: Final = frozenset({"emission_standard"})


@dataclass(frozen=True)
class UnmappedCode:
    field: str  # its camelCase API name
    code: str | None  # None: the provider sent a word, or the norm itself


def _empty_fields(variant: ModelVariant) -> tuple[str, ...]:
    # R-C-5: a motorcycle's `drive` is a stroke count. Its code sits under `drivetrain` while the kind itself is
    # unmapped; once the kind is known it is no drive layout anyone will map.
    skipped = "drivetrain" if variant.vehicle_kind == MOTORCYCLE else None
    return tuple(field for field in CODED_VARIANT_FIELDS if field != skipped and getattr(variant, field) is None)


def _code_number(field: str, sent: str) -> str | None:
    return sent if field not in _SENT_AS_THE_VALUE and _NUMBER.fullmatch(sent) else None


def _unmapped(db: Session, empty: Mapping[uuid.UUID, tuple[str, ...]]) -> dict[uuid.UUID, list[UnmappedCode]]:
    """The raw code behind each empty field asked for, by variant: one query, none when nothing is empty. A code
    stored under no vehicle kind is left out: it cannot be mapped and is no gap (`catalogue_sync._resolve_code`), so
    no screen may say that Nexotec will."""

    asked = {variant_id: fields for variant_id, fields in empty.items() if fields}
    if not asked:
        return {}
    rows = db.scalars(
        select(VariantProviderCode).where(
            VariantProviderCode.model_variant_id.in_(asked), VariantProviderCode.vehicle_kind != ""
        )
    ).all()
    sent: dict[uuid.UUID, dict[str, str]] = {}
    for row in sorted(rows, key=lambda row: row.provider):  # two providers' codes for one field: always the same one
        if not row.provider_code.strip("0"):
            continue
        sent.setdefault(row.model_variant_id, {}).setdefault(row.code_group, row.provider_code)
    return {
        variant_id: [
            UnmappedCode(field=to_camel(field), code=_code_number(field, codes[field]))
            for field in asked[variant_id]
            if field in codes
        ]
        for variant_id, codes in sent.items()
    }


def unmapped_codes_of_variants(db: Session, variants: Iterable[ModelVariant]) -> dict[uuid.UUID, list[UnmappedCode]]:
    """By variant id; a variant with none may be missing."""

    return _unmapped(db, {variant.id: _empty_fields(variant) for variant in variants})


def unmapped_codes_of_configuration(db: Session, configuration: VehicleConfiguration) -> list[UnmappedCode]:
    """A provider configuration's fields that are empty because its variant's code is not mapped: not one the advisor
    cleared (`overridden_fields`), and not one the variant holds by now (the re-sync offers that value)."""

    if configuration.source is not ConfigurationSource.PROVIDER or configuration.catalogue_variant_id is None:
        return []
    overridden = set(configuration.overridden_fields or [])
    empty = {f for f in CODED_VARIANT_FIELDS if getattr(configuration, f) is None and f not in overridden}
    variant = db.get(ModelVariant, configuration.catalogue_variant_id) if empty else None
    if variant is None:
        return []
    fields = tuple(field for field in _empty_fields(variant) if field in empty)
    return _unmapped(db, {variant.id: fields}).get(variant.id, [])
