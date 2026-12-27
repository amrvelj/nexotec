"""When Sales writes a contract's document by itself (KAN-955; Anto, 2026-12-11): creating a
contract generates its document, so a confirmed contract without one cannot arise. Both moments
write in their caller's transaction and never commit; `document.write_contract_document` is the one
writer, «Dokument generieren» included.

- **Creation** writes it when there is something to print: a buyer, a car and a price somebody
  entered. A contract started from a contact, or from an unfinished offer, has none yet; nor has
  one the Betrieb's texts cannot print (KAN-1329): that holds the signing, not the contract.
- **Signing** writes one when what the contract prints now is not what its newest document says,
  or when it has none: the document of a signed contract says what was signed. That includes the
  delivery day the confirmation names (KAN-1563), and the car, the buyer's address and the legal
  texts (KAN-1329). What cannot be printed is refused before anything is reserved, never after.

An edit of the pending contract writes none (version on generation, never on edit), and neither does
anything agreed after the signature.
"""

import dataclasses
import logging
import uuid

from sqlalchemy.orm import Session

from app.core.base import utcnow
from app.core.errors import ConflictError, UnprocessableEntityError
from app.platform.public import PLACEHOLDER_UNRESOLVED
from app.sales.models.contract import SalesContract
from app.sales.models.document import DocumentOwnerType
from app.sales.services.contract_completeness import has_base_price, has_vehicle
from app.sales.services.contract_terms import CONTRACT_TEXT_MISSING, FrozenTerms, terms_of
from app.sales.services.document import (
    ContractPrint,
    list_documents,
    print_contract,
    printed_buyer_address,
    write_contract_document,
)

logger = logging.getLogger(__name__)

# What the Betrieb puts right in its standard texts: a token nobody can fill (A-RULE-4), and a legal
# text every contract states and the Betrieb switched off (KAN-1329).
_TEXT_REFUSALS = frozenset({PLACEHOLDER_UNRESOLVED, CONTRACT_TEXT_MISSING})


def write_document_at_creation(db: Session, *, contract: SalesContract, actor_id: uuid.UUID | None) -> None:
    """The document of the contract just created. The Betrieb's texts do not stop the contract
    (`_TEXT_REFUSALS`): it stays without a document, «Dokument generieren» names the text, and the
    confirmation refuses until it prints."""

    if contract.contact_id is None or not has_vehicle(contract) or not has_base_price(contract):
        return
    try:
        write_contract_document(db, contract=contract, actor_id=actor_id)
    except (ConflictError, UnprocessableEntityError) as exc:
        # Raised while the content is built, so before a row is added.
        reason = (exc.details or {}).get("reason")
        if reason not in _TEXT_REFUSALS:
            raise
        logger.warning("sales: contract %s was created without its document: %s", contract.id, reason)


def require_printable(db: Session, contract: SalesContract) -> None:
    """Refuses a signing whose document could not be printed (422, 409), whether or not an earlier
    one exists: called before the confirmation consumes or reserves anything."""

    print_contract(db, contract, at=utcnow())


@dataclasses.dataclass(frozen=True)
class SignedPaper:
    """What the signed version freezes of the paper signed: its legal texts (KAN-1329) and the lines
    under the buyer's name (KAN-1623)."""

    terms: FrozenTerms
    buyer_address: list[str]


def write_document_at_signing(db: Session, *, contract: SalesContract, actor_id: uuid.UUID | None) -> SignedPaper:
    """The document of the contract being signed, unless its newest one says the same already.
    Returns what the signed version freezes of that paper: its legal texts (KAN-1329) and the
    buyer's address on it (KAN-1623). Called
    while the contract is still pending, which is what renders those texts, and once the car's facts
    and the delivery day are flushed: what the confirmation itself writes that the document prints.

    Compared is the whole print, dated as the newest document was: the day it was printed is no
    change, and neither is its version. Everything else on the paper is one, a standard text, the
    VAT rate or the letterhead the Betrieb changed since included."""

    documents = list_documents(
        db, tenant_id=contract.tenant_id, owner_type=DocumentOwnerType.CONTRACT, owner_id=contract.id
    )
    if documents:
        newest = documents[0]
        printed = print_contract(db, contract, at=newest.rendered_at)
        if ContractPrint.of(newest) == printed:
            return SignedPaper(terms=printed.terms, buyer_address=printed_buyer_address(printed.content))
    written = write_contract_document(db, contract=contract, actor_id=actor_id)
    return SignedPaper(
        terms=terms_of(db, contract, at=written.rendered_at),
        buyer_address=printed_buyer_address(ContractPrint.of(written).content),
    )
