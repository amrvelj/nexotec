"""The Parts context's public contract (KAN-963; ADR-257, ADR-162).

The only door into `app.parts` for another context and for the composition roots. It hands
out functions, enums and plain values, never a mapped class.

Today: the registration of Parts' settings P1 to P7 (`app/setting_registry.py`) and Parts'
export declaration (`app/export_registry.py`). What Aftersales calls — search, hold, release,
order, book out, take back (decision 92) — joins with the tickets that build it (KAN-964 on).
Parts never calls Aftersales back.
"""

from app.parts.services.data_export import PartsExporter
from app.parts.services.parts_settings import register_settings

__all__ = ["PartsExporter", "register_settings"]
