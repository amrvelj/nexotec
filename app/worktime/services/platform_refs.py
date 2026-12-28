"""The platform facts worktime stores beside its own (rule 2), read through `platform.public` only."""

import uuid

from sqlalchemy.orm import Session

from app.core.errors import UnprocessableEntityError
from app.platform.public import (
    get_active_user_acting_in,
    get_location_labels,
    get_user_display_labels,
    list_user_dealership_ids,
)
from app.worktime.models.person import LABEL_LENGTH


def location_label_for(db: Session, *, dealership_id: uuid.UUID, location_id: uuid.UUID) -> str:
    """The name to store beside `location_id`; 422 `unknown_location` for an id that is not one of
    the Betrieb's locations (another Betrieb's says nothing more). A deactivated one is accepted:
    people may still belong to it, and a break there changes nothing for anybody else."""

    current = get_location_labels(db, {location_id}).get(location_id)
    if current is None or current.dealership_id != dealership_id:
        raise UnprocessableEntityError(
            "The location is not one of this business's.",
            details={"reason": "unknown_location", "field": "locationId", "locationId": str(location_id)},
        )
    return current.label[:LABEL_LENGTH]


def person_label_for(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> str:
    """The name to store beside `user_id` when hours are entered; 422
    `worktime_person_not_in_dealership` for anybody who does not work in the Betrieb now, whether
    the user exists elsewhere or not."""

    user = get_active_user_acting_in(db, dealership_id=dealership_id, user_id=user_id)
    if user is None:
        raise UnprocessableEntityError(
            "Working hours are kept for people who work in this business.",
            details={"reason": "worktime_person_not_in_dealership", "userId": str(user_id)},
        )
    return user.label[:LABEL_LENGTH]


def name_of_member(db: Session, *, dealership_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    """The user's name if they belong to the Betrieb, a suspended or deactivated one included."""

    if dealership_id not in list_user_dealership_ids(db, user_id=user_id):
        return None
    found = get_user_display_labels(db, {user_id}).get(user_id)
    return found.label if found is not None else None
