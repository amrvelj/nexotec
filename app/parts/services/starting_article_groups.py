"""Nexotec's starting set of article groups (KAN-963; Aftersales build slice 2, rulings 213
and 219, check 209; section 3.1 «Article groups»).

When a Betrieb first holds Aftersales, Parts copies seven article groups into its list, so the
first article has a group to name: Ersatzteile, Verschleissteile, Reifen und Räder, Öle und
Flüssigkeiten, Batterien und Elektrik, Zubehör, Kleinmaterial. **Names only** — no markup and
no tick (ruling 219; a database check keeps a sample free of both). Once copied a group is
the Betrieb's own row: it renames, adds and deletes groups and sets markup and ticks itself.
Each is Nexotec's sample until the Betrieb changes or confirms it and follows the Betrieb's
correspondence language until then (ruling 174, as the units — ruling 202).

**«Ersatzteile» is the default** (ruling 219): a new article proposes it. The copy makes it
the Betrieb's default group **unless the manager chose another** («Als Standard festlegen»,
`default_chosen`) — a choice is never overridden; a default that only happened (the first
group a Betrieb created, say between the grant and the copy) gives way. Where the Betrieb
already had a group of that name, the seed entry is skipped (as every name already in use is)
and the Betrieb's own group of that name becomes the default.
The Betrieb moves the default (`master_data.make_default`); the default is deleted only after
another group was made the default, so there always is one while there are groups (section
10).

Copied once per Betrieb, ever — the engine and its marker: `starting_sets.py`.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.i18n import SwissLanguage
from app.core.text_fold import fold_name
from app.parts.models.master_data import ArticleGroup
from app.parts.services import starting_sets
from app.parts.services.master_data import ARTICLE_GROUPS, default_article_group, move_default
from app.parts.services.starting_sets import SeedEntry, SeedSet

EDITION = "2026-12"
SET_CODE = "article_groups"
# The group a new article proposes (ruling 219).
DEFAULT_CODE = "article_group.spare_parts"

DE, FR, IT, EN = SwissLanguage.DE, SwissLanguage.FR, SwissLanguage.IT, SwissLanguage.EN


def _group(code: str, *, de: str, fr: str, it: str, en: str) -> SeedEntry:
    return SeedEntry(code=code, names={DE: de, FR: fr, IT: it, EN: en})


# Ruling 219, in Anto's order. Names only.
GROUPS_OF_THE_SET: tuple[SeedEntry, ...] = (
    _group(DEFAULT_CODE, de="Ersatzteile", fr="Pièces de rechange", it="Ricambi", en="Spare parts"),
    _group(
        "article_group.wear_parts",
        de="Verschleissteile",
        fr="Pièces d'usure",
        it="Parti soggette a usura",
        en="Wear parts",
    ),
    _group(
        "article_group.tyres_and_wheels",
        de="Reifen und Räder",
        fr="Pneus et roues",
        it="Pneumatici e ruote",
        en="Tyres and wheels",
    ),
    _group(
        "article_group.oils_and_fluids",
        de="Öle und Flüssigkeiten",
        fr="Huiles et liquides",
        it="Oli e liquidi",
        en="Oils and fluids",
    ),
    _group(
        "article_group.batteries_and_electrics",
        de="Batterien und Elektrik",
        fr="Batteries et électricité",
        it="Batterie e impianto elettrico",
        en="Batteries and electrics",
    ),
    _group("article_group.accessories", de="Zubehör", fr="Accessoires", it="Accessori", en="Accessories"),
    _group("article_group.sundries", de="Kleinmaterial", fr="Petit matériel", it="Materiale minuto", en="Sundries"),
)

THE_SET = SeedSet(
    code=SET_CODE,
    spec=ARTICLE_GROUPS,
    edition=EDITION,
    entries=GROUPS_OF_THE_SET,
    audit_key="articleGroups",
    copied_because=(
        "Rulings 213 and 219: Nexotec's starting set of article groups, copied when the business first held Aftersales"
    ),
    renamed_because=(
        "KAN-841's rule: the business's correspondence language changed; its untouched article-group samples follow it"
    ),
)


def copy_starting_article_groups(db: Session, *, dealership_id: uuid.UUID, source_event_id: uuid.UUID | None) -> bool:
    """Copies the starting set into the Betrieb's article groups, once ever, and makes
    «Ersatzteile» the default unless the manager chose another (`default_chosen`). True when
    this call copied it, False when the marker says it was copied before. Adds and flushes; the
    caller commits."""

    copied = starting_sets.copy_set(db, THE_SET, dealership_id=dealership_id)
    if copied is None:
        return False
    current = default_article_group(db, dealership_id=dealership_id)
    made_default: ArticleGroup | None = None
    if current is None or not current.default_chosen:
        # The seed row, or the Betrieb's own group of that name, which the copy left alone.
        made_default = copied.rows.get(DEFAULT_CODE)
        written_now = made_default is not None
        if made_default is None:
            name = next(seed for seed in GROUPS_OF_THE_SET if seed.code == DEFAULT_CODE).names[copied.language]
            made_default = db.scalar(
                select(ArticleGroup)
                .where(ArticleGroup.tenant_id == dealership_id, ArticleGroup.name_key == fold_name(name))
                .with_for_update()
            )
        if made_default is not None:
            move_default(
                db,
                dealership_id=dealership_id,
                to=made_default,
                actor_id=None,
                chosen=False,
                reason="Ruling 219: «Ersatzteile» is the default group unless the business chose another",
                written_now=written_now,
            )
    starting_sets.record_copy(
        db,
        THE_SET,
        copied,
        dealership_id=dealership_id,
        source_event_id=source_event_id,
        also={"defaultArticleGroupId": str(default.id) if (default := made_default or current) is not None else None},
    )
    return True


def rename_samples(db: Session, *, dealership_id: uuid.UUID, source_event_id: uuid.UUID | None) -> bool:
    return starting_sets.rename_set_samples(db, THE_SET, dealership_id=dealership_id, source_event_id=source_event_id)
