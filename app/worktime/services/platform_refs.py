"""The platform facts worktime stores beside its own (rule 2), read through `platform.public` only."""

import uuid

from sqlalchemy.orm import Session

from app.core.errors import UnprocessableEntityError
from app.platform.public import get_location_labels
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
