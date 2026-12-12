"""The envelope every `sales.contract.*` fact carries (ADR-202, ADR-253; KAN-926, KAN-928).

One entity's events share a payload shape: `contractId`, `contractNumber` and,
since KAN-928, `reopenCount` — which life of the contract the fact is of (a
reopen starts a new one), so a consumer merging the facts out of order never
lets a cancellation of the first life close the second (ADR-347). Additive
only — consumers never require the keys (rows written before lack them; a
missing `reopenCount` means 0)."""

from app.sales.models.contract import SalesContract


def contract_envelope(contract: SalesContract) -> dict[str, str | int]:
    return {
        "contractId": str(contract.id),
        "contractNumber": contract.contract_number,
        "reopenCount": contract.reopen_count or 0,
    }
