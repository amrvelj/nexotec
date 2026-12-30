"""Nexotec's starting set of absence categories (FR-Z-15; KAN-1873, by the rule of ADR-222).

**Copied at first use, once per Betrieb, ever.** No fact says «a Betrieb was created» and working
time is part of every Betrieb, so there is no module grant to wait for: the first read or write of
the categories copies the ten, under the Betrieb's settings lock, and `worktime_starting_set` marks
it. A sample the manager deleted never returns.

Each entry is a sample until the manager changes or confirms it (`services/categories.py`): its name
in the Betrieb's correspondence language, the others in `name_translations`. When that language
changes, the entries that are still samples follow it (`rename_samples`).

The caller commits. Both writes are the system's: audited without an actor.
"""

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.i18n import SwissLanguage
from app.core.text_fold import fold_name
from app.platform.public import get_dealership_default_correspondence_language
from app.worktime.models.category import AbsenceColour, WorktimeAbsenceCategory, WorktimeStartingSet
from app.worktime.services.absence_facts import restate_absences_of
from app.worktime.services.locks import lock_settings

ENTITY_TYPE = "worktime_starting_set"
# Changes with any change of `SAMPLES`; a Betrieb keeps the edition it was given.
EDITION = "2026-12"
# What «Krank melden» reports with, whatever the Betrieb calls it since: a sample keeps its code.
SICKNESS = "sickness"
HOLIDAYS = "holidays"


@dataclass(frozen=True)
class SampleCategory:
    code: str
    names: Mapping[SwissLanguage, str]
    colour: AbsenceColour
    counts_as_working_time: bool
    takes_holiday_days: bool
    needs_approval: bool
    visible_to_all: bool


def _sample(
    code: str, de: str, fr: str, it: str, en: str, colour: AbsenceColour, *,
    working_time: bool = False, holiday_days: bool = False, approval: bool = False, visible: bool = False,
) -> SampleCategory:
    names = {SwissLanguage.DE: de, SwissLanguage.FR: fr, SwissLanguage.IT: it, SwissLanguage.EN: en}
    return SampleCategory(code, names, colour, working_time, holiday_days, approval, visible)


SAMPLES: tuple[SampleCategory, ...] = (
    _sample(
        "holidays", "Ferien", "Vacances", "Vacanze", "Holidays", AbsenceColour.GREEN,
        working_time=True, holiday_days=True, approval=True, visible=True,
    ),
    _sample(SICKNESS, "Krankheit", "Maladie", "Malattia", "Sickness", AbsenceColour.RED, working_time=True),
    _sample("accident", "Unfall", "Accident", "Infortunio", "Accident", AbsenceColour.RED, working_time=True),
    _sample(
        "vocational_school", "Berufsschule", "École professionnelle", "Scuola professionale", "Vocational school",
        AbsenceColour.BLUE, working_time=True, visible=True,
    ),
    _sample(
        "course", "Kurs / Weiterbildung", "Cours / Formation continue", "Corso / Formazione continua",
        "Course / training", AbsenceColour.CYAN, working_time=True, approval=True, visible=True,
    ),
    _sample(
        "military", "Militär / Zivilschutz", "Service militaire / Protection civile",
        "Servizio militare / Protezione civile", "Military / civil protection", AbsenceColour.GREY,
        working_time=True, visible=True,
    ),
    _sample(
        "compensation", "Kompensation (Überzeit)", "Compensation (heures supplémentaires)",
        "Compensazione (ore supplementari)", "Compensation (overtime)", AbsenceColour.YELLOW,
        approval=True, visible=True,
    ),
    _sample(
        "unpaid_leave", "Unbezahlter Urlaub", "Congé non payé", "Congedo non pagato", "Unpaid leave",
        AbsenceColour.GREY, approval=True, visible=True,
    ),
    _sample(
        "parental_leave", "Mutterschaft / Vaterschaft", "Maternité / Paternité", "Maternità / Paternità",
        "Maternity / paternity", AbsenceColour.GREY, working_time=True, visible=True,
    ),
    _sample(
        "medical_or_authority", "Arzt / Behörde", "Médecin / Autorités", "Medico / Autorità", "Doctor / authorities",
        AbsenceColour.GREY, working_time=True,
    ),
)


def _marker_id(db: Session, dealership_id: uuid.UUID) -> uuid.UUID | None:
    return db.scalar(select(WorktimeStartingSet.id).where(WorktimeStartingSet.tenant_id == dealership_id))


def ensure_starting_set(db: Session, *, dealership_id: uuid.UUID) -> bool:
    """Copies the starting set if the Betrieb never got it. True when this call copied it, and then
    the caller has something to commit, a GET included."""

    if _marker_id(db, dealership_id) is not None:
        return False
    lock_settings(db, dealership_id)
    if _marker_id(db, dealership_id) is not None:  # copied while this one waited
        return False
    # The language as it stands under the lock: the request may have read the Betrieb before it
    # changed, and a fact consumed before this copy renames nothing here.
    db.flush()
    db.expire_all()
    language = SwissLanguage(get_dealership_default_correspondence_language(db, dealership_id))

    rows = [
        WorktimeAbsenceCategory(
            tenant_id=dealership_id,
            name=sample.names[language],
            name_translations={lang.value: name for lang, name in sorted(sample.names.items()) if lang != language},
            colour=sample.colour,
            counts_as_working_time=sample.counts_as_working_time,
            takes_holiday_days=sample.takes_holiday_days,
            needs_approval=sample.needs_approval,
            visible_to_all=sample.visible_to_all,
            is_sample=True,
            seed_code=sample.code,
            sort_order=place,
        )
        for place, sample in enumerate(SAMPLES, start=1)
    ]
    marker = WorktimeStartingSet(tenant_id=dealership_id, edition=EDITION)
    db.add_all([marker, *rows])
    db.flush()
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=marker.id,
        tenant_id=dealership_id,
        action="starting_set_copied",
        actor_id=None,
        after={
            "edition": EDITION,
            "language": language.value,
            "absenceCategories": [{"id": str(row.id), "seedCode": row.seed_code, "name": row.name} for row in rows],
        },
        reason="ADR-222: Nexotec's absence categories, copied at the business's first use of them",
    )
    return True


def _language_of(row: WorktimeAbsenceCategory) -> SwissLanguage | None:
    """The language a sample's `name` is in: the one its translations lack."""

    missing = [language for language in SwissLanguage if language.value not in (row.name_translations or {})]
    return missing[0] if len(missing) == 1 else None


def rename_samples(db: Session, *, dealership_id: uuid.UUID, source_event_id: uuid.UUID | None) -> int:
    """Gives every entry that is still a sample its name in the Betrieb's present correspondence
    language; the old name moves into the translations. How many were renamed.

    The language is re-read, never taken from the fact: facts arrive in any order. A sample whose new
    name another entry of the Betrieb bears keeps its own, and the audit row names it, also when no other was renamed."""

    lock_settings(db, dealership_id)
    marker_id = _marker_id(db, dealership_id)
    if marker_id is None:
        return 0
    language = SwissLanguage(get_dealership_default_correspondence_language(db, dealership_id))
    rows = db.scalars(
        select(WorktimeAbsenceCategory)
        .where(WorktimeAbsenceCategory.tenant_id == dealership_id)
        .order_by(WorktimeAbsenceCategory.sort_order, WorktimeAbsenceCategory.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    renamed: list[dict[str, Any]] = []
    skipped: list[str | None] = []
    for row in rows:
        current = _language_of(row)
        if not row.is_sample or current == language:
            continue
        translations = dict(row.name_translations or {})
        new_name = translations.pop(language.value, None)
        taken = {other.name_key for other in rows if other is not row}
        if current is None or not new_name or fold_name(new_name) in taken:
            skipped.append(row.seed_code)
            continue
        old_name = row.name
        row.name = new_name
        row.name_translations = dict(sorted({**translations, current.value: old_name}.items()))
        row.version += 1
        row.updated_by = None
        db.flush()
        restate_absences_of(db, row)
        renamed.append({"id": str(row.id), "seedCode": row.seed_code, "from": old_name, "name": new_name})
    if not renamed and not skipped:
        return 0
    record_audit_event(
        db,
        entity_type=ENTITY_TYPE,
        entity_id=marker_id,
        tenant_id=dealership_id,
        action="starting_set_renamed",
        actor_id=None,
        after={
            "language": language.value,
            "sourceEventId": str(source_event_id) if source_event_id is not None else None,
            "absenceCategories": renamed,
            "skipped": skipped,
        },
        reason="The business's correspondence language changed; its untouched absence categories follow it",
    )
    return len(renamed)
