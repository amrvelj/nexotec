"""Worktime's ownership provider (KAN-200, FR-A-37; ADR-522 (1)). A leaver's working patterns are
about that person and stay with them, so there is nothing to hand over."""

import uuid
from collections.abc import Callable

from sqlalchemy.orm import Session

from app.core.ownership import OwnedGroup, OwnershipRefusal, OwnershipTransfer

MODULE = "worktime"


class WorktimeOwnershipProvider:
    module = MODULE

    def list_open(self, db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> list[OwnedGroup]:
        return []

    def refuses(self, db: Session, *, from_user_id: uuid.UUID, transfer: OwnershipTransfer) -> OwnershipRefusal | None:
        return None

    def transfer(
        self,
        session_factory: Callable[[], Session],
        *,
        dealership_id: uuid.UUID,
        from_user_id: uuid.UUID,
        transfer: OwnershipTransfer,
        actor_id: uuid.UUID | None,
        reason: str | None,
    ) -> int:
        raise ValueError(f"worktime owns no group '{transfer.group}'")
