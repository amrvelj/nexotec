"""Catalogue reads that cross the variant ↔ Typenschein many-to-many.

The forward direction (a variant's Typenscheine) is a plain relationship
walk; this module is where the *reverse* direction lives — the lookup
FR-C-02 step 4 renders its picker from: a Typenschein resolves to 1..n
model variants, never a guess.

It also answers a spread of the stored variants as ids and model years
(`variants_across_brands`), for the staging test Betrieb's sample cars.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import func, or_, select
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
    """A stored catalogue variant as its id and model years, and nothing else of it: no name."""

    variant_id: uuid.UUID
    model_year_from: int | None
    model_year_to: int | None


def variants_across_brands(db: Session, *, vehicle_kind: str, begun_by_year: int) -> list[CatalogueVariantPick]:
    """The first stored variant of each model group of `vehicle_kind` whose model years have begun by
    `begun_by_year` (or are not stated), the brands taken in turn: brand, group and variant each in
    name order, then id, so the same catalogue gives the same list. Variant master data is global
    (ADR-013, ADR-075), so no tenant is asked and no provider is called; ids and years only, so no
    provider-derived name leaves vehicle (KAN-962 PR-4, the staging test Betrieb's sample cars;
    ADR-310 as amended)."""

    place = (
        func.row_number()
        .over(partition_by=ModelVariant.model_group_id, order_by=(TextSortKey(ModelVariant.name), ModelVariant.id))
        .label("place")
    )
    firsts = (
        select(
            ModelVariant.id.label("variant_id"),
            ModelVariant.model_year_from,
            ModelVariant.model_year_to,
            ModelVariant.model_group_id,
            place,
        )
        .where(
            ModelVariant.vehicle_kind == vehicle_kind,
            or_(ModelVariant.model_year_from.is_(None), ModelVariant.model_year_from <= begun_by_year),
        )
        .subquery()
    )
    rows = db.execute(
        select(firsts.c.variant_id, firsts.c.model_year_from, firsts.c.model_year_to, Brand.id)
        .join(ModelGroup, ModelGroup.id == firsts.c.model_group_id)
        .join(Brand, Brand.id == ModelGroup.brand_id)
        .where(firsts.c.place == 1)
        .order_by(TextSortKey(Brand.display_name), Brand.id, TextSortKey(ModelGroup.name), ModelGroup.id)
    ).all()
    by_brand: dict[uuid.UUID, list[CatalogueVariantPick]] = {}
    for variant_id, year_from, year_to, brand_id in rows:
        by_brand.setdefault(brand_id, []).append(CatalogueVariantPick(variant_id, year_from, year_to))
    turns = list(by_brand.values())
    return [brand[i] for i in range(max(map(len, turns), default=0)) for brand in turns if i < len(brand)]
