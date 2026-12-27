// KAN-1227: the longest number a Betrieb's number range can issue — an order, an offer, a contract,
// a stock or vehicle number. The server refuses a pattern whose numbers would be longer
// (`app/platform/organisation/services/number_range.py`, `MAX_NUMBER_LENGTH`), so a column sized for
// it (`meta.fitChars`) shows every such number whole, whatever pattern the Betrieb configured.
export const DOCUMENT_NUMBER_MAX_LENGTH = 16
