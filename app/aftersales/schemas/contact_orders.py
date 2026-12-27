"""A contact's workshop orders in numbers (KAN-1668)."""

import uuid

from app.core.schemas import CamelModel


class ContactOrderCounts(CamelModel):
    contact_id: uuid.UUID
    open: int
    done: int
