"""«Änderungen durch Nexotec» (KAN-914, D-A-54): one line of the list."""

import datetime as dt
import uuid

from app.core.schemas import CamelModel
from app.platform.administration.services.staff_change_grid import StaffChangeArea, StaffChangeKind


class StaffChangeField(CamelModel):
    """One field of the write, by the name the audit log keeps (camelCase). A value is given where it is
    one plain value — a text, a figure as text, a day, a switch. `hasValues: false` names a field whose
    values are no such thing (a list, an image, a translation set) or are withheld (contact details)."""

    field: str
    has_values: bool
    before: str | bool | None
    after: str | bool | None


class StaffChangeRead(CamelModel):
    id: uuid.UUID
    created_at: dt.datetime
    staff_user_id: uuid.UUID
    staff_name: str
    area: StaffChangeArea
    kind: StaffChangeKind
    # What was changed, by its name: a person, a location, a text. NULL for the business itself.
    subject: str | None
    # Where the record has no name but a code the SPA names in the user's language: a stored value's key
    # (`setting`), a document type (`numberRange`).
    subject_code: str | None
    changes: list[StaffChangeField]
    # Only a reason a person typed.
    reason: str | None


class StaffChangePage(CamelModel):
    items: list[StaffChangeRead]
    next_cursor: str | None
    total: int
    total_is_estimate: bool
