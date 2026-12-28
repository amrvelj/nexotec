"""The envelope every `sales.offer.*` fact carries (ADR-202, ADR-253; KAN-928 PR-2).

One entity's events share a payload shape: `offerId` and `offerNumber`, as every
`sales.contract.*` carries `contractId` and `contractNumber`
(`contract_events.contract_envelope`). Additive only — consumers never require
`offerId` (rows written before it lack the key). `offerNumber` is null in the
facts of a draft, which has no number yet (KAN-1695)."""

from app.sales.models.offer import SalesOffer


def offer_envelope(offer: SalesOffer) -> dict[str, str | None]:
    return {"offerId": str(offer.id), "offerNumber": offer.offer_number}
