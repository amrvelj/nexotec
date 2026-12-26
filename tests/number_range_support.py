"""KAN-1335: a number for a record a test inserts itself, past the service that
would number it. The nightly reconciliation reports a record whose number its
Betrieb's range has not handed out, so an inserted record takes its number from
the range, as a real one does."""

import uuid

from sqlalchemy.orm import Session

from app.platform.public import NumberRangeDocumentType, allocate_number


def range_number(db: Session, tenant_id: uuid.UUID, document_type: NumberRangeDocumentType) -> str:
    return allocate_number(db, dealership_id=tenant_id, document_type=document_type).number


def offer_number(db: Session, tenant_id: uuid.UUID) -> str:
    return range_number(db, tenant_id, NumberRangeDocumentType.OFFER)


def contract_number(db: Session, tenant_id: uuid.UUID) -> str:
    return range_number(db, tenant_id, NumberRangeDocumentType.SALES_CONTRACT)


def stock_number(db: Session, tenant_id: uuid.UUID) -> str:
    return range_number(db, tenant_id, NumberRangeDocumentType.STOCK_NUMBER)


def parts_order_number(db: Session, tenant_id: uuid.UUID) -> str:
    return range_number(db, tenant_id, NumberRangeDocumentType.PARTS_ORDER)
