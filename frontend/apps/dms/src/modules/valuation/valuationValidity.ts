// KAN-1652 — for how many days a valuation is valid: whole days within the bounds the server takes
// (`app/valuation/schemas/valuation.py`; held equal by `tests/valuation/test_kan1652_validity_bounds.py`).
export const MIN_VALIDITY_DAYS = 1
export const MAX_VALIDITY_DAYS = 365
export const DEFAULT_VALIDITY_DAYS = 30
