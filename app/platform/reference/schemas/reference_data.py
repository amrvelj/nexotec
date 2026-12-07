import datetime as dt
import uuid

from pydantic import Field, model_validator

from app.core.schemas import CamelModel
from app.platform.reference.schemas.patch import refuse_null_on_not_null_fields


class ReferenceValueCreate(CamelModel):
    """list_code is not part of the body — it comes from the
    POST /v1/reference-data/{list_code} path, same shape as User under Dealership.
    """

    value_code: str = Field(max_length=64, min_length=1)
    label_de: str = Field(max_length=200, min_length=1)
    label_fr: str = Field(max_length=200, min_length=1)
    label_it: str = Field(max_length=200, min_length=1)
    label_en: str = Field(max_length=200, min_length=1)
    sort_order: int = 0
    active: bool = True


class ReferenceValueUpdate(CamelModel):
    """value_code is immutable — other entities reference it by that string,
    so it isn't offered as an update field (PATCH is labels/ordering/active
    only).
    """

    label_de: str | None = Field(default=None, max_length=200, min_length=1)
    label_fr: str | None = Field(default=None, max_length=200, min_length=1)
    label_it: str | None = Field(default=None, max_length=200, min_length=1)
    label_en: str | None = Field(default=None, max_length=200, min_length=1)
    sort_order: int | None = None
    active: bool | None = None

    @model_validator(mode="after")
    def _not_null_fields_are_not_cleared(self) -> "ReferenceValueUpdate":
        # KAN-312: every column here is NOT NULL.
        refuse_null_on_not_null_fields(self)
        return self


class ReferenceValueRead(CamelModel):
    id: uuid.UUID
    list_code: str
    value_code: str
    label_de: str
    label_fr: str
    label_it: str
    label_en: str
    sort_order: int
    active: bool
    version: int
    created_at: dt.datetime
    updated_at: dt.datetime
    created_by: uuid.UUID | None
    updated_by: uuid.UUID | None


class ReferenceValuePage(CamelModel):
    items: list[ReferenceValueRead]
    next_cursor: str | None


class ReferenceValueList(CamelModel):
    list_code: str
    items: list[ReferenceValueRead]


class ReferenceValueBatch(CamelModel):
    """KAN-940 — the batched read: each list asked that exists, in the order
    asked, with every value (retired included); the codes no list carries."""

    lists: list[ReferenceValueList]
    unknown_list_codes: list[str]
