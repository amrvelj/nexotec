"""The Parts context's public contract (KAN-963; ADR-257, ADR-162).

The only door into `app.parts` for another context and for the composition roots. It hands
out functions, enums and plain values, never a mapped class.

Today: the registration of Parts' settings P1 to P7 (`app/setting_registry.py`), Parts'
export declaration (`app/export_registry.py`) and its item on the setup checklist — «at least
one article group» (`app/checklist_registry.py`, ADR-266). What Aftersales calls (decision 92; ADR-273: by calls of
the order only) joins with the tickets that build it: the search with KAN-964 (the line dialog),
ordering with KAN-1006, hold, release, book out and take back with KAN-965 and KAN-1007.
Parts never calls Aftersales back. For the worker's heartbeat: the age of the stalest supplier
and location label (`oldest_supplier_label_age_seconds`, `oldest_location_label_age_seconds`,
ADR-267). For the type generator: the articles
list's grid schema (`article_grid_schema`).
"""

from app.parts.services.article_grid import article_grid_schema
from app.parts.services.data_export import PartsExporter
from app.parts.services.locations import oldest_location_label_age_seconds
from app.parts.services.parts_settings import register_settings
from app.parts.services.setup_checklist import article_groups_checklist_item
from app.parts.services.suppliers import oldest_supplier_label_age_seconds

__all__ = [
    "PartsExporter",
    "article_grid_schema",
    "article_groups_checklist_item",
    "oldest_location_label_age_seconds",
    "oldest_supplier_label_age_seconds",
    "register_settings",
]
