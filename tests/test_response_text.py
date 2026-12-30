"""KAN-1836: `tests/response_text.py` takes the ids and times out of a body, and nothing else.

`test_the_test_endpoint_answers_200_with_an_error_status_never_500` failed once in a full check
because the Betrieb's random id read `...-c788-401b-...` and the test looked for `401` in the raw
text. These cases pin both halves of the repair: such an id no longer counts as a leak, and the
leaked sentence itself still does.
"""

import json
import uuid

from tests.response_text import without_ids_and_times


def _dealer_body(tenant_id: str, last_error: str | None) -> str:
    return json.dumps(
        {
            "id": str(uuid.uuid4()),
            "tenantId": tenant_id,
            "status": "error",
            "lastFailure": "credentials_refused",
            "lastError": last_error,
            "lastTestedAt": "2026-12-28T14:46:24.351234+00:00",
            "updatedAt": "2026-12-28T14:46:20.004321Z",
        }
    )


def test_an_id_holding_401_is_no_leak():
    body = _dealer_body("0f3a9c2e-c788-401b-9d2e-5a1b2c3d4e5f", None)
    assert "401" in body  # what the raw text assertion tripped over
    assert "401" not in without_ids_and_times(body)


def test_the_technical_sentence_handed_to_a_dealer_is_still_found():
    body = _dealer_body("0f3a9c2e-c788-401b-9d2e-5a1b2c3d4e5f", "identapi_captions: HTTP 401 at the token endpoint")
    assert "401" in without_ids_and_times(body)


def test_a_timestamp_holding_a_price_is_no_leak_but_the_price_is_found():
    quiet = _dealer_body(str(uuid.uuid4()), None)
    assert "24.35" in quiet and "20.00" in quiet
    assert "24.35" not in without_ids_and_times(quiet) and "20.00" not in without_ids_and_times(quiet)
    priced = json.dumps({"listPrice": "24.35", "at": "2026-12-28T14:46:24.351234Z"})
    assert "24.35" in without_ids_and_times(priced)


def test_dates_and_ids_are_replaced_by_placeholders():
    text = "a 0F3A9C2E-C788-401B-9D2E-5A1B2C3D4E5F b 2026-12-28 c 2026-12-28T14:46 d 2026-12-28 14:46:24.1+0100"
    assert without_ids_and_times(text) == "a <id> b <time> c <time> d <time>"
