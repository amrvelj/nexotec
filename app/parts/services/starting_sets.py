"""Copying one of Nexotec's starting sets into a Betrieb's list (KAN-963; rulings 174, 196,
213 and 219; checks 201 and 209; ADR-222's pattern).

Parts ships two sets, each declared in a module of its own and copied by this one engine:
the five units (`starting_units.py`) and the seven article groups
(`starting_article_groups.py`). **Nexotec ships no figure** (section 5): an entry has its
names and, for a unit, «takes decimals» — a group has no markup and no tick.

How an entry is written:

- `name` in the Betrieb's default correspondence language, the other three languages in
  `name_translations` (ruling 176's shape — DE, FR, IT, EN all first class);
- `seed_code`, the entry's stable identifier, and `is_sample`: Nexotec's sample until the
  Betrieb changes or confirms it (ruling 174);
- after the Betrieb's own entries, in the set's order.

**Once per Betrieb and set, ever.** The copy takes the Betrieb's master-data lock — the lock
every list write takes — and then looks for the set's marker (`parts_starting_set`): found, it
copies nothing. So a redelivered fact, a later re-grant, a restatement
(`scripts/restate_module_entitlements.py`) or a second consumer racing the first copies
nothing again, and an entry the Betrieb renamed or removed never comes back (checks 201, 209).
A Betrieb that got the units before the groups existed gets the groups from the same restated
fact: each set has its own marker. The marker's unique index backs the rule for any writer
that bypasses the lock.

**A name the Betrieb already uses** (case ignored) is left alone: that seed entry is skipped
and the Betrieb's entry stays its own — never given a seed code. The audit row names what was
skipped.

**A sample follows the Betrieb's language (KAN-841's rule, Anto 2026-11-27).** When the
default correspondence language changes, `rename_set_samples` renames every entry still a
sample into the language as it now stands — the old name moves into `name_translations`, the
entry stays a sample at a new version. An entry the Betrieb changed or confirmed is its own
and is left alone; so is a sample whose new name the list already uses.

The caller commits (the consumer harness does). One audit row per copy and per renaming; both
are the system's (no actor).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.i18n import SwissLanguage
from app.parts.models.starting_set import StartingSet
from app.parts.services.locks import lock_master_data
from app.parts.services.master_data import ListSpec, name_taken
from app.platform.public import get_dealership_default_correspondence_language


@dataclass(frozen=True)
class SeedEntry:
    code: str
    names: Mapping[SwissLanguage, str]
    # The entry's own fields beyond its name (a unit's «takes decimals»); never a figure.
    fields: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SeedSet:
    # The marker's `set_code`.
    code: str
    spec: ListSpec
    edition: str
    entries: tuple[SeedEntry, ...]
    # The audit row's key for the entries written or renamed.
    audit_key: str
    copied_because: str
    renamed_because: str


@dataclass(frozen=True)
class Copied:
    """What a copy wrote: the rows by seed code, and the language it wrote them in."""

    rows: Mapping[str, Any]
    skipped: tuple[str, ...]
    language: SwissLanguage


def _camel(name: str) -> str:
    head, *rest = name.split("_")
    return head + "".join(part.title() for part in rest)


def marker_id(db: Session, seed_set: SeedSet, dealership_id: uuid.UUID) -> uuid.UUID | None:
    return db.scalar(
        select(StartingSet.id).where(StartingSet.tenant_id == dealership_id, StartingSet.set_code == seed_set.code)
    )


def copy_set(
    db: Session,
    seed_set: SeedSet,
    *,
    dealership_id: uuid.UUID,
) -> Copied | None:
    """Writes the set's entries into the Betrieb's list unless its marker says it was copied
    before (None then). Takes the Betrieb's master-data lock first. The caller then calls
    `record_copy`, which writes the marker and the audit row — between the two the set's own
    module does what belongs to it (the article groups' default). Adds and flushes."""

    lock_master_data(db, dealership_id)
    if marker_id(db, seed_set, dealership_id) is not None:
        return None
    model = seed_set.spec.model
    language = SwissLanguage(get_dealership_default_correspondence_language(db, dealership_id))

    last = db.scalar(select(func.max(model.sort_order)).where(model.tenant_id == dealership_id))
    sort_order = -1 if last is None else last
    rows: dict[str, Any] = {}
    skipped: list[str] = []
    for seed in seed_set.entries:
        name = seed.names[language]
        if name_taken(db, seed_set.spec, dealership_id, name):
            skipped.append(seed.code)
            continue
        sort_order += 1
        row = model(
            tenant_id=dealership_id,
            name=name,
            name_translations={lang.value: text for lang, text in sorted(seed.names.items()) if lang != language},
            seed_code=seed.code,
            is_sample=True,
            sort_order=sort_order,
            created_by=None,
            updated_by=None,
            **seed.fields,
        )
        db.add(row)
        db.flush()
        rows[seed.code] = row
    return Copied(rows=rows, skipped=tuple(skipped), language=language)


def record_copy(
    db: Session,
    seed_set: SeedSet,
    copied: Copied,
    *,
    dealership_id: uuid.UUID,
    source_event_id: uuid.UUID | None,
    also: Mapping[str, Any] | None = None,
) -> None:
    """The set's marker and the one audit row of the copy — after whatever the set's own
    module did with the rows (the article groups' default), which `also` puts on the record."""

    marker = StartingSet(
        tenant_id=dealership_id, set_code=seed_set.code, edition=seed_set.edition, source_event_id=source_event_id
    )
    db.add(marker)
    db.flush()
    by_code = {seed.code: seed for seed in seed_set.entries}
    record_audit_event(
        db,
        entity_type="parts_starting_set",
        entity_id=marker.id,
        tenant_id=dealership_id,
        action="starting_set_copied",
        actor_id=None,
        after={
            "set": seed_set.code,
            "edition": seed_set.edition,
            "language": copied.language.value,
            "sourceEventId": str(source_event_id) if source_event_id is not None else None,
            seed_set.audit_key: [
                {
                    "id": str(row.id),
                    "seedCode": code,
                    "name": row.name,
                    **{_camel(name): value for name, value in by_code[code].fields.items()},
                }
                for code, row in copied.rows.items()
            ],
            "skipped": list(copied.skipped),
            **(also or {}),
        },
        reason=seed_set.copied_because,
    )


def _current_language(entry: Any) -> SwissLanguage | None:
    """The language a sample's `name` is in: the one its translations lack."""

    missing = [lang for lang in SwissLanguage if lang.value not in (entry.name_translations or {})]
    return missing[0] if len(missing) == 1 else None


def rename_set_samples(
    db: Session, seed_set: SeedSet, *, dealership_id: uuid.UUID, source_event_id: uuid.UUID | None
) -> bool:
    """Renames the Betrieb's entries of this list that are still samples into its default
    correspondence language as it now stands (re-read through `platform.public`: delivery is
    unordered, the payload is not trusted). The old name moves into `name_translations`; the
    entry stays a sample. A sample whose new name the list already uses (case ignored) is left
    alone, as is one whose stored languages do not say which language its name is in — the
    audit row names both.

    Under the master-data lock, the lock every list write takes. True when a sample was
    renamed; one audit row `starting_set_renamed` then (no actor). Adds and flushes; the
    caller commits."""

    lock_master_data(db, dealership_id)
    model = seed_set.spec.model
    language = SwissLanguage(get_dealership_default_correspondence_language(db, dealership_id))
    samples = db.scalars(
        select(model)
        .where(model.tenant_id == dealership_id, model.is_sample.is_(True))
        .order_by(model.sort_order, model.id)
        .with_for_update()
    ).all()
    renamed: list[dict[str, Any]] = []
    skipped: list[str | None] = []
    for entry in samples:
        current = _current_language(entry)
        if current == language:
            continue
        translations = dict(entry.name_translations or {})
        new_name = translations.get(language.value)
        if (
            current is None
            or not new_name
            or name_taken(db, seed_set.spec, dealership_id, new_name, other_than=entry.id)
        ):
            skipped.append(entry.seed_code)
            continue
        old_name = entry.name
        del translations[language.value]
        translations[current.value] = old_name
        entry.name = new_name
        entry.name_translations = dict(sorted(translations.items()))
        entry.version += 1
        entry.updated_by = None
        db.flush()
        renamed.append({"id": str(entry.id), "seedCode": entry.seed_code, "from": old_name, "name": new_name})
    if not renamed:
        return False
    marker = marker_id(db, seed_set, dealership_id)
    record_audit_event(
        db,
        entity_type="parts_starting_set",
        entity_id=marker if marker is not None else dealership_id,
        tenant_id=dealership_id,
        action="starting_set_renamed",
        actor_id=None,
        after={
            "set": seed_set.code,
            "language": language.value,
            "sourceEventId": str(source_event_id) if source_event_id is not None else None,
            seed_set.audit_key: renamed,
            "skipped": skipped,
        },
        reason=seed_set.renamed_because,
    )
    return True
