"""KAN-461 PR-4b (ADR-179, FR-UI-01; Anto's U-10: every column on every grid sorts and filters):
the Users list's columns that are worked out, never stored - each one SQL expression correlated to
the list's `User` row, so the grid sorts and filters it on the server and its keyset cursor reads
the value a row was ordered by. All of them read platform's own tables (users, their sites, their
memberships, the Betriebe), never another context's.

- «Zugriff»: the access roles, sorted by their codes as the cell shows them (`platform_admin`,
  which the cell leaves out, is left out of the order too).
- «Linienvorgesetzte/r», «Erstellt von», «Geändert von»: the colleague's name as the cell shows it
  («first last»), only a person of the same Betrieb - one the screen cannot name (platform
  staff, a person of another Betrieb) reads as none, as on the screen.
- «Hauptstandort», «Weitere Standorte»: the site names; the further sites sort by the first name
  in the word order.
- «Weitere Betriebe»: the active sister memberships by Betrieb name - only those the reader may
  see (KAN-199, KAN-407), so it is bound per request (`other_dealerships_column`) and loaded
  into `User.grid_other_dealerships`; the unbound attribute is NULL.

Deferred, so no other read of a user loads them.
"""

import uuid
from collections.abc import Collection
from typing import Any

from sqlalchemy import String, Text, TypeDecorator, cast, func, null, select, type_coerce
from sqlalchemy.orm import aliased, column_property, query_expression
from sqlalchemy.sql.elements import Label
from sqlalchemy.sql.selectable import Exists, ScalarSelect

from app.core.text_collation import TextSortKey
from app.platform.identity.models.dealership_membership import DealershipMembership
from app.platform.identity.models.user import User
from app.platform.identity.models.user_location import UserLocation
from app.platform.organisation.models.dealership import Dealership, Location


class RoleCodesSortKey(TypeDecorator[str]):
    """The access roles' codes are codes: a sort keeps byte order rather than the word collation
    (ADR-190; `is_plain_text_column` is False for a TypeDecorator)."""

    impl = String
    cache_ok = True


def _colleague_name(id_column: Any) -> ScalarSelect[Any]:
    colleague = aliased(User)
    return (
        select(func.concat_ws(" ", colleague.first_name, colleague.last_name))
        .where(colleague.id == id_column, colleague.tenant_id == User.tenant_id)
        .correlate_except(colleague)
        .scalar_subquery()
    )


def _roles_text():
    """The roles as one text with no spaces - `["sales","parts"]` however the array was written."""

    return func.replace(cast(User.access_roles, Text()), " ", "")


def roles_text_holds(code: str):
    """Whether the roles hold `code` (a code is never part of another with its quotes)."""

    return _roles_text().contains(f'"{code}"', autoescape=True)


# The cell's order: the roles as stored, without `platform_admin`; no role left is no value
# (the cell's «—"), last in either direction like every empty cell.
User.grid_access_roles_sort = column_property(  # type: ignore[attr-defined]
    type_coerce(
        func.nullif(
            func.replace(
                func.replace(func.replace(_roles_text(), '"platform_admin",', ""), ',"platform_admin"', ""),
                '"platform_admin"',
                "",
            ),
            "[]",
        ),
        RoleCodesSortKey(),
    ).label("grid_access_roles_sort"),
    deferred=True,
)
User.grid_line_manager = column_property(  # type: ignore[attr-defined]
    type_coerce(_colleague_name(User.line_manager_user_id), String()).label("grid_line_manager"), deferred=True
)
User.grid_created_by = column_property(  # type: ignore[attr-defined]
    type_coerce(_colleague_name(User.created_by), String()).label("grid_created_by"), deferred=True
)
User.grid_updated_by = column_property(  # type: ignore[attr-defined]
    type_coerce(_colleague_name(User.updated_by), String()).label("grid_updated_by"), deferred=True
)
User.grid_primary_location = column_property(  # type: ignore[attr-defined]
    type_coerce(
        select(Location.name)
        .join(UserLocation, UserLocation.location_id == Location.id)
        .where(UserLocation.user_id == User.id, UserLocation.is_primary.is_(True))
        .correlate_except(Location, UserLocation)
        .scalar_subquery(),
        String(),
    ).label("grid_primary_location"),
    deferred=True,
)
User.grid_additional_locations_sort = column_property(  # type: ignore[attr-defined]
    type_coerce(
        select(func.min(TextSortKey(Location.name)))
        .join(UserLocation, UserLocation.location_id == Location.id)
        .where(UserLocation.user_id == User.id, UserLocation.is_primary.is_(False))
        .correlate_except(Location, UserLocation)
        .scalar_subquery(),
        String(),
    ).label("grid_additional_locations_sort"),
    deferred=True,
)
User.grid_other_dealerships = query_expression(type_coerce(null(), String()))  # type: ignore[attr-defined]


def additional_location_named(condition: Any) -> Exists:
    """Whether a further site of the row's user has a name meeting `condition` (on `Location.name`)."""

    return (
        select(UserLocation.id)
        .join(Location, Location.id == UserLocation.location_id)
        .where(UserLocation.user_id == User.id, UserLocation.is_primary.is_(False), condition)
        .correlate_except(Location, UserLocation)
        .exists()
    )


def _visible_memberships(selected: Any, visible_dealership_ids: Collection[uuid.UUID] | None, *conditions):
    from app.platform.identity.services.user_common import membership_is_active
    from app.platform.organisation.services.dealer_dealerships import dealer_dealerships_only

    # The platform tenant is never a membership's target (KAN-221); the clause says so here too.
    stmt = (
        select(selected)
        .select_from(Dealership)
        .join(DealershipMembership, DealershipMembership.dealership_id == Dealership.id)
        .where(DealershipMembership.user_id == User.id, membership_is_active(), dealer_dealerships_only(), *conditions)
    )
    if visible_dealership_ids is not None:
        stmt = stmt.where(DealershipMembership.dealership_id.in_(list(visible_dealership_ids)))
    return stmt.correlate_except(Dealership, DealershipMembership)


def other_dealerships_column(*, visible_dealership_ids: Collection[uuid.UUID] | None) -> Label[str]:
    """«Weitere Betriebe» for one reader: the first Betrieb name, in the word order, among the
    active sister memberships the reader may see (None: every one - platform staff)."""

    first = _visible_memberships(func.min(TextSortKey(Dealership.legal_name)), visible_dealership_ids)
    # A bound Label is no mapped attribute, so `SortField` cannot collate it: it carries the
    # collation itself, for the ORDER BY and the cursor's keyset alike (ADR-190).
    return TextSortKey(type_coerce(first.scalar_subquery(), String())).label("grid_other_dealerships")


def other_dealership_named(visible_dealership_ids: Collection[uuid.UUID] | None, condition: Any) -> Exists:
    """Whether a sister Betrieb the reader may see has a name meeting `condition`."""

    return _visible_memberships(DealershipMembership.id, visible_dealership_ids, condition).exists()
