"""Nexotec's starting set of units (KAN-963; Aftersales build slice 2, ruling 196 and check
201; ADR-222's pattern).

When a Betrieb first holds Aftersales, Parts copies five units into its list, so the first
article has a unit to name: Stück, Satz, Liter, Meter, Gramm. Once copied a unit is the
Betrieb's own row: it renames, adds and removes (ruling 196).

**Nexotec ships no figure** (section 5): an entry has its names and «takes decimals» —
pieces and sets do not, litres, metres and grams do (decision 189) — and nothing else.

How an entry is written:

- `name` in the Betrieb's default correspondence language, the other three languages in
  `name_translations` (ruling 176's shape — DE, FR, IT, EN all first class);
- `seed_code`, the entry's stable identifier (`unit.piece` …);
- after the Betrieb's own units, in the order below.

**Once per Betrieb, ever.** The copy takes the Betrieb's master-data lock — the lock every
list write takes — and then looks for the marker (`parts_starting_set`): found, it copies
nothing. So a redelivered fact, a later re-grant, a restatement
(`scripts/restate_module_entitlements.py`) or a second consumer racing the first copies
nothing again, and a unit the Betrieb renamed or removed never comes back (check 201). The
marker's unique index backs the rule for any writer that bypasses the lock.

**A name the Betrieb already uses** (case ignored) is left alone: that seed entry is skipped
and the Betrieb's unit stays its own — never given a seed code. The audit row names what was
skipped.

The caller commits (the consumer harness does). One audit row `starting_set_copied` records
the copy, its edition, the language, every unit written and every one skipped; the copy is
the system's (no actor).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.i18n import SwissLanguage
from app.parts.models.master_data import Unit
from app.parts.models.starting_set import StartingSet
from app.parts.services.locks import lock_master_data
from app.parts.services.master_data import UNITS, name_taken
from app.platform.public import get_dealership_default_correspondence_language

EDITION = "2026-12"

DE, FR, IT, EN = SwissLanguage.DE, SwissLanguage.FR, SwissLanguage.IT, SwissLanguage.EN


@dataclass(frozen=True)
class SeedUnit:
    code: str
    takes_decimals: bool
    names: Mapping[SwissLanguage, str]


def _unit(code: str, *, takes_decimals: bool, de: str, fr: str, it: str, en: str) -> SeedUnit:
    return SeedUnit(code=code, takes_decimals=takes_decimals, names={DE: de, FR: fr, IT: it, EN: en})


# Ruling 196, in Anto's order. Names and «takes decimals» only.
UNITS_OF_THE_SET: tuple[SeedUnit, ...] = (
    _unit("unit.piece", takes_decimals=False, de="Stück", fr="Pièce", it="Pezzo", en="Piece"),
    _unit("unit.set", takes_decimals=False, de="Satz", fr="Jeu", it="Set", en="Set"),
    _unit("unit.litre", takes_decimals=True, de="Liter", fr="Litre", it="Litro", en="Litre"),
    _unit("unit.metre", takes_decimals=True, de="Meter", fr="Mètre", it="Metro", en="Metre"),
    _unit("unit.gram", takes_decimals=True, de="Gramm", fr="Gramme", it="Grammo", en="Gram"),
)


def copy_starting_units(db: Session, *, dealership_id: uuid.UUID, source_event_id: uuid.UUID | None) -> bool:
    """Copies the starting set into the Betrieb's units, once ever. True when this call copied
    it, False when the marker says it was copied before. Adds and flushes; the caller commits."""

    lock_master_data(db, dealership_id)
    if db.scalar(select(StartingSet.id).where(StartingSet.tenant_id == dealership_id)) is not None:
        return False
    language = SwissLanguage(get_dealership_default_correspondence_language(db, dealership_id))

    last = db.scalar(select(func.max(Unit.sort_order)).where(Unit.tenant_id == dealership_id))
    sort_order = -1 if last is None else last
    written: list[dict[str, Any]] = []
    skipped: list[str] = []
    for seed in UNITS_OF_THE_SET:
        name = seed.names[language]
        if name_taken(db, UNITS, dealership_id, name):
            skipped.append(seed.code)
            continue
        sort_order += 1
        row = Unit(
            tenant_id=dealership_id,
            name=name,
            name_translations={lang.value: text for lang, text in sorted(seed.names.items()) if lang != language},
            takes_decimals=seed.takes_decimals,
            seed_code=seed.code,
            sort_order=sort_order,
            created_by=None,
            updated_by=None,
        )
        db.add(row)
        db.flush()
        written.append({"id": str(row.id), "seedCode": seed.code, "name": name, "takesDecimals": seed.takes_decimals})

    marker = StartingSet(tenant_id=dealership_id, edition=EDITION, source_event_id=source_event_id)
    db.add(marker)
    db.flush()
    record_audit_event(
        db,
        entity_type="parts_starting_set",
        entity_id=marker.id,
        tenant_id=dealership_id,
        action="starting_set_copied",
        actor_id=None,
        after={
            "edition": EDITION,
            "language": language.value,
            "sourceEventId": str(source_event_id) if source_event_id is not None else None,
            "units": written,
            "skipped": skipped,
        },
        reason="Ruling 196: Nexotec's starting set of units, copied when the business first held Aftersales",
    )
    return True
