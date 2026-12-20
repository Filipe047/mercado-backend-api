from __future__ import annotations
from datetime import date as DateValue, datetime
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, EmailStr, StringConstraints, HttpUrl, TypeAdapter, field_validator, model_validator
from decimal import Decimal

# Keep aliases stable for the Angular API contract.
def to_camel(value: str) -> str:
    parts = value.split("_")
    return parts[0] + "".join(part[:1].upper() + part[1:] for part in parts[1:])

class APIModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, from_attributes=True, use_enum_values=True, extra="forbid")

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=160)]
NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
PositiveQuantity = Annotated[int, Field(gt=0)]
NonNegativeQuantity = Annotated[int, Field(ge=0)]
PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=2)]
HTTP_URL_ADAPTER = TypeAdapter(HttpUrl)
ImageURL = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500), Field(json_schema_extra={"format": "uri"})]

class CustomerCreate(APIModel):
    name: Name
    email: EmailStr
    phone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=40)]
    marketing_opt_in: bool = False
    marketing_consent_at: datetime | None = None
class CustomerUpdate(APIModel):
    name: Name | None = None
    email: EmailStr | None = None
    phone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=40)] | None = None
    favorite: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None = None
    status: Literal["Ativo", "Novo", "Inativo"] | None = None
    marketing_opt_in: bool | None = None
    marketing_consent_at: datetime | None = None
class CustomerOut(APIModel):
    id: str
    card_id: str
    name: str
    email: str
    phone: str
    since: DateValue
    spend: float
    visits: int
    favorite: str
    status: Literal['Ativo', 'Novo', 'Inativo']
    marketing_opt_in: bool = False
    marketing_consent_at: datetime | None = None
class ProductCreate(APIModel):
    name: Name
    category: NonEmpty
    price: PositiveMoney
    unit: NonEmpty
    on_hand: NonNegativeQuantity = 0
    minimum: NonNegativeQuantity = 0
    barcode: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)] | None = None
    image_url: ImageURL | None = None
    nutrition_serving_size: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None = None
    nutrition_energy_kcal: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    nutrition_protein_g: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    nutrition_carbs_g: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    nutrition_fat_g: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    nutrition_fiber_g: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    nutrition_source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)] | None = None
    nutrition_verified: bool = False

    @field_validator("image_url")
    @classmethod
    def validate_image_url(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                HTTP_URL_ADAPTER.validate_python(value)
            except ValueError as exc:
                raise ValueError("A imagem deve usar uma URL HTTP ou HTTPS válida.") from exc
        return value

    @model_validator(mode="after")
    def require_verified_nutrition_source(self):
        values = (self.nutrition_energy_kcal, self.nutrition_protein_g, self.nutrition_carbs_g, self.nutrition_fat_g, self.nutrition_fiber_g)
        if self.nutrition_verified and (not self.nutrition_source or not self.nutrition_serving_size or not any(value is not None for value in values)):
            raise ValueError("Para confirmar os valores nutricionais, indique a porção, a fonte e pelo menos um nutriente.")
        return self
class ProductUpdate(APIModel):
    name: Name | None = None
    category: NonEmpty | None = None
    price: PositiveMoney | None = None
    unit: NonEmpty | None = None
    icon: str | None = None
    tone: str | None = None
    active: bool | None = None
    image_url: ImageURL | None = None
    nutrition_serving_size: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)] | None = None
    nutrition_energy_kcal: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    nutrition_protein_g: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    nutrition_carbs_g: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    nutrition_fat_g: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    nutrition_fiber_g: Decimal | None = Field(default=None, ge=0, max_digits=12, decimal_places=3)
    nutrition_source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)] | None = None
    nutrition_verified: bool | None = None

    @field_validator("image_url")
    @classmethod
    def validate_image_url(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                HTTP_URL_ADAPTER.validate_python(value)
            except ValueError as exc:
                raise ValueError("A imagem deve usar uma URL HTTP ou HTTPS válida.") from exc
        return value

    @model_validator(mode="after")
    def require_verified_nutrition_source(self):
        if self.nutrition_verified is True:
            values = (self.nutrition_energy_kcal, self.nutrition_protein_g, self.nutrition_carbs_g, self.nutrition_fat_g, self.nutrition_fiber_g)
            if not self.nutrition_source or not self.nutrition_serving_size or not any(value is not None for value in values):
                raise ValueError("Para confirmar os valores nutricionais, envie porção, fonte e pelo menos um nutriente.")
        return self
class ProductOut(APIModel):
    id: str
    name: str
    category: str
    price: float
    unit: str
    icon: str
    tone: str
    image_url: str | None = None
    nutrition_serving_size: str | None = None
    nutrition_energy_kcal: float | None = None
    nutrition_protein_g: float | None = None
    nutrition_carbs_g: float | None = None
    nutrition_fat_g: float | None = None
    nutrition_fiber_g: float | None = None
    nutrition_source: str | None = None
    nutrition_verified: bool = False
    nutrition_verified_at: datetime | None = None
class BarcodeOut(APIModel):
    code: str
    product_id: str

class StockOut(APIModel):
    product_id: str
    on_hand: int
    minimum: int
    unit: str

class StockUpdate(APIModel):
    on_hand: NonNegativeQuantity | None = None
    minimum: NonNegativeQuantity | None = None
    unit: NonEmpty | None = None

class PurchaseItemCreate(APIModel):
    product_id: NonEmpty
    quantity: PositiveQuantity
    price: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)

class PurchaseItemOut(APIModel):
    product_id: str
    quantity: int
    price: float

class PurchaseCreate(APIModel):
    id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)] | None = None
    customer_id: str | None = None
    date: DateValue | None = None
    time: Annotated[str, StringConstraints(pattern=r"^\d{2}:\d{2}$")] | None = None
    items: Annotated[list[PurchaseItemCreate], Field(min_length=1)]
    total: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    channel: Literal["Loja"] = "Loja"
    status: Literal["Concluída"] = "Concluída"

    @model_validator(mode="after")
    def unique_product_lines(self):
        ids = [item.product_id for item in self.items]
        if len(ids) != len(set(ids)):
            raise ValueError("Cada produto deve aparecer uma única vez; some as quantidades por linha.")
        return self

class PurchaseOut(APIModel):
    id: str
    customer_id: str | None
    date: DateValue
    time: str
    items: list[PurchaseItemOut]
    total: float
    channel: Literal["Loja"]
    status: Literal["Concluída", "Em revisão"]

class SupplierCreate(APIModel):
    name: Name
    category: NonEmpty
    contact: NonEmpty
    email: EmailStr
    lead_time: NonNegativeQuantity
    active: bool = True

class SupplierOut(APIModel):
    id: str
    name: str
    category: str
    contact: str
    email: str
    lead_time: int
    active: bool

class StockMovementCreate(APIModel):
    id: str | None = None
    product_id: NonEmpty
    quantity: PositiveQuantity
    date: DateValue | None = None
    supplier: str | None = None
    supplier_id: str | None = None
    reason: str | None = None
    type: Literal["Entrada", "Perda", "Devolução"]

class StockMovementOut(APIModel):
    id: str
    product_id: str
    quantity: int
    date: DateValue
    supplier: str | None = None
    reason: str | None = None
    type: Literal["Entrada", "Perda", "Devolução"]

class MonthlyDemandUpsert(APIModel):
    month: Annotated[str, StringConstraints(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
    product_id: NonEmpty
    registered_units: NonNegativeQuantity
    visitor_units: NonNegativeQuantity
    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)] = "imported"

class MonthlyDemandOut(APIModel):
    month: str
    product_id: str
    registered_units: int
    visitor_units: int
    source: str

class ProductForecast(APIModel):
    product: ProductOut
    monthly_units: int
    registered_units: int
    visitor_units: int
    average_monthly_units: int
    trend_percent: int
    days_of_cover: int
    on_hand: int
    minimum: int
    reorder_units: int
    confidence: Literal["Baixa", "Indicativa"]

class StrategicRecommendation(APIModel):
    title: str
    detail: str
    action: str
    tone: Literal["amber", "green", "blue"]
    basis: Annotated[list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]], Field(max_length=4)] = Field(default_factory=list)

class APIError(APIModel):
    detail: str

class CustomerRecommendation(APIModel):
    customer: CustomerOut | None
    product_name: str
    reason: str

class MonthlyTotal(APIModel):
    month: str
    registered_units: int
    visitor_units: int

class AnalyticsDashboard(APIModel):
    total_sales: float
    purchases_today: int
    registered_customers: int
    products_to_restock: int
    purchases: list[PurchaseOut]
    stock_alerts: list[StockOut]

class LoginRequest(APIModel):
    email: EmailStr
    password: str

class LoginResponse(APIModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    admin: dict[str, str]

class AssistantHistoryMessage(APIModel):
    role: Literal["user", "assistant"]
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]

class AssistantRequest(APIModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
    customer_id: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] | None = None
    history: Annotated[list[AssistantHistoryMessage], Field(max_length=12)] = Field(default_factory=list)
    allow_web_search: bool = False

class AssistantSource(APIModel):
    kind: Literal["database", "web"]
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    url: HttpUrl | None = None

class AssistantCapabilities(APIModel):
    public_web_search_available: bool = False

class AssistantResponse(APIModel):
    answer: str
    mode: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)] = "rules-demo"
    generated_at: datetime
    sources: list[AssistantSource] = Field(default_factory=list, max_length=20)
    web_search_used: bool = False

class EligibleCustomer(APIModel):
    id: str
    name: str
    email: str

class CustomerHabitsOut(APIModel):
    found: bool
    purchase_count: int
    distinct_purchase_dates: int = 0
    first_purchase_date: str | None = None
    last_purchase_date: str | None = None
    average_interval_days: float | None = None
    estimated_next_repurchase_date: str | None = None
    seasonality: list[dict[str, object]] = Field(default_factory=list)
    usual_weekdays: list[dict[str, object]] = Field(default_factory=list)
    usual_purchase_hours: list[dict[str, object]] = Field(default_factory=list)
    products: list[dict[str, object]] = Field(default_factory=list)
    purchases: list[dict[str, object]] = Field(default_factory=list)
    source: str | None = None

class GenerateMessagesRequest(APIModel):
    audience: Literal["allEligible", "selected"]
    customer_ids: list[str] | None = Field(default=None, max_length=1000)
    @model_validator(mode="after")
    def selected_requires_ids(self):
        if self.audience == "selected" and not self.customer_ids:
            raise ValueError("customerIds é obrigatório para audience=selected.")
        return self

class RecommendedProduct(APIModel):
    product_id: str
    name: str
    category: str
    unit: str
    price_kz: float
    nutrition_verified: bool
    nutrition_serving_size: str | None = None
    energy_kcal: float | None = None
    protein_g: float | None = None
    carbs_g: float | None = None
    fat_g: float | None = None
    fiber_g: float | None = None
    typical_quantity: int | None = Field(default=None, ge=1)
    stock_on_hand: int | None = Field(default=None, ge=0)
    available_quantity: int | None = Field(default=None, ge=0)
    subtotal_kz: float | None = Field(default=None, ge=0)
    available_subtotal_kz: float | None = Field(default=None, ge=0)
    availability: Literal["available", "partial", "out_of_stock", "inactive"] | None = None
    recommended: bool | None = None

class MarketingMessageOut(APIModel):
    id: str
    customer_id: str
    customer_name: str
    generation_batch_id: str
    status: Literal["draft", "approved", "queued", "sending", "sent", "failed"]
    subject: str
    body: str
    recommended_products: list[RecommendedProduct]
    unavailable_products: list[RecommendedProduct] = Field(default_factory=list)
    basket_total_kz: float | None = Field(default=None, ge=0)
    available_basket_total_kz: float | None = Field(default=None, ge=0)
    reason: str
    delivery_batch_id: str | None = None
    attempt_count: int
    max_attempts: int
    last_error: str | None = None
    created_at: datetime
    sent_at: datetime | None = None

class GenerateMessagesResult(APIModel):
    generation_batch_id: str
    generated_count: int
    skipped_count: int
    messages: list[MarketingMessageOut]

class MarketingMessageEdit(APIModel):
    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=12000)]

class MarketingQueueRequest(APIModel):
    message_ids: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)]] = Field(min_length=1, max_length=1000)
    interval_seconds: int | None = Field(default=None, ge=1, le=3600)
    @model_validator(mode="after")
    def unique_message_ids(self):
        if len(self.message_ids) != len(set(self.message_ids)):
            raise ValueError("messageIds não pode conter IDs repetidos.")
        return self

class MarketingQueueResult(APIModel):
    delivery_batch_id: str
    queued_count: int
    interval_seconds: int

class MarketingBatchProgress(APIModel):
    id: str
    status: Literal["queued", "sending", "sent", "failed"]
    interval_seconds: int
    total: int
    sent: int
    failed: int
    queued: int
    progress_percent: int
    created_at: datetime
