"""When Sales writes a contract's document by itself (KAN-955; Anto, 2026-12-11): creating a
contract generates its document, so a confirmed contract without one cannot arise. Both moments
write in their caller's transaction and never commit; `document.write_contract_document` is the one
writer, «Dokument generieren» included.

- **Creation** writes it when there is something to print: a buyer, a car and a price somebody
  entered. A contract started from a contact, or from an unfinished offer, has none yet.
- **Signing** writes one when what the contract prints now is not what its newest document says,
  or when it has none: the document of a signed contract says what was signed. That includes the
  delivery day the confirmation names (KAN-1563). What cannot be printed is refused before
  anything is reserved, never after.

An edit of the pending contract writes none (version on generation, never on edit), and neither does
anything agreed after the signature.
"""

import logging
import uuid

from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import UnprocessableEntityError
from app.platform.public import PLACEHOLDER_UNRESOLVED
from app.sales.models.contract import SalesContract
from app.sales.models.document import DocumentOwnerType
from app.sales.services.contract_completeness import has_base_price, has_vehicle
from app.sales.services.document import ContractPrint, list_documents, print_contract, write_contract_document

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


def require_printable(db: Session, contract: SalesContract) -> None:
    """Refuses a signing whose document could not be printed (422), whether or not an earlier one
    exists: called before the confirmation consumes or reserves anything."""

    print_contract(db, contract, dated=utcnow().date())


def write_document_at_signing(db: Session, *, contract: SalesContract, actor_id: uuid.UUID | None) -> None:
    """The document of the contract being signed, unless its newest one says the same already.
    Called once everything the confirmation itself writes and the document prints is flushed: the
    delivery day, and the car's name.

    Compared is the whole print, dated as the newest document was: the day it was printed is no
    change, and neither is its version. Everything else on the paper is one, a standard text, the
    VAT rate or the letterhead the Betrieb changed since included."""

    documents = list_documents(
        db, tenant_id=contract.tenant_id, owner_type=DocumentOwnerType.CONTRACT, owner_id=contract.id
    )
    if documents:
        newest = documents[0]
        if ContractPrint.of(newest) == print_contract(db, contract, dated=newest.rendered_at.date()):
            return
    write_contract_document(db, contract=contract, actor_id=actor_id)
