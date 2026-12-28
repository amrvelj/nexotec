import type { SalesOfferRead } from '../../../../api/types'

/** Nothing was entered since it was created: no save yet, and no contact, car or trade-in it started
 * with (a copy starts at version 1 too). «Leasing» is always a «placeholder» for the server, never
 * «not_started» (`priced_deal.py`). */
export function isUntouchedOffer(offer: SalesOfferRead): boolean {
  return (
    offer.version === 1 && offer.contactId == null && offer.vehicleSource == null &&
    (offer.containers ?? []).every((container) => container.status === 'not_started' || container.status === 'placeholder')
  )
}
