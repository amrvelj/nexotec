"""KAN-1058 — the OpenAPI contract says what an omitted and an explicit-null `advisorId` mean.

Since KAN-1046 `POST /v1/contacts` reads an omitted `advisorId` as «the acting user» (D-24) and
`advisorId: null` as «no advisor». An API client reads the contract, not a Python comment, so
both readings live in the field's description.
"""

from app.main import app


def test_contact_create_advisor_id_states_both_readings_in_the_contract():
    field = app.openapi()["components"]["schemas"]["ContactCreate"]["properties"]["advisorId"]
    description = field.get("description", "")
    assert "Omitted: the acting user becomes the advisor" in description, field
    assert "null: the contact has no advisor" in description, field
