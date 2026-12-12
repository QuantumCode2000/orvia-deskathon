from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


RequestId = Annotated[str, Field(min_length=1, max_length=100)]
Money = Annotated[Decimal, Field(ge=0, max_digits=9, decimal_places=2)]
Units = Annotated[int, Field(strict=True, ge=0, le=1_000_000)]


class ProductDraft(Input):
    name: Annotated[str, Field(min_length=1, max_length=120)] | None = None
    sku: Annotated[str, Field(min_length=1, max_length=48, pattern=r'^[A-Za-z0-9._-]+$')] | None = None
    category: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    price: Money | None = None
    cost: Money | None = None
    stock: Units | None = None
    minStock: Units | None = None


class Clarification(Input):
    original: Annotated[str, Field(min_length=1, max_length=2000)]
    question: Annotated[str, Field(min_length=1, max_length=500)]
    productDraft: ProductDraft | None = None
    proposalId: RequestId | None = None


class Command(Input):
    text: Annotated[str, Field(min_length=1, max_length=500)]
    requestId: RequestId
    clarification: Clarification | None = None
    previousReportId: RequestId | None = None
    recentIds: Annotated[list[RequestId], Field(max_length=6)] = []
    taskId: RequestId | None = None
    taskVersion: Annotated[int, Field(strict=True, ge=1)] | None = None
    taskAction: Literal['answer', 'resume', 'pause', 'cancel'] | None = None

    @model_validator(mode='after')
    def task_reference(self):
        if bool(self.taskId) != bool(self.taskVersion) or (self.taskAction and not self.taskId):
            raise ValueError('La tarea requiere su identificador y versión.')
        return self


class LegacyTurn(Command):
    sentAt: Annotated[int, Field(ge=0, le=8_640_000_000_000_000)]
    answeredAt: Annotated[int, Field(ge=0, le=8_640_000_000_000_000)] | None = None
    error: Annotated[str, Field(max_length=600)] | None = None


class Price(Input):
    price: Money


class ProductData(Price):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    sku: Annotated[str, Field(min_length=1, max_length=48, pattern=r'^[A-Za-z0-9._-]+$')]
    category: Annotated[str, Field(min_length=1, max_length=80)]
    cost: Money
    stock: Units
    minStock: Units


class Adjustment(Input):
    productId: Annotated[str, Field(min_length=1, max_length=64)]
    quantity: Annotated[int, Field(strict=True, ge=-1_000_000, le=1_000_000)]
    reason: Annotated[str, Field(min_length=1, max_length=240)]
    requestId: RequestId


class Modules(Input):
    modules: Annotated[list[str], Field(min_length=1, max_length=5)]
