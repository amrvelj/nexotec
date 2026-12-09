// KAN-1090 — the highest mileage auto-i-dat's valuation is asked for: the server refuses a quote
// above it (`app/valuation/schemas/valuation.py::PROVIDER_QUOTE_MAX_MILEAGE`; held equal by
// `tests/test_kan1090_mileage_bounds_shared.py`). The mileage field itself takes up to
// `MAX_MILEAGE_KM` (an odometer's seven digits) — a valuation of a car above this bound is still
// saved; only the quote is not asked, and the dialog says so at the field.
export const PROVIDER_QUOTE_MAX_MILEAGE_KM = 2_000_000
