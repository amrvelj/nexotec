"""The seam through which a context above platform joins «copy configuration
from a sister Betrieb» (KAN-220, FR-A-01; KAN-818 is the first: Aftersales'
service catalogue).

Platform runs the copy — who may copy, from where, the one transaction, the
dry run's savepoint, the summary audit row — and imports no context above it
(calls go only down, `test_context_dependency_direction.py`). A context that
owns configuration of its own registers a `ConfigurationCopier` here from the
composition root (`app/configuration_copy_registry.py`); platform asks this
registry for the subset the manager ticked. Written as if it were already an
external package: no import of any bounded context.

A copier writes through its own entity's write path (validation, audit row,
version) **on a session of its own** that it commits — or, for the dry run,
rolls back after the very same writes — never inside platform's transaction:
a write spanning two contexts is never a shared transaction (rule 12,
ADR-047). Platform runs its own subsets **first** and commits them (the dry
run: rolls them back), then the registered copiers (KAN-863, ADR-241); each
side commits its own work, and a copy is safe to run again (what the target
already holds as the source has it is `unchanged`), so a failure of the other
side needs no compensation. It reports one `CopiedItem` per thing it looked
at, keyed in the target's terms, never by an id of the source's row.

**What arrives in the same copy** (KAN-863). A copier is told, per platform
subset, what this copy created or overwrote there (`arriving`): today the
names of the labour-rate categories it created (`labour_rate_categories`:
name → name) and the setting values it wrote (`settings`: key → value). In a
commit those facts are already committed, so the copier finds them the
normal way and needs no hint. In a dry run they were rolled back, so a
copier may use them to **predict** what its commit would do for an item
blocked only by such a fact — the one bounded exception to «the dry run runs
the very same writes» (KAN-834); every other item still runs the very same
writes.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol

from sqlalchemy.orm import Session

# The outcomes platform's report knows (its CopyOutcome values).
CREATED = "created"
OVERWRITTEN = "overwritten"
UNCHANGED = "unchanged"
SKIPPED = "skipped"

# The keys of `arriving` (platform's subset codes).
ARRIVING_LABOUR_RATE_CATEGORIES = "labour_rate_categories"
ARRIVING_SETTINGS = "settings"

# What a platform subset of this copy created or overwrote, by subset.
Arriving = Mapping[str, Mapping[str, object]]


@dataclass(frozen=True)
class CopiedItem:
    key: str
    outcome: str
    label: str | None = None
    # Why an item was skipped: a stable reason code.
    reason: str | None = None


class ConfigurationCopier(Protocol):
    # The subset's code, as the copy request names it.
    subset: str
    # The module both Betriebe must hold (a ModuleCode value), or None.
    module: str | None

    def copy(
        self,
        session_factory: Callable[[], Session],
        *,
        source_dealership_id: uuid.UUID,
        target_dealership_id: uuid.UUID,
        actor_id: uuid.UUID | None,
        dry_run: bool,
        arriving: Arriving,
    ) -> list[CopiedItem]:
        """Opens its own session, writes, and commits it — or rolls it back
        when `dry_run` — before it returns. `arriving`: what this copy's
        platform subsets created or overwrote (committed already unless
        `dry_run`)."""
        ...


_REGISTRY: dict[str, ConfigurationCopier] = {}


def register_configuration_copier(copier: ConfigurationCopier) -> None:
    """Idempotent by subset: a second registration replaces the first (the
    composition root may be imported more than once in one process)."""

    _REGISTRY[copier.subset] = copier


def configuration_copier(subset: str) -> ConfigurationCopier | None:
    return _REGISTRY.get(subset)
