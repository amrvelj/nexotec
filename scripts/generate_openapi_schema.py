"""Dumps the FastAPI app's own OpenAPI schema for frontend type generation.

Imports app.main directly rather than booting a server, so this runs in CI
without Postgres — app.openapi() needs the app object built, not a live
database (SQLAlchemy engines connect lazily). See KAN-35.
"""

import json
from pathlib import Path

from app.aftersales.public import service_order_grid_schema
from app.contact.public import contact_grid_schema
from app.inventory.public import stock_item_grid_schema
from app.main import app
from app.parts.public import article_grid_schema
from app.platform.public import (
    dealership_support_session_grid_schema,
    platform_support_session_grid_schema,
    staff_change_grid_schema,
    user_grid_schema,
)
from app.sales.public import deal_grid_schema
from app.valuation.public import valuation_grid_schema
from app.vehicle.public import catalogue_variant_grid_schema, vehicle_grid_schema

OUTPUT_PATH = Path(__file__).resolve().parent.parent / "frontend" / "apps" / "dms" / "openapi.json"
# KAN-461: each list endpoint's served grid schema, as the SPA's architecture
# test reads it (grid-filters-are-applied.test.ts) without a running backend.
# tests/test_kan461_grid_schemas_file.py fails when it is stale.
GRID_SCHEMAS_PATH = OUTPUT_PATH.parent / "src" / "api" / "gridSchemas.json"
# Each through its context's `public` (ADR-047: a script reaches other contexts only there).
GRID_SCHEMAS = {
    # KAN-461 PR-2: the Contacts list.
    "/v1/contacts": contact_grid_schema,
    "/v1/inventory/stock-items": stock_item_grid_schema,
    # KAN-848: the workshop order list.
    "/v1/service-orders": service_order_grid_schema,
    # KAN-963: the articles list (the path's Betrieb is the token's).
    "/v1/dealerships/{dealership_id}/parts/articles": article_grid_schema,
    # KAN-461 PR-3: the Vehicles list (its rows are `filtered` of the one search box, FR-V-06).
    "/v1/vehicle-mdm/search": vehicle_grid_schema,
    # KAN-461 PR-4a: the valuation list.
    "/v1/valuations": valuation_grid_schema,
    # KAN-461 PR-4b: the Users list of Dealer Administration (the path's Betrieb is the token's).
    "/v1/dealerships/{dealership_id}/users": user_grid_schema,
    # KAN-1231: the support-session log — the Betrieb's own, and the platform-wide one (staff only).
    "/v1/dealerships/{dealership_id}/support-sessions": dealership_support_session_grid_schema,
    "/v1/platform/support-sessions": platform_support_session_grid_schema,
    # KAN-914: «Änderungen durch Nexotec», beside the Betrieb's support-session log.
    "/v1/dealerships/{dealership_id}/staff-changes": staff_change_grid_schema,
    # KAN-461 PR-4c: the Sales list («Offerten & Verträge»).
    "/v1/sales/deals": deal_grid_schema,
    # KAN-461 PR-4d: the catalogue grid (a page of the brand's stored tree).
    "/v1/catalogue/variants": catalogue_variant_grid_schema,
}


def grid_schemas_document() -> str:
    schemas = {
        path: schema().model_dump(mode="json", by_alias=True) for path, schema in GRID_SCHEMAS.items()
    }
    return json.dumps(schemas, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> None:
    schema = app.openapi()
    OUTPUT_PATH.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n")
    print(f"Wrote {OUTPUT_PATH} ({len(schema['paths'])} paths, {len(schema['components']['schemas'])} schemas)")
    GRID_SCHEMAS_PATH.write_text(grid_schemas_document())
    print(f"Wrote {GRID_SCHEMAS_PATH} ({len(GRID_SCHEMAS)} grid schema(s))")


if __name__ == "__main__":
    main()
