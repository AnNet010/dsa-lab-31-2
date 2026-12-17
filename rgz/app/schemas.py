from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Status = Literal[
    "draft", "on_review", "revision", "checks", "ready",
    "rejected", "expired", "completed",
]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Department = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Amount = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
Quantity = Annotated[int, Field(gt=0)]


class CreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: ShortText
    department: Department
    supplier: ShortText
    quantity: Quantity
    amount: Amount
    justification: ShortText


class ActionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    comment: str | None = None
    title: ShortText | None = None
    department: Department | None = None
    supplier: ShortText | None = None
    quantity: Quantity | None = None
    amount: Amount | None = None
    justification: ShortText | None = None
    budget_ok: bool | None = None
    supplier_ok: bool | None = None


class RequestOut(CreateRequest):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    number: str
    status: Status
    created_at: datetime
    updated_at: datetime
    budget_ok: bool | None
    supplier_ok: bool | None


class HistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    request_id: UUID
    action: str
    from_status: Status | None
    to_status: Status
    actor_role: str
    actor: str
    comment: str | None
    occurred_at: datetime


class RequestList(BaseModel):
    items: list[RequestOut]
    total: int


class ActionsOut(BaseModel):
    actions: list[str]


class HealthOut(BaseModel):
    status: str
    db: str


class ErrorOut(BaseModel):
    error: str
    detail: str
