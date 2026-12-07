"""Nexotec's starting set of units (KAN-963; Aftersales build slice 2, ruling 196 and check
201; ADR-222's pattern).

When a Betrieb first holds Aftersales, Parts copies five units into its list, so the first
article has a unit to name: Stück, Satz, Liter, Meter, Gramm. Once copied a unit is the
Betrieb's own row: it renames, adds and removes (ruling 196). «As for technician types»
(slice 2, section 11, question 3): each is marked **a sample from Nexotec until the Betrieb
changes or confirms it** (ruling 174) — `is_sample`, ended by `master_data.change_entry` and
`confirm_entry`.

**Nexotec ships no figure** (section 5): an entry has its names and «takes decimals» —
pieces and sets do not, litres, metres and grams do (decision 189) — and nothing else.

How an entry is written, «once per Betrieb, ever», a name the Betrieb already uses, and a
sample following the Betrieb's language: the engine both of Parts' sets share,
`starting_sets.py`.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.i18n import SwissLanguage
from app.parts.models.starting_set import UNITS_SET_CODE
from app.parts.services import starting_sets
from app.parts.services.master_data import UNITS
from app.parts.services.starting_sets import SeedEntry, SeedSet

EDITION = "2026-12"

DE, FR, IT, EN = SwissLanguage.DE, SwissLanguage.FR, SwissLanguage.IT, SwissLanguage.EN


@dataclass(frozen=True)
class SeedUnit(SeedEntry):
    @property
    def takes_decimals(self) -> bool:
        return bool(self.fields["takes_decimals"])


def _unit(code: str, *, takes_decimals: bool, de: str, fr: str, it: str, en: str) -> SeedUnit:
    return SeedUnit(code=code, names={DE: de, FR: fr, IT: it, EN: en}, fields={"takes_decimals": takes_decimals})


# Ruling 196, in Anto's order. Names and «takes decimals» only.
UNITS_OF_THE_SET: tuple[SeedUnit, ...] = (
    _unit("unit.piece", takes_decimals=False, de="Stück", fr="Pièce", it="Pezzo", en="Piece"),
    _unit("unit.set", takes_decimals=False, de="Satz", fr="Jeu", it="Set", en="Set"),
    _unit("unit.litre", takes_decimals=True, de="Liter", fr="Litre", it="Litro", en="Litre"),
    _unit("unit.metre", takes_decimals=True, de="Meter", fr="Mètre", it="Metro", en="Metre"),
    _unit("unit.gram", takes_decimals=True, de="Gramm", fr="Gramme", it="Grammo", en="Gram"),
)

THE_SET = SeedSet(
    code=UNITS_SET_CODE,
    spec=UNITS,
    edition=EDITION,
    entries=UNITS_OF_THE_SET,
    audit_key="units",
    copied_because="Ruling 196: Nexotec's starting set of units, copied when the business first held Aftersales",
    renamed_because=(
        "KAN-841's rule: the business's correspondence language changed; its untouched unit samples follow it"
    ),
)


def copy_starting_units(db: Session, *, dealership_id: uuid.UUID, source_event_id: uuid.UUID | None) -> bool:
    """Copies the starting set into the Betrieb's units, once ever. True when this call copied
    it, False when the marker says it was copied before. Adds and flushes; the caller commits."""

    copied = starting_sets.copy_set(db, THE_SET, dealership_id=dealership_id)
    if copied is None:
        return False
    starting_sets.record_copy(db, THE_SET, copied, dealership_id=dealership_id, source_event_id=source_event_id)
    return True


def rename_samples(db: Session, *, dealership_id: uuid.UUID, source_event_id: uuid.UUID | None) -> bool:
    """Renames the Betrieb's units that are still samples into its default correspondence
    language as it now stands. True when a sample was renamed."""

    return starting_sets.rename_set_samples(
        db, THE_SET, dealership_id=dealership_id, source_event_id=source_event_id
    )
