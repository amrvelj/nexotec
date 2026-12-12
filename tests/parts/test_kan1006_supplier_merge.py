"""KAN-1006 PR-1 (slice 2, section 6: «Customers: a contact was merged → Parts: the supplier of an
article and of a purchase»; ADR-267 (1)): a purchase order follows its supplier when two contacts
merge, and every foreign key to `parts_supplier` is moved by `move_to_survivor`."""

import uuid

from sqlalchemy import select

import app.model_registry  # noqa: F401 — maps every context's models
from app.core.outbox_model import OutboxMessage
from app.db import Base
from app.parts.consumers import handle_contact_merged_message
from app.parts.models.purchase import PurchaseOrder
from app.parts.models.supplier import Supplier
from app.parts.services import suppliers
from app.parts.services.supplier_references import REPOINTED
from tests.contact.test_contact_vehicle_party_close_rule import _merge
from tests.parts import purchase_support as b
from tests.stock_support import supplier_contact


def test_a_purchase_order_follows_its_supplier_to_the_surviving_contact(client, db_session):
    g = b.garage(client, db_session)
    ordered = b.order(db_session, g, b.line(g.pads, 2, b.share(g.purpose(uuid.uuid4()), 2)))
    survivor = supplier_contact(db_session, tenant_id=g.dealership_id, name="Teile Muster Holding AG", business=True)
    # The survivor has a row of its own, so the duplicate's row is folded into it and deleted.
    suppliers.ensure_supplier_row(
        db_session, dealership_id=g.dealership_id, group_id=g.group_id, contact_id=survivor, actor_id=None
    )
    db_session.commit()

    _merge(db_session, g.supplier_id, survivor, g.group_id)
    db_session.commit()
    message = db_session.scalars(
        select(OutboxMessage).where(OutboxMessage.event_type == "contact.merged", OutboxMessage.aggregate_id == g.supplier_id)
    ).one()
    handle_contact_merged_message(db_session, message)
    db_session.commit()

    db_session.expire_all()
    order = db_session.get(PurchaseOrder, ordered.purchase_order_id)
    assert db_session.get(Supplier, order.supplier_id).contact_id == survivor
    assert order.version == 2
    assert db_session.scalars(select(Supplier.contact_id).where(Supplier.tenant_id == g.dealership_id)).all() == [survivor]


def test_every_foreign_key_to_the_supplier_row_is_moved_when_contacts_merge():
    pointing = {
        (table.name, element.parent.name)
        for table in Base.metadata.tables.values()
        for constraint in table.foreign_key_constraints
        for element in constraint.elements
        if element.column.table.name == "parts_supplier" and element.parent.name != "tenant_id"
    }
    assert pointing == REPOINTED
