"""Catalogue reads that cross the variant ↔ Typenschein many-to-many.

The forward direction (a variant's Typenscheine) is a plain relationship
walk; this module is where the *reverse* direction lives — the lookup
FR-C-02 step 4 renders its picker from: a Typenschein resolves to 1..n
model variants, never a guess.

It also answers a spread of the stored variants built through a span of
months, as ids (`variants_across_brands`), for the staging test Betrieb's
sample cars.
"""

import datetime as dt
import uuid
from dataclasses import dataclass

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.text_collation import TextSortKey
from app.vehicle.models.catalogue import Brand, ModelGroup, ModelVariant, TypeApproval, VariantTypeApproval


def find_model_variants_by_type_approval(db: Session, type_approval_number: str) -> list[ModelVariant]:
    """Every model variant homologated under this Typenschein.

    Returns 0..n variants. `type_approval_number` is not unique, so more
    than one `TypeApproval` row may carry it; the join fans out over all of
    them, and each variant is returned once. Order is stable by variant name
    then id so a picker renders deterministically.
    """

    homologated = (
        select(VariantTypeApproval.model_variant_id)
        .join(TypeApproval, TypeApproval.id == VariantTypeApproval.type_approval_id)
        .where(TypeApproval.type_approval_number == type_approval_number)
    )
    # A semi-join, not a DISTINCT: Postgres refuses `SELECT DISTINCT … ORDER BY name COLLATE …`
    # (the collated key is not in the select list), and the name sorts under the collation
    # like every other word column (KAN-769, ADR-190).
    stmt = (
        select(ModelVariant)
        .where(ModelVariant.id.in_(homologated))
        .order_by(TextSortKey(ModelVariant.name), ModelVariant.id)
    )
    return list(db.scalars(stmt).all())


@dataclass(frozen=True)
class CatalogueVariantPick:
    """A stored catalogue variant as its id and the ids of its model group and brand, and nothing else
    of it: no name, no figure."""

    variant_id: uuid.UUID
    model_group_id: uuid.UUID
    brand_id: uuid.UUID


def _month(day: dt.date) -> int:
    return day.year * 100 + day.month


def variants_across_brands(
    db: Session, *, vehicle_kind: str, built_from: dt.date, built_until: dt.date
) -> list[CatalogueVariantPick]:
    """One stored variant of each model group of `vehicle_kind` built in every month from `built_from`
    to `built_until`, the brands taken in turn: brand and group in name order, and in each group a
    variant with a list price before one without, then by name, then id, so the same catalogue gives
    the same list. Built in those months: its production window (`production_from`/`production_to`,
    YYYYMM; no end = still built) began by `built_from`'s month and lasts to `built_until`'s at least,
    or, where the catalogue states no window, its model years cover both years; a variant stating
    neither is not given. Asked for one day, it is the variants built on it; asked from a day to today,
    the ones built by then and still built. Variant master data is global (ADR-013, ADR-075), so no
    tenant is asked and no provider is called; ids only, so no provider-derived name or figure leaves
    vehicle (KAN-962, the staging test Betrieb's sample cars; ADR-310 as amended)."""

    if built_from > built_until:
        raise ValueError("built_from lies after built_until")
    by_window = and_(
        ModelVariant.production_from.is_not(None),
        ModelVariant.production_from <= _month(built_from),
        or_(ModelVariant.production_to.is_(None), ModelVariant.production_to >= _month(built_until)),
    )
    by_model_years = and_(
        ModelVariant.production_from.is_(None),
        ModelVariant.model_year_from.is_not(None),
        ModelVariant.model_year_from <= built_from.year,
        or_(ModelVariant.model_year_to.is_(None), ModelVariant.model_year_to >= built_until.year),
    )
    place = (
        func.row_number()
        .over(
            partition_by=ModelVariant.model_group_id,
            order_by=(ModelVariant.base_price.is_(None), TextSortKey(ModelVariant.name), ModelVariant.id),
        )
        .label("place")
    )
    firsts = (
        select(ModelVariant.id.label("variant_id"), ModelVariant.model_group_id, place)
        .where(ModelVariant.vehicle_kind == vehicle_kind, or_(by_window, by_model_years))
        .subquery()
    )
    rows = db.execute(
        select(firsts.c.variant_id, ModelGroup.id, Brand.id)
        .join(ModelGroup, ModelGroup.id == firsts.c.model_group_id)
        .join(Brand, Brand.id == ModelGroup.brand_id)
        .where(firsts.c.place == 1)
        .order_by(TextSortKey(Brand.display_name), Brand.id, TextSortKey(ModelGroup.name), ModelGroup.id)
    ).all()
    by_brand: dict[uuid.UUID, list[CatalogueVariantPick]] = {}
    for variant_id, group_id, brand_id in rows:
        by_brand.setdefault(brand_id, []).append(CatalogueVariantPick(variant_id, group_id, brand_id))
    turns = list(by_brand.values())
    return [brand[i] for i in range(max(map(len, turns), default=0)) for brand in turns if i < len(brand)]
