"""The one documented system path into platform's write services (KAN-345).

In `reference`, the lowest sub-package (ADR-163 (5), KAN-635): `create_dealership`
(organisation), `create_user` and `accept_legal_document` (identity; KAN-962 D4)
call it, so it cannot live in identity's `actor_reference.py`, where organisation
would import upward.
"""

import uuid


def system_write_reason(actor_id: uuid.UUID | None, system_reason: str | None) -> str | None:
    """KAN-345 (Anto, 2026-11-03, option A): the one documented system path
    into a write service — `create_dealership`, `create_user`, and since
    KAN-962 D4 (Anto, 2026-12-10) `accept_legal_document`, the test Betrieb's
    acceptance of the legal texts, which is not a create; since KAN-962 PR-7
    `archive_test_dealership`, the reset of the test Betrieb, which takes this
    path only (its audit row is `test_dealership_archived`). A seed or a
    script that runs before any user exists writes with `actor_id=None` and a
    `system_reason`; the rows and their audit row (`create`, or `accept`
    for a legal text) then carry no actor, and the audit row's `reason` says
    which system wrote it. A caller passes
    exactly one of the two: an actor with a system reason, or neither, is a
    programming error (ValueError), never a silent system write. No route
    takes this path — the routes pass the principal's id, and
    tests/architecture/test_system_actor_only_from_scripts.py keeps
    `system_reason` out of `app/`. Returns the reason for the audit row."""

    if actor_id is None and not (system_reason and system_reason.strip()):
        raise ValueError("A write without an actor is a system write and must name its system_reason (KAN-345).")
    if actor_id is not None and system_reason is not None:
        raise ValueError("A system_reason is for a write without an actor; this one names actor_id (KAN-345).")
    return system_reason
