"""Copy configuration from a sister Betrieb (KAN-220; Dealer Administration
PRD D-A-01, FR-A-01; Anto 2026-11-03, option 1).

The manager flag is held per dealership and never inherited (D-A-01). This is
the mitigation: a manager holding the flag in **both** Betriebe copies a
chosen subset of the source's configuration into the target — once. The
copies are independent: no foreign key, no sync flag, no "copied from" column
on any copied row. The only trace of the source is the one summary audit row
on the target (`configuration_copied`), which is history, not a link.

What the first version copies (option 1 — what exists today; each later
entity joins in its own ticket: contact groups since KAN-466, labour-rate
categories since KAN-832; FR-A-01's "role presets" has nothing behind it, D-A-03):

- **standard texts** — the source's own texts and its adaptations of seeds,
  at Betrieb scope. An adaptation is copied as the target's own adaptation of
  the **seed** (`overridden_from_id` names the platform seed, never the
  source's row); a Betrieb-own text keeps its code, so a later copy finds and
  overwrites it instead of duplicating it. A text the target already has of
  the same code and language is overwritten (settled (a)); a copied default
  that takes a slot from the target's own default is reported
  (`default_replaced`); a WhatsApp template's provider approval and id
  (FR-A-54, the source's provider account) are never copied; the target's
  rows are locked as the PATCH route locks one; the source's reviewed seed
  version travels with an
  adaptation, so "the standard text has changed" survives; a location variant
  is not copied — sites differ per Betrieb (settled (b)); a switched-off text
  its document always prints is skipped (`standard_text_always_on`, KAN-1670).
- **the document template's header notes** (the four languages); a
  language the source has no note in leaves the target's note as it is.
- **number-range patterns** — pattern, start value and yearly reset, for the
  modules the target holds. Never `last_value` or `last_year`, never the
  freeze: a range of the target that has handed out a number is frozen and
  is skipped and reported, and a pattern the target cannot take (no location
  code for `{location_code}`, a counter too short for its next value) is
  skipped with the reason.
- **contact groups** (KAN-466) — every group switched on in the source is
  switched on in the target; one the target has on already is unchanged,
  and none is ever switched off (absent = kept, as for texts). A group
  platform staff have deactivated is skipped (`contact_group_inactive`).
- **what each role may read** (KAN-872, ADR-348) — each cell the source has stored
  («darf lesen», «mit Preisen» per role and module), through `role_read_access.set_cell`; a cell
  the source leaves at the default leaves the target's as it is (absent = kept).
- **labour-rate categories** (KAN-832; D-A-19, the Aftersales PRD's 8.1) —
  each active category of the source, its name and translations, through
  `labour_rates.create_category`. Matched by name, case ignored: a category
  the target already has of that name (active or not) is left as it is
  (`unchanged`); an inactive one of the source is not copied. Never a rate
  (sites differ per Betrieb), an agreement (a contact's price) or an
  allocation (people) — ruling 178. Like the API, the subset needs
  Aftersales in both Betriebe; one without it is one skipped item
  (`module_not_held`).
- **a context's own configuration** through `app.core.configuration_copy`
  (KAN-818): a context above platform registers a copier for its subset at
  the composition root, and platform runs it without importing it — first
  the **service catalogue** (Aftersales' packages, subset
  `service_catalogue`). The subset needs its module in both Betriebe; one
  without it is one skipped item (`module_not_held`). A registered copier
  runs **after** platform's own subsets have committed (the dry run: rolled
  back), on a session of its own that it commits (the dry run: rolls back),
  never inside this transaction (rule 12, ADR-047). It is told what arrived
  in the same copy (KAN-863, ADR-241): the labour-rate categories created
  and the settings written — committed already, so a package whose category
  arrives with this copy is copied in one go; the dry run, whose platform
  part was rolled back, predicts those packages from it. The report lists the
  copier's items first, as before; the summary row, written after the
  copiers in a short transaction of its own, counts every item. Should a
  copier fail, platform's part stays committed and the summary row records
  what was copied and which subset failed; the copy is safe to run again.
- **settings** (KAN-805 PR-4, ADR-214) — the source's own value of each
  declared setting the target configures (its module held, or none), written
  through the store's own path as a change of origin `copy`, so the target's
  history shows it and it can be restored from. A setting the source has
  «not set» leaves the target's value as it is (absent = kept); a location's
  value is never copied (sites differ per Betrieb, as settled (b) for texts);
  a source value that no longer fits today's declaration is skipped
  (`setting_value_stale`), as the store reads it as «not set»; a target value
  that no longer fits is overwritten. The target's settings are locked from
  the first read to the commit. A pair tied by «multiple of» (O6/O7) is
  written as one change (KAN-839), so a pair valid on its own lands whole
  even where neither key fits the target's other key alone (target 15/45,
  source 10/40); only when the pair is refused as a whole is each key tried
  alone, as any other setting.

Every item goes through its entity's own write path (validation, audit row,
version), with the commit left to this service. The dry run runs the very
same path inside one savepoint of the copy's own and rolls it back with the
transaction (KAN-834), so it lists exactly what the commit would create,
overwrite or skip, and writes nothing on any driver.
"""

import enum
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.auth import Principal
from app.core.configuration_copy import configuration_copier
from app.core.errors import AppError, ConflictError, NotFoundError
from app.core.i18n import SwissLanguage
from app.core.own_session import own_bind
from app.core.permissions import ModuleCode
from app.core.text_collation import sort_by_text
from app.platform.documents.models.document_template import DocumentTemplate
from app.platform.documents.models.standard_text import StandardText, StandardTextSource
from app.platform.documents.schemas.document_template import DocumentTemplateUpdate
from app.platform.documents.services import document_template as document_template_service
from app.platform.documents.services import standard_text as standard_text_service
from app.platform.identity.models.dealership_membership import DealershipMembership
from app.platform.identity.models.user import User
from app.platform.identity.services.user import is_dealer_manager_in
from app.platform.identity.services.user_common import membership_is_active
from app.platform.organisation.models.dealership import Dealership
from app.platform.organisation.models.number_range import NumberRange, NumberRangeDocumentType
from app.platform.organisation.models.setting_value import SettingChangeOrigin
from app.platform.organisation.services import contact_group as contact_group_service
from app.platform.organisation.services import labour_rates as labour_rate_service
from app.platform.organisation.services import number_range as number_range_service
from app.platform.organisation.services import role_read_access as role_read_access_service
from app.platform.organisation.services import setting_store
from app.platform.organisation.services.dealer_dealerships import dealer_dealerships_only
from app.platform.organisation.services.entitlement import list_active_modules
from app.platform.organisation.services.setting_declarations import (
    SettingValueError,
    declared_settings_in_write_order,
    multiple_rules,
)

SUMMARY_ACTION = "configuration_copied"
logger = logging.getLogger(__name__)

_HEADER_FIELDS = ("header_note_de", "header_note_fr", "header_note_it", "header_note_en")
# A WhatsApp template's approval and id are the provider's, for the source's
# own account (FR-A-54): never copied — a copied WhatsApp text arrives not
# approved and without an id, and an overwrite that changes the body resets
# the target's approval (`whatsapp_approval_reset`).
_TEXT_FIELDS = ("title", "body", "is_default", "active", "sort_order")


class CopySubset(str, enum.Enum):
    STANDARD_TEXTS = "standard_texts"
    DOCUMENT_TEMPLATE = "document_template"
    NUMBER_RANGES = "number_ranges"
    CONTACT_GROUPS = "contact_groups"
    # KAN-872 (ADR-348): what each role may read — the source's stored cells.
    ROLE_READ_ACCESS = "role_read_access"
    SETTINGS = "settings"
    # KAN-832: the Betrieb's labour-rate categories (names only).
    LABOUR_RATE_CATEGORIES = "labour_rate_categories"
    # KAN-818: Aftersales' service catalogue, copied by the copier Aftersales registers.
    SERVICE_CATALOGUE = "service_catalogue"


class CopyOutcome(str, enum.Enum):
    CREATED = "created"
    OVERWRITTEN = "overwritten"
    UNCHANGED = "unchanged"
    SKIPPED = "skipped"


@dataclass
class CopyItem:
    subset: CopySubset
    # What the item is, in the target's terms: a text's code and language, the
    # template, a range's document type. Never an id of the source's row.
    key: str
    outcome: CopyOutcome
    label: str | None = None
    language: SwissLanguage | None = None
    # Why an item was skipped: `number_range_frozen` or the 422 reason the
    # entity's own validation gave (`number_pattern_location_code_missing`, …).
    reason: str | None = None


@dataclass
class CopyReport:
    source_dealership_id: uuid.UUID
    source_legal_name: str
    dry_run: bool
    items: list[CopyItem] = field(default_factory=list)
    # KAN-863: what platform's subsets of this copy created or overwrote, by
    # subset (`app.core.configuration_copy.Arriving`), for the registered copiers.
    arriving: dict[str, dict[str, object]] = field(default_factory=dict)

    def counts(self) -> dict[str, int]:
        out = {outcome.value: 0 for outcome in CopyOutcome}
        for item in self.items:
            out[item.outcome.value] += 1
        return out


@dataclass(frozen=True)
class SourceOption:
    id: uuid.UUID
    legal_name: str


def _not_found(dealership_id: uuid.UUID) -> NotFoundError:
    return NotFoundError(f"Dealership {dealership_id} was not found.")


def _manages(db: Session, principal: Principal, dealership_id: uuid.UUID) -> bool:
    """The manager flag in that Betrieb, as the database holds it. Platform
    staff hold none (a `platform_admin` gets no membership), so they get 404
    like anyone else: FR-A-01 is the manager-on-both action, with no staff
    exception."""

    user = db.get(User, principal.user_id)
    return user is not None and is_dealer_manager_in(db, user=user, dealership_id=dealership_id)


def require_target(db: Session, principal: Principal, target_id: uuid.UUID) -> Dealership:
    """The target is the active dealership (writes need the switch) and the
    caller holds its manager flag — else 404, never a hint (rule 7)."""

    if principal.tenant_id != target_id:
        raise _not_found(target_id)
    target = db.get(Dealership, target_id)
    # The session's own flag (minted for the active dealership) and the
    # database's: a session minted before the flag was taken away holds none.
    if target is None or not principal.is_dealer_manager or not _manages(db, principal, target_id):
        raise _not_found(target_id)
    return target


def require_source(db: Session, principal: Principal, *, target: Dealership, source_id: uuid.UUID) -> Dealership:
    """A sister Betrieb — any other Betrieb whose manager flag the caller
    holds too — else 404. Not limited to the target's dealer group: a
    membership may cross groups (ADR-106), and the flag on both sides is what
    FR-A-01 asks for; no authority crosses a legal entity that way."""

    source = db.get(Dealership, source_id) if source_id != target.id else None
    if source is None or not _manages(db, principal, source_id):
        raise _not_found(source_id)
    return source


def list_sources(db: Session, principal: Principal, *, target: Dealership) -> list[SourceOption]:
    """The sister Betriebe the caller may copy from: those where the caller
    holds the manager flag (home dealership or an active membership), the
    target left out."""

    user = db.get(User, principal.user_id)
    if user is None:
        return []
    candidates = {user.tenant_id}
    candidates.update(
        db.scalars(
            select(DealershipMembership.dealership_id).where(
                DealershipMembership.user_id == user.id, membership_is_active()
            )
        ).all()
    )
    candidates.discard(target.id)
    options: list[SourceOption] = []
    for dealership in db.scalars(select(Dealership).where(Dealership.id.in_(candidates), dealer_dealerships_only())).all():
        if not is_dealer_manager_in(db, user=user, dealership_id=dealership.id):
            continue
        options.append(SourceOption(id=dealership.id, legal_name=dealership.legal_name))
    return sort_by_text(db, options, key=lambda option: option.legal_name)


# --- standard texts ------------------------------------------------------------------


def _dealer_rows(db: Session, dealership_id: uuid.UUID, *, lock: bool = False) -> list[StandardText]:
    """The Betrieb's own rows at Betrieb scope. The target's are locked (as
    the PATCH route locks the one it edits): a colleague's edit waits for the
    copy and then meets the moved version (409), never a lost update."""

    query = (
        select(StandardText)
        .where(
            StandardText.dealership_id == dealership_id,
            StandardText.location_id.is_(None),
            StandardText.source == StandardTextSource.DEALER,
        )
        .order_by(StandardText.code, StandardText.language)
    )
    if lock:
        query = query.with_for_update()
    return list(db.scalars(query).all())


def _text_input(row: StandardText) -> standard_text_service.DealerTextInput:
    return standard_text_service.DealerTextInput(
        code=row.code,
        language=row.language,
        title=row.title,
        body=row.body,
        applies_to=row.applies_to,
        slot=row.slot,
        location_id=None,
        is_default=row.is_default,
        active=row.active,
        sort_order=row.sort_order,
        template_approved=False,
        provider_template_id=None,
    )


def _copy_standard_texts(
    db: Session, *, source: Dealership, target: Dealership, actor_id: uuid.UUID, report: CopyReport
) -> None:
    target_rows = {(row.code, row.language): row for row in _dealer_rows(db, target.id, lock=True)}
    target_codes = {code for code, _ in target_rows}
    for row in _dealer_rows(db, source.id):
        item = CopyItem(
            subset=CopySubset.STANDARD_TEXTS,
            key=row.code,
            label=row.title,
            language=row.language,
            outcome=CopyOutcome.CREATED,
        )
        existing = target_rows.get((row.code, row.language))
        # The overwritten row's own default flag is the overwrite, not a demotion.
        defaults_before = [r for r in target_rows.values() if r.is_default and r is not existing]
        try:
            with db.begin_nested():
                created = _write_text(
                    db,
                    row=row,
                    existing=existing,
                    target=target,
                    target_codes=target_codes,
                    actor_id=actor_id,
                    item=item,
                )
            if created is not None:
                target_rows[(created.code, created.language)] = created
                target_codes.add(created.code)
            # A copied default takes its slot: the target's own default there
            # stops printing. Said in the preview, never done silently.
            for demoted in defaults_before:
                if not demoted.is_default:
                    report.items.append(
                        CopyItem(
                            subset=CopySubset.STANDARD_TEXTS,
                            key=demoted.code,
                            label=demoted.title,
                            language=demoted.language,
                            outcome=CopyOutcome.OVERWRITTEN,
                            reason="default_replaced",
                        )
                    )
        except AppError as refused:
            # A seed the target cannot adapt (the language was withdrawn)
            # or a body the closed placeholder registry refuses: reported,
            # rolled back to the savepoint — never written half.
            item.outcome = CopyOutcome.SKIPPED
            item.reason = str((refused.details or {}).get("reason") or "refused")
        report.items.append(item)


def _write_text(
    db: Session,
    *,
    row: StandardText,
    existing: StandardText | None,
    target: Dealership,
    target_codes: set[str],
    actor_id: uuid.UUID,
    item: CopyItem,
) -> StandardText | None:
    """One text through its own write path; the created row, if any."""

    if existing is not None:
        fields = _TEXT_FIELDS + (("overridden_seed_version",) if row.overridden_from_id is not None else ())
        changes = {name: getattr(row, name) for name in fields if getattr(existing, name) != getattr(row, name)}
        if not changes:
            item.outcome = CopyOutcome.UNCHANGED
            return None
        if (existing.template_approved or existing.provider_template_id) and "body" in changes:
            # The provider approved (or holds a submission of) the target's own
            # wording, not the source's (FR-A-54): a changed body is a template
            # to submit again.
            changes["template_approved"] = False
            changes["provider_template_id"] = None
            item.reason = "whatsapp_approval_reset"
        standard_text_service.update_dealer_text(
            db, row=existing, changes=changes, if_match_version=existing.version, actor_id=actor_id, commit=False
        )
        item.outcome = CopyOutcome.OVERWRITTEN
        return None
    # An adaptation of a seed is created as the target's own adaptation (the
    # create path points it at the seed); a Betrieb-own text keeps its code —
    # new to the target unless another language of it was copied already.
    is_own = row.overridden_from_id is None
    return standard_text_service.create_dealer_text(
        db,
        dealership_id=target.id,
        category=row.category,
        data=_text_input(row),
        actor_id=actor_id,
        new_code=is_own and row.code not in target_codes,
        # The source's review state travels: an adaptation behind its seed
        # still reads "the standard text has changed" in the target.
        seed_version=row.overridden_seed_version,
        commit=False,
    )


# --- document template -----------------------------------------------------------------


def _copy_document_template(
    db: Session, *, source: Dealership, target: Dealership, actor_id: uuid.UUID, report: CopyReport
) -> None:
    source_template = document_template_service.get_document_template(db, source.id)
    target_template = db.scalars(
        select(DocumentTemplate).where(DocumentTemplate.dealership_id == target.id).with_for_update()
    ).one_or_none()
    current = {name: getattr(target_template, name) if target_template else None for name in _HEADER_FIELDS}
    # A language the source has no note in is not copied: an empty note never
    # clears the target's — the rule texts follow too (absent = kept).
    wanted = {
        name: value
        for name in _HEADER_FIELDS
        if (value := getattr(source_template, name) if source_template else None) not in (None, "")
    }
    item = CopyItem(subset=CopySubset.DOCUMENT_TEMPLATE, key="header_notes", outcome=CopyOutcome.UNCHANGED)
    changes = {name: value for name, value in wanted.items() if current[name] != value}
    if changes:
        document_template_service.upsert_document_template(
            db,
            dealership_id=target.id,
            data=DocumentTemplateUpdate(**changes),
            if_match_version=target_template.version if target_template else 0,
            actor_id=actor_id,
            commit=False,
        )
        item.outcome = CopyOutcome.CREATED if target_template is None else CopyOutcome.OVERWRITTEN
    report.items.append(item)


# --- number ranges ----------------------------------------------------------------------


def _target_modules(db: Session, target: Dealership) -> set[ModuleCode]:
    return {ModuleCode(value) for value in list_active_modules(db, target.id)}


def _copy_number_ranges(
    db: Session, *, source: Dealership, target: Dealership, actor_id: uuid.UUID, report: CopyReport
) -> None:
    held = _target_modules(db, target)
    source_rows = {
        row.document_type: row
        for row in db.scalars(select(NumberRange).where(NumberRange.tenant_id == source.id)).all()
    }
    target_rows = {
        row.document_type: row
        for row in db.scalars(select(NumberRange).where(NumberRange.tenant_id == target.id)).all()
    }
    for document_type in NumberRangeDocumentType:
        if number_range_service.MODULE_OF[document_type] not in held:
            continue
        # A source range never written reads as its seed — the same thing
        # the source's screen shows.
        wanted = source_rows.get(document_type) or number_range_service.new_range(source.id, document_type, None)
        item = CopyItem(
            subset=CopySubset.NUMBER_RANGES,
            key=document_type.value,
            label=wanted.pattern,
            outcome=CopyOutcome.UNCHANGED,
        )
        # Read first, write only for a change: a target range never written
        # reads as its seed and is created only if the copy changes it.
        row = target_rows.get(document_type) or number_range_service.new_range(target.id, document_type, None)
        if (row.pattern, row.start_value, row.yearly_reset) == (
            wanted.pattern,
            wanted.start_value,
            wanted.yearly_reset,
        ):
            report.items.append(item)
            continue
        if row.frozen_at is not None:
            item.outcome = CopyOutcome.SKIPPED
            item.reason = "number_range_frozen"
            report.items.append(item)
            continue
        try:
            with db.begin_nested():
                # Seeded and locked inside the savepoint: a refused pattern
                # leaves no seeded row behind either.
                row = number_range_service.get_or_seed(
                    db, dealership_id=target.id, document_type=document_type, lock=True
                )
                if row.frozen_at is not None:
                    raise ConflictError(
                        "This number range has handed out its first number and is frozen.",
                        details={"reason": "number_range_frozen"},
                    )
                number_range_service.update_range(
                    db,
                    row=row,
                    pattern=wanted.pattern,
                    start_value=wanted.start_value,
                    yearly_reset=wanted.yearly_reset,
                    reason=None,
                    actor_id=actor_id,
                    actor_is_platform_admin=False,
                )
            item.outcome = CopyOutcome.OVERWRITTEN
        except AppError as refused:
            item.outcome = CopyOutcome.SKIPPED
            item.reason = str((refused.details or {}).get("reason") or "refused")
        report.items.append(item)


# --- contact groups ---------------------------------------------------------------------


def _copy_contact_groups(
    db: Session, *, source: Dealership, target: Dealership, actor_id: uuid.UUID, report: CopyReport
) -> None:
    target_on = {o.value.value_code for o in contact_group_service.list_contact_groups(db, target.id) if o.enabled}
    for option in contact_group_service.list_contact_groups(db, source.id):
        if not option.enabled:
            continue
        code = option.value.value_code
        item = CopyItem(subset=CopySubset.CONTACT_GROUPS, key=code, outcome=CopyOutcome.UNCHANGED)
        if code not in target_on:
            try:
                contact_group_service.set_contact_group_enabled(
                    db, dealership_id=target.id, value_code=code, enabled=True, actor_id=actor_id, commit=False
                )
                item.outcome = CopyOutcome.CREATED
            except AppError as refused:
                # Refused before any write (a value platform staff deactivated).
                item.outcome = CopyOutcome.SKIPPED
                item.reason = str((refused.details or {}).get("reason") or "refused")
        report.items.append(item)


# --- what each role may read --------------------------------------------------------------


def _copy_role_read_access(
    db: Session, *, source: Dealership, target: Dealership, actor_id: uuid.UUID, report: CopyReport
) -> None:
    """KAN-872: each cell the source has stored, written onto the target through `set_cell`
    (its lock, its audit row). A cell the source leaves at the default leaves the target's as it
    is (absent = kept, as for texts and contact groups); a cell equal to the target's stored one
    is `unchanged`."""

    target_cells = {
        (cell.role, cell.module): cell for cell in role_read_access_service.list_cells(db, target.id)
    }
    for cell in role_read_access_service.list_cells(db, source.id):
        if cell.is_default or cell.always_readable:
            continue
        item = CopyItem(
            subset=CopySubset.ROLE_READ_ACCESS, key=f"{cell.role.value}.{cell.module.value}", outcome=CopyOutcome.CREATED
        )
        existing = target_cells[(cell.role, cell.module)]
        _cell, changed = role_read_access_service.set_cell(
            db,
            dealership_id=target.id,
            role=cell.role,
            module=cell.module,
            may_read=cell.setting.may_read,
            with_prices=cell.setting.with_prices,
            actor_id=actor_id,
            commit=False,
        )
        if not changed:
            item.outcome = CopyOutcome.UNCHANGED
        elif not existing.is_default:
            item.outcome = CopyOutcome.OVERWRITTEN
        report.items.append(item)


# --- labour-rate categories ------------------------------------------------------------


def _copy_labour_rate_categories(
    db: Session, *, source: Dealership, target: Dealership, actor_id: uuid.UUID, report: CopyReport
) -> None:
    subset = CopySubset.LABOUR_RATE_CATEGORIES
    if ModuleCode.AFTERSALES not in _target_modules(db, target) or ModuleCode.AFTERSALES not in _target_modules(
        db, source
    ):
        report.items.append(
            CopyItem(subset=subset, key=subset.value, outcome=CopyOutcome.SKIPPED, reason="module_not_held")
        )
        return
    taken = {
        category.name.casefold()
        for category in labour_rate_service.list_categories(db, dealership_id=target.id, include_inactive=True)
    }
    for category in labour_rate_service.list_categories(db, dealership_id=source.id, include_inactive=False):
        item = CopyItem(subset=subset, key=category.name, label=category.name, outcome=CopyOutcome.UNCHANGED)
        if category.name.casefold() not in taken:
            try:
                labour_rate_service.create_category(
                    db,
                    dealership_id=target.id,
                    name=category.name,
                    name_translations=dict(category.name_translations or {}) or None,
                    actor_id=actor_id,
                )
                taken.add(category.name.casefold())
                item.outcome = CopyOutcome.CREATED
                report.arriving.setdefault(subset.value, {})[category.name] = category.name
            except AppError as refused:
                # Refused before any write (the name check of the target's own path).
                item.outcome = CopyOutcome.SKIPPED
                item.reason = str((refused.details or {}).get("reason") or "refused")
        report.items.append(item)


# --- settings ---------------------------------------------------------------------------


def _copy_settings(
    db: Session, *, source: Dealership, target: Dealership, actor_id: uuid.UUID, report: CopyReport
) -> None:
    held = {module.value for module in _target_modules(db, target)}
    # Locked before the first read, as the other subsets lock their rows: a
    # colleague's change waits for the copy instead of failing it (409).
    setting_store.lock_settings(db, dealership_id=target.id)
    # A key a choice requires first (KAN-806: O19 before O18 «work units»), so a pair
    # the source holds whole is never refused half-way (setting_rules).
    declarations = [
        declaration
        for declaration in declared_settings_in_write_order()
        if declaration.module is None or declaration.module in held
    ]
    configured = {declaration.key for declaration in declarations}
    # KAN-839: a multiple and the key it is a multiple of are judged and written
    # together — one at a time, a pair valid on its own can be refused twice.
    # Only a key in exactly one such rule is paired; a key in two rules (none
    # today) keeps the one-at-a-time path rather than an arbitrary partner.
    rules = [(m.key, of) for m, of in multiple_rules() if m.key in configured and of in configured]
    in_rules = [key for pair in rules for key in pair]
    partner: dict[str, str] = {}
    for multiple_key, of_key in rules:
        if in_rules.count(multiple_key) == 1 and in_rules.count(of_key) == 1:
            partner[multiple_key] = of_key
            partner[of_key] = multiple_key
    done: set[str] = set()
    for declaration in declarations:
        if declaration.key in done:
            continue
        group = [declaration.key]
        if declaration.key in partner and partner[declaration.key] not in done:
            group.append(partner[declaration.key])
        done.update(group)
        # The group's items in write order, whatever their outcome.
        items: list[CopyItem] = []
        pending: list[tuple[CopyItem, setting_store.SettingSlot, setting_store.SettingSlot]] = []
        for key in group:
            wanted = setting_store.get_slot(db, dealership_id=source.id, location_id=None, key=key)
            if not wanted.is_set:
                if not wanted.fits_declaration:
                    items.append(
                        CopyItem(
                            subset=CopySubset.SETTINGS, key=key, outcome=CopyOutcome.SKIPPED, reason="setting_value_stale"
                        )
                    )
                # «Not set» in the source: the target's value is kept.
                continue
            current = setting_store.get_slot(db, dealership_id=target.id, location_id=None, key=key)
            item = CopyItem(subset=CopySubset.SETTINGS, key=key, outcome=CopyOutcome.UNCHANGED)
            items.append(item)
            if not (current.is_set and current.value == wanted.value):
                pending.append((item, current, wanted))
        written = False
        if len(pending) > 1:
            try:
                _write_copied_settings(db, target=target, actor_id=actor_id, pending=pending, report=report)
                written = True
            except SettingValueError:
                # The pair as a whole does not fit the target (a location's own
                # value, say): each key is tried alone, as any other setting.
                pass
        if not written:
            for one in pending:
                try:
                    _write_copied_settings(db, target=target, actor_id=actor_id, pending=[one], report=report)
                except SettingValueError as refused:
                    one[0].outcome = CopyOutcome.SKIPPED
                    one[0].reason = refused.reason
        report.items.extend(items)


def _write_copied_settings(
    db: Session,
    *,
    target: Dealership,
    actor_id: uuid.UUID,
    pending: list[tuple[CopyItem, setting_store.SettingSlot, setting_store.SettingSlot]],
    report: CopyReport,
) -> None:
    """One change of the target's settings through the store's own path
    (origin `copy`: history and restore), in its own savepoint: refused, it
    leaves nothing behind. Sets each item's outcome once written, and notes
    the value as arriving (KAN-863)."""

    with db.begin_nested():
        setting_store.change_settings(
            db,
            dealership_id=target.id,
            writes=[
                setting_store.SettingWrite(key=item.key, value=wanted.value, expected_version=current.version)
                for item, current, wanted in pending
            ],
            actor_id=actor_id,
            origin=SettingChangeOrigin.COPY,
        )
    for item, current, wanted in pending:
        # A stored value that no longer fits reads «not set», but it is
        # still replaced: the history shows an overwrite, and so does this.
        replaced = current.is_set or not current.fits_declaration
        item.outcome = CopyOutcome.OVERWRITTEN if replaced else CopyOutcome.CREATED
        report.arriving.setdefault(CopySubset.SETTINGS.value, {})[item.key] = wanted.value


# The subsets a context above platform owns, run through `app.core.configuration_copy`.
_REGISTERED_SUBSETS = frozenset({CopySubset.SERVICE_CATALOGUE})


def _copy_registered(
    db: Session,
    *,
    subset: CopySubset,
    source: Dealership,
    target: Dealership,
    actor_id: uuid.UUID,
    dry_run: bool,
    report: CopyReport,
) -> list[CopyItem]:
    """A subset a context above platform owns: its copier commits (or rolls
    back) its own session; this transaction only reads. Returns its items;
    `report.arriving` is what platform's subsets of this copy brought."""

    copier = configuration_copier(subset.value)
    if copier is None:
        return [CopyItem(subset=subset, key=subset.value, outcome=CopyOutcome.SKIPPED, reason="subset_not_available")]
    if copier.module is not None:
        module = ModuleCode(copier.module)
        if module not in _target_modules(db, target) or module not in _target_modules(db, source):
            return [CopyItem(subset=subset, key=subset.value, outcome=CopyOutcome.SKIPPED, reason="module_not_held")]
    bind = own_bind(db)
    return [
        CopyItem(subset=subset, key=item.key, outcome=CopyOutcome(item.outcome), label=item.label, reason=item.reason)
        for item in copier.copy(
        # As SessionLocal: no autoflush, no expiry on commit — like every other own session.
        lambda: Session(bind=bind, autoflush=False, expire_on_commit=False),
        source_dealership_id=source.id,
        target_dealership_id=target.id,
        actor_id=actor_id,
        dry_run=dry_run,
        arriving=report.arriving,
        )
    ]


_COPIERS = {
    CopySubset.STANDARD_TEXTS: _copy_standard_texts,
    CopySubset.DOCUMENT_TEMPLATE: _copy_document_template,
    CopySubset.NUMBER_RANGES: _copy_number_ranges,
    CopySubset.CONTACT_GROUPS: _copy_contact_groups,
    CopySubset.ROLE_READ_ACCESS: _copy_role_read_access,
    CopySubset.SETTINGS: _copy_settings,
    CopySubset.LABOUR_RATE_CATEGORIES: _copy_labour_rate_categories,
}


def copy_configuration(
    db: Session,
    principal: Principal,
    *,
    target_id: uuid.UUID,
    source_id: uuid.UUID,
    subsets: set[CopySubset],
    dry_run: bool,
) -> CopyReport:
    """The one-shot copy. Platform's subsets in one transaction: committed,
    or — for the dry run — rolled back after the very same writes, so the
    preview is the commit. Then the registered copiers, each on its own
    session, told what arrived (KAN-863, ADR-241); the summary row commits
    with platform's part when no registered subset is ticked, else after the
    copiers."""

    target = require_target(db, principal, target_id)
    source = require_source(db, principal, target=target, source_id=source_id)
    report = CopyReport(source_dealership_id=source.id, source_legal_name=source.legal_name, dry_run=dry_run)
    registered_subsets = [subset for subset in CopySubset if subset in subsets and subset in _REGISTERED_SUBSETS]
    try:
        # KAN-834: every write sits inside one savepoint of the copy's own, and
        # the dry run rolls back to it. The copiers' own savepoints are then
        # never the outermost transaction, which a driver that opens its
        # transaction only at the first write (pysqlite) would commit on their
        # RELEASE, so the dry run's preview would be written after all.
        outer = db.begin_nested()
        for subset in CopySubset:
            if subset in subsets and subset not in _REGISTERED_SUBSETS:
                _COPIERS[subset](db, source=source, target=target, actor_id=principal.user_id, report=report)
        if not registered_subsets:
            # Nothing runs after platform's part: its summary row commits with it.
            _record_summary(db, report=report, source=source, target=target, subsets=subsets,
                            actor_id=principal.user_id, failed=None)
        db.flush()
    except BaseException:
        db.rollback()
        raise
    if dry_run:
        outer.rollback()
        db.rollback()
    else:
        outer.commit()
        db.commit()
    if not registered_subsets:
        return report
    # KAN-863 (ADR-241): a context's own subsets after platform's, each
    # committing (or rolling back) its own session, told what arrived. Their
    # items lead the report, as before.
    registered: list[CopyItem] = []
    for subset in registered_subsets:
        try:
            registered.extend(
                _copy_registered(
                    db, subset=subset, source=source, target=target, actor_id=principal.user_id,
                    dry_run=dry_run, report=report,
                )
            )
        except BaseException:
            report.items[:0] = registered
            if not dry_run:
                _record_summary_after(db, report=report, source=source, target=target, subsets=subsets,
                                      actor_id=principal.user_id, failed=subset)
            raise
    report.items[:0] = registered
    if not dry_run:
        _record_summary_after(db, report=report, source=source, target=target, subsets=subsets,
                              actor_id=principal.user_id, failed=None)
    return report


def _record_summary_after(
    db: Session,
    *,
    report: CopyReport,
    source: Dealership,
    target: Dealership,
    subsets: set[CopySubset],
    actor_id: uuid.UUID,
    failed: CopySubset | None,
) -> None:
    """The summary row once the registered copiers have run, in a short
    transaction of its own: what was copied on both sides — and, should a
    copier have failed, which subset (platform's part stays committed). A
    failure to write it while a copier's error is on its way out is logged,
    never raised over that error."""

    db.rollback()
    try:
        _record_summary(db, report=report, source=source, target=target, subsets=subsets, actor_id=actor_id,
                        failed=failed)
        db.commit()
    except Exception:
        db.rollback()
        if failed is None:
            raise
        logger.exception("configuration copy: the summary row after a failed copier could not be written")


def _record_summary(
    db: Session,
    *,
    report: CopyReport,
    source: Dealership,
    target: Dealership,
    subsets: set[CopySubset],
    actor_id: uuid.UUID,
    failed: CopySubset | None,
) -> None:
    summary: dict[str, Any] = {
        "sourceDealershipId": str(source.id),
        "subsets": sorted(subset.value for subset in subsets),
        "counts": report.counts(),
    }
    if failed is not None:
        summary["failedSubset"] = failed.value
    record_audit_event(
        db,
        entity_type="dealership",
        entity_id=target.id,
        tenant_id=target.id,
        action=SUMMARY_ACTION,
        actor_id=actor_id,
        before=None,
        after=summary,
    )
    db.flush()
