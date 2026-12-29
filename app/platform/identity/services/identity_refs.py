"""What `platform.public` hands another context about a user: frozen values,
never the mapped row (KAN-123 step 8, ADR-162). (`notify`, the other identity
read-and-write `public` re-exports, hands out the inbox row's id itself.)
With a `User` in hand another context could select,
mutate and flush platform's rows past the import-linter; with these it can
only read.

The functions below are `public`'s doors; inside platform the services keep
returning rows.
"""

import dataclasses
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import AccessRole
from app.platform.identity.models.user import User, UserStatus
from app.platform.identity.services import user_location, user_reads


@dataclasses.dataclass(frozen=True)
class ActingUser:
    """A user who may be responsible for an open record in a Betrieb (a
    seller, an advisor; KAN-410): who they are and how they are named and
    reached — what Contacts, Sales and the identAPI enrolment read."""

    id: uuid.UUID
    first_name: str
    last_name: str
    email: str

    @property
    def label(self) -> str:
        """`First Last`, the label another context copies beside the id (rule 2)."""

        return f"{self.first_name} {self.last_name}".strip()


def _acting_user(row: User) -> ActingUser:
    return ActingUser(id=row.id, first_name=row.first_name, last_name=row.last_name, email=row.email)


def get_active_user_acting_in(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> ActingUser | None:
    """The user when they act in this Betrieb and are active or invited, else
    None (`user_reads.get_active_user_acting_in`, platform's one rule)."""

    row = user_reads.get_active_user_acting_in(db, dealership_id=dealership_id, user_id=user_id)
    return _acting_user(row) if row is not None else None


def list_active_users_acting_in(db: Session, *, dealership_id: uuid.UUID) -> list[ActingUser]:
    """Everyone `get_active_user_acting_in` admits for the Betrieb, ordered by name."""

    return [_acting_user(row) for row in user_reads.list_active_users_acting_in(db, dealership_id=dealership_id)]


def get_line_manager_id(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> uuid.UUID | None:
    """The user's superior («Vorgesetzte Person»). It is set in the user's own Betrieb and names a
    colleague there, so in a Betrieb where they are only a member the answer is None."""

    return db.scalar(select(User.line_manager_user_id).where(User.id == user_id, User.tenant_id == dealership_id))


@dataclasses.dataclass(frozen=True)
class PersonFacts:
    """A person who works in a Betrieb, as its working time reads them (KAN-1873). Department,
    superior and primary location are facts of the user's own Betrieb: None where they are only a
    member."""

    user_id: uuid.UUID
    label: str
    department: str | None
    # The code of the «Funktion» on the user's page (`UserRole`), never an access role.
    job_title: str
    line_manager_user_id: uuid.UUID | None
    primary_location_id: uuid.UUID | None
    # Whether this is their own Betrieb, not one they are a member of.
    is_home: bool


def _is_staff(row: User) -> bool:
    return AccessRole.PLATFORM_ADMIN.value in row.access_roles


def list_people(db: Session, *, dealership_id: uuid.UUID) -> list[PersonFacts]:
    """Everyone who works in the Betrieb, active or invited, by name; never a Nexotec account. Two
    queries, however many they are."""

    rows = [
        row for row in user_reads.list_active_users_acting_in(db, dealership_id=dealership_id) if not _is_staff(row)
    ]
    primary = user_location.primary_location_ids(db, dealership_id=dealership_id, user_ids=[row.id for row in rows])
    people = []
    for row in rows:
        is_home = row.tenant_id == dealership_id
        people.append(
            PersonFacts(
                user_id=row.id,
                label=_acting_user(row).label,
                department=row.department if is_home else None,
                job_title=row.role.value,
                line_manager_user_id=row.line_manager_user_id if is_home else None,
                primary_location_id=primary.get(row.id),
                is_home=is_home,
            )
        )
    return people


def list_superiors_of(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> list[ActingUser]:
    """Who decides for this person in the Betrieb and is told: the superior, else every manager of
    the Betrieb, by name. Never the person, never a Nexotec account, and only who can decide, else a
    request would wait for nobody: not somebody invited, who cannot sign in yet, nor somebody whose only
    role is the auditor, who writes nothing. Empty when the person is the only manager and has no
    superior."""

    active = {
        row.id: row
        for row in user_reads.list_active_users_acting_in(db, dealership_id=dealership_id)
        if row.status is UserStatus.ACTIVE and row.id != user_id and not _is_staff(row)
    }
    managers = set(user_reads.list_dealer_manager_ids(db, dealership_id=dealership_id))
    superior_id = get_line_manager_id(db, dealership_id=dealership_id, user_id=user_id)
    superior = active.get(superior_id) if superior_id is not None else None
    if superior is not None and (
        superior.id in managers or any(role != AccessRole.AUDITOR.value for role in superior.access_roles)
    ):
        return [_acting_user(superior)]
    return [_acting_user(row) for row in active.values() if row.id in managers]
