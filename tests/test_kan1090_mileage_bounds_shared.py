"""KAN-1090 — the SPA's mileage bounds are the server's own, held equal here: the shared mileage
field's `MAX_MILEAGE_KM` is the workshop's `stays.MAX_MILEAGE`, and the valuation dialog's
`PROVIDER_QUOTE_MAX_MILEAGE_KM` is the bound the provider quote's request refuses above. A value
between the two passes the field and is said at it before the quote is asked, never refused by the
server after it.
"""

import re
from pathlib import Path

from app.aftersales.services.stays import MAX_MILEAGE
from app.valuation.schemas.valuation import PROVIDER_QUOTE_MAX_MILEAGE, ProviderQuoteRequest

_SRC = Path(__file__).resolve().parents[1] / "frontend/apps/dms/src"


def _ts_constant(relative: str, name: str) -> int:
    source = (_SRC / relative).read_text(encoding="utf-8")
    match = re.search(rf"export const {name} = ([\d_]+)\n", source)
    assert match, f"{relative} no longer declares {name} as a number literal"
    return int(match.group(1).replace("_", ""))


def test_the_mileage_fields_bound_is_the_workshops():
    assert _ts_constant("shared/mileage.ts", "MAX_MILEAGE_KM") == MAX_MILEAGE


def test_the_valuation_dialogs_quote_bound_is_the_quote_requests():
    maximum = ProviderQuoteRequest.model_json_schema()["properties"]["mileage"]["anyOf"][0]["maximum"]
    assert maximum == PROVIDER_QUOTE_MAX_MILEAGE
    assert _ts_constant("modules/valuation/providerQuoteMileage.ts", "PROVIDER_QUOTE_MAX_MILEAGE_KM") == PROVIDER_QUOTE_MAX_MILEAGE
