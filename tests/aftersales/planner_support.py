"""The planner a workshop order is booked in (KAN-812): two lifts and two people
at the order's location, shared by the tests that book work on an order."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from app.planning.services import resources as resource_service
from tests import planning_support
from tests import setup_checklist_support as s
from tests.aftersales.service_order_support import Betrieb


@dataclass
class Planner:
    lift_1: uuid.UUID
    lift_2: uuid.UUID
    lea: uuid.UUID
    max: uuid.UUID


def make_planner(client, db_session, betrieb: Betrieb) -> Planner:
    """Two lifts and two people without working hours (so nothing warns of them) at the
    order's location; the planner's grid and slot length set."""

    lea = s.manager(client, db_session, betrieb.id, isDealerManager=False, firstName="Lea", lastName="Meier")
    max_ = s.manager(client, db_session, betrieb.id, isDealerManager=False, firstName="Max", lastName="Muster")
    made = Planner(
        lift_1=resource_service.create_workplace(
            db_session, dealership_id=betrieb.id, actor_id=betrieb.user_id, name="Bühne 1", location_id=betrieb.location_id
        ).id,
        lift_2=resource_service.create_workplace(
            db_session, dealership_id=betrieb.id, actor_id=betrieb.user_id, name="Bühne 2", location_id=betrieb.location_id
        ).id,
        lea=resource_service.create_person(
            db_session, dealership_id=betrieb.id, actor_id=betrieb.user_id, user_id=uuid.UUID(lea["id"]),
            location_id=betrieb.location_id,
        ).id,
        max=resource_service.create_person(
            db_session, dealership_id=betrieb.id, actor_id=betrieb.user_id, user_id=uuid.UUID(max_["id"]),
            location_id=betrieb.location_id,
        ).id,
    )
    db_session.commit()
    planning_support.set_setting(db_session, betrieb.id, "planning.grid_minutes", 15)
    planning_support.set_setting(db_session, betrieb.id, "planning.slot_minutes", 30)
    return made
