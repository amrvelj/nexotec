"""The Betrieb's deductions over HTTP (KAN-1435)."""

import uuid
from decimal import Decimal
from typing import Annotated

from pydantic import AfterValidator, ConfigDict, Field, model_validator

from app.core.permissions import VALUATION_FIGURE
from app.core.schemas import CamelModel
from app.core.validators import DecimalStr
from app.valuation.services.deduction_presets import LABEL_LENGTH, LIMIT


def _clean_label(value: str) -> str:
    """One space between words, none around them; the length is judged on what is stored."""

    label = " ".join(value.split())
    if not label:
        raise ValueError("The label is empty.")
    if len(label) > LABEL_LENGTH:
        raise ValueError(f"The label is longer than {LABEL_LENGTH} characters.")
    return label


_Label = Annotated[str, AfterValidator(_clean_label)]
_Amount = Annotated[DecimalStr, Field(gt=0, max_digits=12, decimal_places=2)]


class DeductionPresetCreate(CamelModel):
    model_config = ConfigDict(extra="forbid")

    label: _Label
    # Gross CHF; left out or null, the row has no amount.
    amount: _Amount | None = None


class DeductionPresetUpdate(CamelModel):
    model_config = ConfigDict(extra="forbid")

    label: _Label | None = None
    amount: _Amount | None = None
    # The place the row moves to, 0 first; past the end it becomes the last.
    sort_index: Annotated[int, Field(ge=0, lt=LIMIT)] | None = None

    @model_validator(mode="after")
    def _only_the_amount_can_be_emptied(self) -> "DeductionPresetUpdate":
        for field in ("label", "sort_index"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null — leave it out to keep its value.")
        return self


class DeductionPresetRead(CamelModel):
    id: uuid.UUID
    label: str
    # Null when the Betrieb left it empty, and for a reader without prices (ADR-370).
    amount: Annotated[Decimal | None, VALUATION_FIGURE]
    sort_index: int
    version: int


class DeductionPresetList(CamelModel):
    items: list[DeductionPresetRead]
