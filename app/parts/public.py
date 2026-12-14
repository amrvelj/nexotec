"""The Parts context's public contract (KAN-963; ADR-257, ADR-162).

The only door into `app.parts` for another context and for the composition roots. It hands
out functions, enums and plain values, never a mapped class.

Today: the registration of Parts' settings P1 to P7 (`app/setting_registry.py`), Parts'
export declaration (`app/export_registry.py`) and its item on the setup checklist — «at least
one article group» (`app/checklist_registry.py`, ADR-266). What Aftersales calls (decision 92; ADR-273: by calls of
the order only) joins with the tickets that build it: ordering with KAN-1006, hold, release, book out and take back with KAN-965 and KAN-1007.
Parts never calls Aftersales back.

The article on a line (KAN-964 PR-4): `article_for_line` and `search_articles` hand Aftersales
an article as a line takes it at the order's location — number, name, unit, «in the house», the
price proposed now in the order of decision 105 with its source and basis, and the purchase price
(the line's cost) — as plain values (`ArticleForLine`); `article_labels` the numbers and names for
the order's nightly label refresh; `articles_for_package`, `search_articles_for_package` and `active_articles_by_number` an
article as the service catalogue keeps it and finds it in a sister Betrieb's copy (KAN-964 PR-6); `check_quantity` the one rule for a quantity field (section 3.1). A part bought for an order (KAN-1006 PR-1; ADR-273, ADR-275, ADR-356): the calls of the order,
Parts first, each committing on the session the caller hands in — `order_for_purposes`
(«Bestellt»), `mark_arrived`, `take_back_arrival` (also the compensating call),
`change_expected_date`, and from the list «Teile ohne Auftrag» `assign_to_purpose` (KAN-1006 PR-2,
«Für anderen Auftrag») — each naming the line's purpose reference and a sequence that only
rises; `shares_of` the shares as the order draws them; `purchase_places` where every bought piece
lies, with its value (section 3.11). For the worker's heartbeat: the age of the stalest supplier
and location label (`oldest_supplier_label_age_seconds`, `oldest_location_label_age_seconds`,
ADR-267). For the type generator: the articles
list's grid schema (`article_grid_schema`). For Aftersales' nightly reconciliation only (KAN-1141,
ADR-107): `article_not_of_dealership`, a line naming no article of its Betrieb.
"""

from app.parts.models.purchase import PlacedVia
from app.parts.services.article_for_line import (
    ArticleForLine,
    ArticleForPackage,
    ArticleLabel,
    active_articles_by_number,
    article_for_line,
    article_labels,
    articles_for_package,
    search_articles,
    search_articles_for_package,
)
from app.parts.services.article_grid import article_grid_schema
from app.parts.services.article_prices import PriceSource
from app.parts.services.data_export import PartsExporter
from app.parts.services.field_rules import check_quantity
from app.parts.services.locations import oldest_location_label_age_seconds
from app.parts.services.parts_settings import register_settings
from app.parts.services.purchase_reads import purchase_places, shares_of
from app.parts.services.purchase_values import (
    Arrival,
    ArrivalTakenBack,
    Arrived,
    Ordered,
    PartWithoutOrderView,
    PlacedPieces,
    PurchaseLineOrder,
    Purpose,
    Share,
    ShareOrder,
    ShareState,
    Superseded,
    TakenFromList,
    WrittenOff,
)
from app.parts.services.purchases import change_expected_date, mark_arrived, order_for_purposes, take_back_arrival
from app.parts.services.reconciliation_targets import article_not_of_dealership
from app.parts.services.setup_checklist import article_groups_checklist_item
from app.parts.services.suppliers import oldest_supplier_label_age_seconds
from app.parts.services.without_order import assign_to_purpose, parts_without_order, write_off

__all__ = [
    "Arrival",
    "ArrivalTakenBack",
    "Arrived",
    "ArticleForLine",
    "ArticleForPackage",
    "ArticleLabel",
    "Ordered",
    "PartWithoutOrderView",
    "PartsExporter",
    "PlacedPieces",
    "PlacedVia",
    "PriceSource",
    "PurchaseLineOrder",
    "Purpose",
    "Share",
    "ShareOrder",
    "ShareState",
    "Superseded",
    "TakenFromList",
    "WrittenOff",
    "active_articles_by_number",
    "article_for_line",
    "article_grid_schema",
    "article_groups_checklist_item",
    "article_labels",
    "article_not_of_dealership",
    "articles_for_package",
    "assign_to_purpose",
    "change_expected_date",
    "check_quantity",
    "mark_arrived",
    "oldest_location_label_age_seconds",
    "oldest_supplier_label_age_seconds",
    "order_for_purposes",
    "parts_without_order",
    "purchase_places",
    "register_settings",
    "search_articles",
    "search_articles_for_package",
    "shares_of",
    "take_back_arrival",
    "write_off",
]
