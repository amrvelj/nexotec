"""KAN-1604 — a coded field the provider sent and Nexotec has not mapped yet, as the catalogue variant's and the
configuration's reads name it (`services/unmapped_codes.py`)."""

from pydantic import Field

from app.core.schemas import CamelModel


class UnmappedCodeRead(CamelModel):
    field: str = Field(description="The empty coded field, by its API name (`fuelType`; a spec-block field without `spec.`).")
    code: str | None = Field(
        description="The code number; null when the provider sent a word or the Euronorm, which are never returned (ADR-044)."
    )
