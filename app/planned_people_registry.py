"""Tells worktime whom planning plans (KAN-1873, ADR-522). A composition root directly under app/, like
app.configuration_host_registry.

Worktime shows the kind of an absence to who plans the person, and sits below planning, so it may not ask
it. Not registered, it takes nobody for planned and the planner reads «Abwesend».

Called by app.main (the API) and app.worker.
"""

from app.planning.public import planned_user_ids
from app.worktime.public import register_planned_people


def register_planned_people_reader() -> None:
    register_planned_people(planned_user_ids)
