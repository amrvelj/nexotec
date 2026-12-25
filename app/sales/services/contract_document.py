"""When Sales writes a contract's document by itself (KAN-955; Anto, 2026-12-11): creating a
contract generates its document, so a confirmed contract without one cannot arise. Both moments
write in their caller's transaction and never commit; `document.write_contract_document` is the one
writer, «Dokument generieren» included.

- **Creation** writes it when there is something to print: a buyer, a car and a price somebody
  entered. A contract started from a contact, or from an unfinished offer, has none yet.
- **Confirmation** writes it when none exists. What cannot be printed is refused before anything is
  reserved, never after.

A document that exists is kept as it is: an edit of the pending contract makes no new one here, as
it makes none anywhere (version on generation, never on edit).
"""

import logging
import uuid

from sqlalchemy.orm import Session

from app.core.errors import UnprocessableEntityError
from app.platform.public import PLACEHOLDER_UNRESOLVED
from app.sales.models.contract import SalesContract
from app.sales.models.document import DocumentOwnerType
from app.sales.services.contract_completeness import has_base_price, has_vehicle
from app.sales.services.deal_projection import count_documents
from app.sales.services.document import contract_document_content, write_contract_document

logger = logging.getLogger(__name__)


def write_document_at_creation(db: Session, *, contract: SalesContract, actor_id: uuid.UUID | None) -> None:
    """The document of the contract just created. A standard text with a token nobody can fill
    (A-RULE-4) does not stop the contract: it stays without a document, «Dokument generieren» names
    the token, and the confirmation refuses until it prints."""

    if contract.contact_id is None or not has_vehicle(contract) or not has_base_price(contract):
        return
    try:
        write_contract_document(db, contract=contract, actor_id=actor_id)
    except UnprocessableEntityError as exc:
        # Raised while the content is built, so before a row is added.
        if (exc.details or {}).get("reason") != PLACEHOLDER_UNRESOLVED:
            raise
        logger.warning("sales: contract %s was created without its document: %s", contract.id, PLACEHOLDER_UNRESOLVED)


def signing_writes_document(db: Session, contract: SalesContract) -> bool:
    """Whether the confirmation has to write the contract's document. Builds it once to find out
    that it can be printed: called before the confirmation consumes or reserves anything."""

    existing = count_documents(
        db, tenant_id=contract.tenant_id, owner_type=DocumentOwnerType.CONTRACT, owner_id=contract.id
    )
    if existing:
        return False
    contract_document_content(db, contract)
    return True
