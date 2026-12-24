from pydantic import BaseModel, Field


class RegisterRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    phone: str = Field(min_length=10, max_length=15)
    password: str = Field(min_length=6, max_length=100)
    email: str | None = Field(default=None, max_length=150)
    hostel_block: str = Field(default="Block A", min_length=1, max_length=60)
    room_number: str = Field(default="101", min_length=1, max_length=30)


class LoginRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=15)
    password: str = Field(min_length=1, max_length=100)


class ProfileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    email: str | None = Field(default=None, max_length=150)
    hostel_block: str | None = Field(default=None, min_length=1, max_length=60)
    room_number: str | None = Field(default=None, min_length=1, max_length=30)


class OrderItemInput(BaseModel):
    product_id: int
    quantity: int = Field(ge=1, le=25)


class CreateOrderRequest(BaseModel):
    items: list[OrderItemInput] = Field(min_length=1, max_length=40)
    hostel_block: str = Field(min_length=1, max_length=60)
    room_number: str = Field(min_length=1, max_length=30)
    customer_phone: str | None = Field(default=None, max_length=15)
    customer_note: str | None = Field(default=None, max_length=250)
    payment_mode: str = Field(pattern="^(online|cod)$")
    idempotency_key: str | None = Field(default=None, max_length=80)


class VerifyPaymentRequest(BaseModel):
    gateway_order_id: str
    gateway_payment_id: str
    signature: str
    method: str = Field(default="upi", max_length=30)


class FailPaymentRequest(BaseModel):
    reason: str = Field(default="Payment cancelled by user", max_length=200)


class SubmitUpiPaymentRequest(BaseModel):
    utr_number: str = Field(min_length=8, max_length=32)


class AdminOrderActionRequest(BaseModel):
    action: str = Field(pattern="^(accept|reject|preparing|assign|out_for_delivery|deliver|verify_payment|reject_payment)$")
    reason: str | None = Field(default=None, max_length=250)
    delivery_partner_id: int | None = None
    cod_collected: bool = False


class DeliveryCompleteRequest(BaseModel):
    otp: str = Field(min_length=4, max_length=6)
    cod_collected: bool = False


class ProductCreateRequest(BaseModel):
    category_id: int
    name: str = Field(min_length=2, max_length=120)
    description: str = Field(default="", max_length=260)
    emoji: str = Field(default="🍿", max_length=16)
    accent_color: str = Field(default="#FF5200", max_length=20)
    price_paise: int = Field(gt=0, le=500000)
    mrp_paise: int | None = Field(default=None, gt=0, le=500000)
    stock_qty: int = Field(default=20, ge=0, le=10000)
    is_veg: bool = True
    is_bestseller: bool = False
    prep_minutes: int = Field(default=10, ge=1, le=120)
    is_available: bool = True


class ProductUpdateRequest(BaseModel):
    category_id: int | None = None
    name: str | None = Field(default=None, min_length=2, max_length=120)
    description: str | None = Field(default=None, max_length=260)
    emoji: str | None = Field(default=None, max_length=16)
    accent_color: str | None = Field(default=None, max_length=20)
    price_paise: int | None = Field(default=None, gt=0, le=500000)
    mrp_paise: int | None = Field(default=None, gt=0, le=500000)
    stock_qty: int | None = Field(default=None, ge=0, le=10000)
    is_veg: bool | None = None
    is_bestseller: bool | None = None
    prep_minutes: int | None = Field(default=None, ge=1, le=120)
    is_available: bool | None = None


class CategoryCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    icon: str = Field(default="🍿", max_length=16)
    sort_order: int = 0


class DeliveryPartnerCreateRequest(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    phone: str = Field(min_length=10, max_length=15)
    password: str = Field(min_length=6, max_length=100)


class DeliveryPartnerUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    phone: str | None = Field(default=None, min_length=10, max_length=15)
    password: str | None = Field(default=None, min_length=6, max_length=100)
    is_active: bool | None = None


class AdminCredentialsUpdateRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=100)
    name: str | None = Field(default=None, min_length=2, max_length=100)
    phone: str | None = Field(default=None, min_length=10, max_length=15)
    email: str | None = Field(default=None, max_length=150)
    new_password: str | None = Field(default=None, min_length=6, max_length=100)


class StoreSettingsUpdateRequest(BaseModel):
    store_name: str | None = Field(default=None, min_length=2, max_length=80)
    tagline: str | None = Field(default=None, max_length=160)
    is_open: bool | None = None
    paused_reason: str | None = Field(default=None, max_length=200)
    open_hours: str | None = Field(default=None, max_length=80)
    delivery_fee_paise: int | None = Field(default=None, ge=0, le=50000)
    free_delivery_above_paise: int | None = Field(default=None, ge=0, le=500000)
    min_order_paise: int | None = Field(default=None, ge=0, le=100000)
    avg_delivery_minutes: int | None = Field(default=None, ge=5, le=120)
    support_phone: str | None = Field(default=None, max_length=20)
    upi_id: str | None = Field(default=None, max_length=120)
    upi_payee_name: str | None = Field(default=None, max_length=120)
