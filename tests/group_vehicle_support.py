"""The cars a test's dealer group has dealt with (KAN-1339): a vehicle record written straight into
the database is in no group's list «Fahrzeuge», as in production one no Betrieb touched is not."""

import uuid

from sqlalchemy import select, update

from app.vehicle.models.group_vehicle import LIST_VALUES, NEVER_WORKED_OUT, GroupVehicle
from app.vehicle.models.vehicle_mdm import VehicleMdm
from app.vehicle.services.group_vehicle import note_vehicles_known_to_groups, record_group_vehicle_fill


def known_to_group(db_session, group_id: uuid.UUID, *vehicle_ids: uuid.UUID) -> None:
    """`group_id` knows these cars, or every live record there is when none is named."""

    ids = vehicle_ids or db_session.scalars(
        select(VehicleMdm.id).where(VehicleMdm.merged_into_vehicle_id.is_(None))
    ).all()
    note_vehicles_known_to_groups(db_session, [(group_id, vehicle_id) for vehicle_id in ids])
    db_session.commit()


def projection_filled(db_session) -> None:
    """The first fill is recorded: the list reads the projection (and pending facts) alone."""

    record_group_vehicle_fill(db_session, rows_added=0)
    db_session.commit()


def forget_list_values(db_session) -> None:
    """Every list row as nobody has worked it out yet (KAN-1112): no value, and due since long ago, so the
    list works each car out live. What a release from before the values inserts."""

    db_session.execute(
        update(GroupVehicle).values({**dict.fromkeys(LIST_VALUES), "refresh_due_on": NEVER_WORKED_OUT})
    )
    db_session.commit()
