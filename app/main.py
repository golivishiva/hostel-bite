from contextlib import asynccontextmanager
from datetime import datetime, timezone
import io
import json
import re
import secrets
from pathlib import Path
from urllib.parse import quote

import qrcode
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, inspect, or_, select, text
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.database import Base, SessionLocal, engine, get_db, is_sqlite
from app.models import (
    Category,
    Order,
    OrderItem,
    OrderStatusLog,
    Payment,
    Product,
    StoreSettings,
    User,
)
from app.schemas import (
    AdminCredentialsUpdateRequest,
    AdminOrderActionRequest,
    CategoryCreateRequest,
    CreateOrderRequest,
    DeliveryCompleteRequest,
    DeliveryPartnerCreateRequest,
    DeliveryPartnerUpdateRequest,
    FailPaymentRequest,
    LoginRequest,
    ProductCreateRequest,
    ProductUpdateRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    StoreSettingsUpdateRequest,
    SubmitUpiPaymentRequest,
    VerifyPaymentRequest,
)
from app.security import (
    create_access_token,
    generate_otp,
    generate_razorpay_signature,
    get_current_user,
    hash_password,
    require_admin,
    require_delivery_or_admin,
    verify_password,
    verify_razorpay_signature,
    verify_webhook_signature,
)
from app.seed import seed_database

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_utc_iso(dt: datetime | None) -> str | None:
    """Always emit explicit UTC ISO-8601 string with +00:00 so browsers convert accurately to IST."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat()


def clean_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    # Strip country code (+91 / 91) or leading trunk 0 so duplicates can never slip through
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10:
        raise HTTPException(status_code=400, detail="Please enter a valid 10-digit mobile number.")
    return digits


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "category"


def get_store_settings(db: Session) -> StoreSettings:
    st = db.get(StoreSettings, 1)
    if not st:
        st = StoreSettings(id=1)
        db.add(st)
        db.commit()
        db.refresh(st)
    return st


def serialize_user(u: User) -> dict:
    return {
        "id": u.id,
        "name": u.name,
        "phone": u.phone,
        "email": u.email,
        "role": u.role,
        "hostel_block": u.hostel_block or "",
        "room_number": u.room_number or "",
        "is_active": u.is_active,
        "created_at": to_utc_iso(u.created_at),
    }


def serialize_settings(st: StoreSettings) -> dict:
    upi_clean = (st.upi_id or "").strip()
    return {
        "store_name": st.store_name,
        "tagline": st.tagline,
        "is_open": st.is_open,
        "paused_reason": st.paused_reason or "",
        "open_hours": st.open_hours,
        "delivery_fee_paise": st.delivery_fee_paise,
        "free_delivery_above_paise": st.free_delivery_above_paise,
        "min_order_paise": st.min_order_paise,
        "avg_delivery_minutes": st.avg_delivery_minutes,
        "support_phone": st.support_phone,
        "upi_id": upi_clean,
        "upi_payee_name": (st.upi_payee_name or st.store_name or "HostelBite").strip(),
        "online_payment_enabled": bool(upi_clean or settings.is_live_razorpay),
        "live_razorpay": settings.is_live_razorpay,
    }


def serialize_product(p: Product) -> dict:
    discount_pct = 0
    if p.mrp_paise > p.price_paise:
        discount_pct = round(((p.mrp_paise - p.price_paise) / p.mrp_paise) * 100)
    return {
        "id": p.id,
        "category_id": p.category_id,
        "category_name": p.category.name if p.category else "",
        "name": p.name,
        "description": p.description,
        "emoji": p.emoji,
        "accent_color": p.accent_color,
        "price_paise": p.price_paise,
        "mrp_paise": p.mrp_paise,
        "discount_pct": discount_pct,
        "stock_qty": p.stock_qty,
        "is_veg": p.is_veg,
        "is_bestseller": p.is_bestseller,
        "prep_minutes": p.prep_minutes,
        "is_available": p.is_available,
        "in_stock": bool(p.is_available and p.stock_qty > 0),
    }


def serialize_order(o: Order, include_otp: bool = True, include_logs: bool = False) -> dict:
    data = {
        "id": o.id,
        "order_code": o.order_code,
        "customer_id": o.customer_id,
        "customer_name": o.customer_name,
        "customer_phone": o.customer_phone,
        "hostel_block": o.hostel_block,
        "room_number": o.room_number,
        "customer_note": o.customer_note or "",
        "subtotal_paise": o.subtotal_paise,
        "delivery_fee_paise": o.delivery_fee_paise,
        "discount_paise": o.discount_paise,
        "total_paise": o.total_paise,
        "payment_mode": o.payment_mode,
        "payment_status": o.payment_status,
        "status": o.status,
        "cod_collected": o.cod_collected,
        "reject_reason": o.reject_reason or "",
        "delivery_partner": (
            {
                "id": o.delivery_partner.id,
                "name": o.delivery_partner.name,
                "phone": o.delivery_partner.phone,
            }
            if o.delivery_partner
            else None
        ),
        "items": [
            {
                "id": item.id,
                "product_id": item.product_id,
                "name": item.product_name_snapshot,
                "emoji": item.product_emoji_snapshot,
                "unit_price_paise": item.unit_price_paise,
                "quantity": item.quantity,
                "line_total_paise": item.line_total_paise,
            }
            for item in o.items
        ],
        "payment": (
            {
                "gateway": o.payment.gateway,
                "gateway_order_id": o.payment.gateway_order_id,
                "gateway_payment_id": o.payment.gateway_payment_id,
                "method": o.payment.method,
                "status": o.payment.status,
                "verified_at": to_utc_iso(o.payment.verified_at),
            }
            if o.payment
            else None
        ),
        "created_at": to_utc_iso(o.created_at),
        "updated_at": to_utc_iso(o.updated_at),
    }
    if include_otp:
        data["delivery_otp"] = o.delivery_otp
    if include_logs:
        data["logs"] = [
            {
                "old_status": lg.old_status,
                "new_status": lg.new_status,
                "changed_by_name": lg.changed_by_name,
                "note": lg.note or "",
                "created_at": to_utc_iso(lg.created_at),
            }
            for lg in o.logs
        ]
    return data


def _load_order(db: Session, order_code: str) -> Order | None:
    return (
        db.query(Order)
        .options(
            joinedload(Order.items),
            joinedload(Order.payment),
            joinedload(Order.delivery_partner),
            joinedload(Order.logs),
        )
        .filter(Order.order_code == order_code.upper())
        .first()
    )


def _restore_order_stock(db: Session, order: Order) -> None:
    for item in order.items:
        if item.product_id:
            prod = db.get(Product, item.product_id)
            if prod:
                prod.stock_qty += item.quantity


def _generate_order_code(db: Session) -> str:
    last_id = db.query(func.max(Order.id)).scalar() or 0
    candidate_num = 1001 + last_id
    while db.query(Order.id).filter(Order.order_code == f"HB-{candidate_num}").first():
        candidate_num += 1
    return f"HB-{candidate_num}"


def _ensure_schema_migrations() -> None:
    """Safely add newly introduced columns on existing SQLite/PostgreSQL databases."""
    inspector = inspect(engine)
    if "store_settings" in inspector.get_table_names():
        existing_cols = {c["name"] for c in inspector.get_columns("store_settings")}
        with engine.begin() as conn:
            if "upi_id" not in existing_cols:
                conn.execute(text("ALTER TABLE store_settings ADD COLUMN upi_id VARCHAR(120)"))
            if "upi_payee_name" not in existing_cols:
                conn.execute(text("ALTER TABLE store_settings ADD COLUMN upi_payee_name VARCHAR(120)"))


@asynccontextmanager
async def lifespan(_app: FastAPI):
    Base.metadata.create_all(bind=engine)
    _ensure_schema_migrations()
    with SessionLocal() as db:
        seed_database(db)
    yield


app = FastAPI(title="HostelBite API", version="1.0.0", lifespan=lifespan)


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "service": settings.app_name,
        "database_type": "sqlite" if is_sqlite else "postgresql",
        "persistent_db": not is_sqlite,
    }


# ---------------------------------------------------------------------------
# Auth & Profile
# ---------------------------------------------------------------------------

@app.post("/api/auth/register", status_code=201)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    phone = clean_phone(payload.phone)
    if db.query(User.id).filter(User.phone == phone).first():
        raise HTTPException(status_code=409, detail="This mobile number is already registered. Please login.")
    user = User(
        name=payload.name.strip(),
        phone=phone,
        email=payload.email.strip() if payload.email else None,
        password_hash=hash_password(payload.password),
        role="customer",
        hostel_block=payload.hostel_block.strip(),
        room_number=payload.room_number.strip(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"access_token": create_access_token(user), "user": serialize_user(user)}


@app.post("/api/auth/login")
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    phone = clean_phone(payload.phone)
    user = db.query(User).filter(User.phone == phone).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect mobile number or password.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Your account is disabled. Contact support.")
    return {"access_token": create_access_token(user), "user": serialize_user(user)}


@app.get("/api/auth/me")
def me(user: User = Depends(get_current_user)):
    return {"user": serialize_user(user)}


@app.put("/api/auth/profile")
def update_profile(payload: ProfileUpdateRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.name is not None:
        user.name = payload.name.strip()
    if payload.email is not None:
        user.email = payload.email.strip() or None
    if payload.hostel_block is not None:
        user.hostel_block = payload.hostel_block.strip()
    if payload.room_number is not None:
        user.room_number = payload.room_number.strip()
    db.commit()
    db.refresh(user)
    return {"user": serialize_user(user)}


# ---------------------------------------------------------------------------
# Public Storefront
# ---------------------------------------------------------------------------

@app.get("/api/store/status")
def store_status(db: Session = Depends(get_db)):
    return serialize_settings(get_store_settings(db))


@app.get("/api/categories")
def list_categories(db: Session = Depends(get_db)):
    cats = (
        db.query(Category)
        .filter(Category.is_active.is_(True))
        .order_by(Category.sort_order.asc(), Category.name.asc())
        .all()
    )
    return [
        {"id": c.id, "name": c.name, "slug": c.slug, "icon": c.icon, "sort_order": c.sort_order}
        for c in cats
    ]


@app.get("/api/products")
def list_products(
    category_id: int | None = None,
    search: str | None = None,
    veg_only: bool = False,
    bestseller_only: bool = False,
    db: Session = Depends(get_db),
):
    q = db.query(Product).options(joinedload(Product.category)).filter(Product.is_available.is_(True))
    if category_id:
        q = q.filter(Product.category_id == category_id)
    if veg_only:
        q = q.filter(Product.is_veg.is_(True))
    if bestseller_only:
        q = q.filter(Product.is_bestseller.is_(True))
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(or_(Product.name.ilike(term), Product.description.ilike(term)))
    products = q.order_by(Product.is_bestseller.desc(), Product.stock_qty.desc(), Product.id.asc()).all()
    return [serialize_product(p) for p in products]


# ---------------------------------------------------------------------------
# Customer Orders & Payments
# ---------------------------------------------------------------------------

@app.post("/api/orders", status_code=201)
def create_order(
    payload: CreateOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    st = get_store_settings(db)
    if not st.is_open:
        msg = st.paused_reason or "Orders are currently paused. Please try again shortly."
        raise HTTPException(status_code=503, detail=msg)

    if payload.payment_mode == "online" and not (st.upi_id and st.upi_id.strip()) and not settings.is_live_razorpay:
        raise HTTPException(
            status_code=400,
            detail="Online UPI payment is not configured yet. Please use Cash on Delivery (COD).",
        )

    # Idempotency check prevents duplicate orders on double-taps
    if payload.idempotency_key:
        existing = (
            db.query(Order)
            .options(joinedload(Order.items), joinedload(Order.payment), joinedload(Order.delivery_partner))
            .filter(Order.idempotency_key == payload.idempotency_key, Order.customer_id == user.id)
            .first()
        )
        if existing:
            return {
                "order": serialize_order(existing, include_otp=True),
                "payment_session": _build_payment_session(existing, st),
                "idempotent_replay": True,
            }

    # Anti-spam: limit active open orders per customer to stop fake COD floods
    active_user_orders = (
        db.query(func.count(Order.id))
        .filter(
            Order.customer_id == user.id,
            Order.status.in_(["awaiting_payment", "new", "accepted", "preparing", "out_for_delivery"]),
        )
        .scalar()
        or 0
    )
    if active_user_orders >= 3 and user.role == "customer":
        raise HTTPException(
            status_code=429,
            detail="You already have 3 active orders. Please wait for delivery before placing another.",
        )

    # Anti-spoofing: lock order phone to the logged-in account's unique mobile number
    if payload.customer_phone and clean_phone(payload.customer_phone) != user.phone:
        raise HTTPException(
            status_code=400,
            detail="Orders can only use your own registered mobile number.",
        )

    # Merge duplicate product ids in request
    qty_by_id: dict[int, int] = {}
    for entry in payload.items:
        qty_by_id[entry.product_id] = qty_by_id.get(entry.product_id, 0) + entry.quantity

    subtotal = 0
    order_items: list[OrderItem] = []

    try:
        for pid, qty in qty_by_id.items():
            prod = db.get(Product, pid)
            if not prod or not prod.is_available:
                raise HTTPException(status_code=400, detail="One of the items in your cart is currently unavailable.")
            # Atomic conditional stock decrement to prevent overselling
            result = db.execute(
                Product.__table__.update()
                .where(Product.id == pid, Product.stock_qty >= qty, Product.is_available.is_(True))
                .values(stock_qty=Product.stock_qty - qty)
            )
            if result.rowcount != 1:
                raise HTTPException(
                    status_code=409,
                    detail=f"Only {prod.stock_qty} left for '{prod.name}'. Please update your cart.",
                )
            line_total = prod.price_paise * qty
            subtotal += line_total
            order_items.append(
                OrderItem(
                    product_id=prod.id,
                    product_name_snapshot=prod.name,
                    product_emoji_snapshot=prod.emoji,
                    unit_price_paise=prod.price_paise,
                    quantity=qty,
                    line_total_paise=line_total,
                )
            )

        if subtotal < st.min_order_paise:
            raise HTTPException(
                status_code=400,
                detail=f"Minimum order value is ₹{st.min_order_paise // 100}.",
            )

        delivery_fee = 0 if subtotal >= st.free_delivery_above_paise else st.delivery_fee_paise
        total = subtotal + delivery_fee
        order_code = _generate_order_code(db)
        initial_status = "awaiting_payment" if payload.payment_mode == "online" else "new"
        phone = user.phone  # Always strictly bound to the authenticated account phone

        # Save latest address on user profile for convenience
        user.hostel_block = payload.hostel_block.strip()
        user.room_number = payload.room_number.strip()

        order = Order(
            order_code=order_code,
            idempotency_key=payload.idempotency_key,
            customer_id=user.id,
            customer_name=user.name,
            customer_phone=phone,
            hostel_block=payload.hostel_block.strip(),
            room_number=payload.room_number.strip(),
            customer_note=payload.customer_note.strip() if payload.customer_note else None,
            subtotal_paise=subtotal,
            delivery_fee_paise=delivery_fee,
            discount_paise=0,
            total_paise=total,
            payment_mode=payload.payment_mode,
            payment_status="pending",
            status=initial_status,
            delivery_otp=generate_otp(),
            items=order_items,
        )
        db.add(order)
        db.flush()

        gw_order_id = f"order_{order_code.lower()}_{secrets.token_hex(3)}"
        gateway_name = "razorpay" if (payload.payment_mode == "online" and settings.is_live_razorpay) else ("upi_qr" if payload.payment_mode == "online" else "cod")
        payment = Payment(
            order_id=order.id,
            gateway=gateway_name,
            gateway_order_id=gw_order_id,
            method="upi" if payload.payment_mode == "online" else "cod",
            amount_paise=total,
            status="created",
        )
        db.add(payment)
        db.add(
            OrderStatusLog(
                order_id=order.id,
                old_status=None,
                new_status=initial_status,
                changed_by_id=user.id,
                changed_by_name=user.name,
                note="Order created (Online payment pending)" if payload.payment_mode == "online" else "COD Order placed",
            )
        )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise

    loaded = _load_order(db, order_code)
    return {
        "order": serialize_order(loaded, include_otp=True, include_logs=True),
        "payment_session": _build_payment_session(loaded, st),
    }


def _build_upi_link(order: Order, st: StoreSettings) -> str:
    upi_id = (st.upi_id or "").strip()
    payee = (st.upi_payee_name or st.store_name or "HostelBite").strip()
    amount_str = f"{order.total_paise / 100:.2f}"
    note = f"HostelBite {order.order_code}"
    return f"upi://pay?pa={quote(upi_id, safe='@._-')}&pn={quote(payee)}&am={amount_str}&cu=INR&tn={quote(note)}"


def _build_payment_session(order: Order, st: StoreSettings) -> dict | None:
    if order.payment_mode != "online" or not order.payment or order.payment_status in ("paid", "verification_pending"):
        return None
    if settings.is_live_razorpay:
        return {
            "mode": "razorpay",
            "gateway": "razorpay",
            "live_mode": True,
            "key_id": settings.razorpay_key_id,
            "gateway_order_id": order.payment.gateway_order_id,
            "amount_paise": order.total_paise,
            "currency": "INR",
            "order_code": order.order_code,
            "customer_name": order.customer_name,
            "customer_phone": order.customer_phone,
        }
    if not (st.upi_id and st.upi_id.strip()):
        return None
    upi_link = _build_upi_link(order, st)
    return {
        "mode": "upi_qr",
        "gateway": "upi_qr",
        "live_mode": True,
        "upi_id": st.upi_id.strip(),
        "upi_payee_name": (st.upi_payee_name or st.store_name or "HostelBite").strip(),
        "upi_link": upi_link,
        "qr_url": f"/api/orders/{order.order_code}/upi-qr",
        "amount_paise": order.total_paise,
        "currency": "INR",
        "order_code": order.order_code,
    }


@app.get("/api/orders/{order_code}/upi-qr")
def order_upi_qr(order_code: str, db: Session = Depends(get_db)):
    order = _load_order(db, order_code)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    st = get_store_settings(db)
    if not (st.upi_id and st.upi_id.strip()):
        raise HTTPException(status_code=400, detail="Store UPI ID is not configured.")
    upi_link = _build_upi_link(order, st)
    qr = qrcode.QRCode(version=None, box_size=8, border=2)
    qr.add_data(upi_link)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#13161f", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/api/orders/{order_code}/pay/submit-utr")
def submit_upi_utr(
    order_code: str,
    payload: SubmitUpiPaymentRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = _load_order(db, order_code)
    if not order or order.customer_id != user.id:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.payment_mode != "online" or not order.payment:
        raise HTTPException(status_code=400, detail="Not an online UPI order.")
    if order.payment_status == "paid":
        return {"order": serialize_order(order, include_otp=True, include_logs=True)}
    if order.status not in ("awaiting_payment", "new"):
        raise HTTPException(status_code=400, detail="Order is no longer awaiting payment.")

    utr = re.sub(r"\s+", "", payload.utr_number).upper()
    if not re.match(r"^[A-Z0-9]{8,32}$", utr):
        raise HTTPException(status_code=400, detail="Please enter a valid 12-digit UPI UTR / Reference number.")

    duplicate = db.query(Payment).filter(Payment.gateway_payment_id == utr, Payment.order_id != order.id).first()
    if duplicate:
        raise HTTPException(status_code=409, detail="This UTR reference number was already submitted for another order.")

    old_status = order.status
    order.payment.gateway = "upi_qr"
    order.payment.gateway_payment_id = utr
    order.payment.method = "upi"
    order.payment.status = "verification_pending"
    order.payment_status = "verification_pending"
    order.status = "new"
    db.add(
        OrderStatusLog(
            order_id=order.id,
            old_status=old_status,
            new_status="new",
            changed_by_id=user.id,
            changed_by_name=user.name,
            note=f"Customer submitted UPI UTR: {utr} (awaiting owner verification)",
        )
    )
    db.commit()
    return {"order": serialize_order(_load_order(db, order_code), include_otp=True, include_logs=True)}


@app.post("/api/orders/{order_code}/pay/verify")
def verify_order_payment(
    order_code: str,
    payload: VerifyPaymentRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = _load_order(db, order_code)
    if not order or (order.customer_id != user.id and user.role != "admin"):
        raise HTTPException(status_code=404, detail="Order not found.")
    if not order.payment:
        raise HTTPException(status_code=400, detail="Payment record missing.")
    if order.payment_status == "paid":
        return {"order": serialize_order(order, include_otp=True, include_logs=True), "already_verified": True}
    if order.payment.gateway_order_id != payload.gateway_order_id:
        raise HTTPException(status_code=400, detail="Payment order mismatch.")
    if not verify_razorpay_signature(payload.gateway_order_id, payload.gateway_payment_id, payload.signature):
        raise HTTPException(status_code=400, detail="Invalid payment signature. Verification failed.")

    old_status = order.status
    order.payment.gateway_payment_id = payload.gateway_payment_id
    order.payment.signature = payload.signature
    order.payment.method = payload.method
    order.payment.status = "captured"
    order.payment.verified_at = utcnow()
    order.payment_status = "paid"
    order.status = "new"
    db.add(
        OrderStatusLog(
            order_id=order.id,
            old_status=old_status,
            new_status="new",
            changed_by_id=user.id,
            changed_by_name=user.name,
            note=f"Payment verified via {payload.method.upper()} ({payload.gateway_payment_id})",
        )
    )
    db.commit()
    return {"order": serialize_order(_load_order(db, order_code), include_otp=True, include_logs=True)}


@app.post("/api/orders/{order_code}/pay/fail")
def fail_order_payment(
    order_code: str,
    payload: FailPaymentRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = _load_order(db, order_code)
    if not order or order.customer_id != user.id:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.status != "awaiting_payment":
        raise HTTPException(status_code=400, detail="Order is not awaiting payment.")

    _restore_order_stock(db, order)
    order.status = "cancelled"
    order.payment_status = "failed"
    order.reject_reason = payload.reason
    if order.payment:
        order.payment.status = "failed"
    db.add(
        OrderStatusLog(
            order_id=order.id,
            old_status="awaiting_payment",
            new_status="cancelled",
            changed_by_id=user.id,
            changed_by_name=user.name,
            note=f"Payment failed: {payload.reason}. Stock restored.",
        )
    )
    db.commit()
    return {"order": serialize_order(_load_order(db, order_code), include_otp=True, include_logs=True)}


@app.post("/api/orders/{order_code}/cancel")
def cancel_order(
    order_code: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    order = _load_order(db, order_code)
    if not order or order.customer_id != user.id:
        raise HTTPException(status_code=404, detail="Order not found.")
    if order.status not in ("awaiting_payment", "new"):
        raise HTTPException(status_code=400, detail="Order cannot be cancelled after acceptance.")

    old = order.status
    _restore_order_stock(db, order)
    order.status = "cancelled"
    note = "Cancelled by customer. Stock restored."
    if order.payment_status == "paid":
        order.payment_status = "refunded"
        if order.payment:
            order.payment.status = "refunded"
        note += " Auto-refund initiated."
    db.add(
        OrderStatusLog(
            order_id=order.id,
            old_status=old,
            new_status="cancelled",
            changed_by_id=user.id,
            changed_by_name=user.name,
            note=note,
        )
    )
    db.commit()
    return {"order": serialize_order(_load_order(db, order_code), include_otp=True, include_logs=True)}


@app.post("/api/webhooks/razorpay")
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: str | None = Header(default=None),
    db: Session = Depends(get_db),
):
    raw = await request.body()
    if not x_razorpay_signature or not verify_webhook_signature(raw, x_razorpay_signature):
        raise HTTPException(status_code=400, detail="Invalid webhook signature.")
    try:
        event = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON payload.")

    event_name = event.get("event", "")
    entity = event.get("payload", {}).get("payment", {}).get("entity", {})
    gw_order_id = entity.get("order_id")
    gw_payment_id = entity.get("id")
    if not gw_order_id:
        return {"ok": True, "ignored": True}

    payment = db.query(Payment).filter(Payment.gateway_order_id == gw_order_id).first()
    if not payment:
        return {"ok": True, "ignored": True}
    order = _load_order(db, db.get(Order, payment.order_id).order_code)

    if event_name == "payment.captured" and order.payment_status != "paid":
        old = order.status
        payment.gateway_payment_id = gw_payment_id
        payment.status = "captured"
        payment.method = entity.get("method", payment.method)
        payment.verified_at = utcnow()
        order.payment_status = "paid"
        if order.status == "awaiting_payment":
            order.status = "new"
        db.add(
            OrderStatusLog(
                order_id=order.id,
                old_status=old,
                new_status=order.status,
                changed_by_name="Razorpay Webhook",
                note=f"Webhook confirmed payment {gw_payment_id}",
            )
        )
        db.commit()
    elif event_name == "payment.failed" and order.status == "awaiting_payment":
        _restore_order_stock(db, order)
        payment.status = "failed"
        order.payment_status = "failed"
        order.status = "cancelled"
        order.reject_reason = entity.get("error_description") or "Payment failed"
        db.add(
            OrderStatusLog(
                order_id=order.id,
                old_status="awaiting_payment",
                new_status="cancelled",
                changed_by_name="Razorpay Webhook",
                note="Webhook marked payment failed. Stock restored.",
            )
        )
        db.commit()

    return {"ok": True}


@app.get("/api/orders/mine")
def my_orders(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    orders = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.payment), joinedload(Order.delivery_partner), joinedload(Order.logs))
        .filter(Order.customer_id == user.id)
        .order_by(Order.created_at.desc())
        .all()
    )
    return [serialize_order(o, include_otp=True, include_logs=True) for o in orders]


@app.get("/api/orders/{order_code}")
def get_order_detail(order_code: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    order = _load_order(db, order_code)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    if user.role == "customer" and order.customer_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied.")
    if user.role == "delivery" and order.delivery_partner_id != user.id:
        raise HTTPException(status_code=403, detail="Access denied.")
    include_otp = user.role in ("customer", "admin")
    return serialize_order(order, include_otp=include_otp, include_logs=True)


# ---------------------------------------------------------------------------
# Admin Dashboard & Operations
# ---------------------------------------------------------------------------

@app.get("/api/admin/dashboard")
def admin_dashboard(_admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    orders = db.query(Order).options(joinedload(Order.items)).all()
    active_orders = [o for o in orders if o.status not in ("cancelled", "rejected", "awaiting_payment")]
    revenue_paise = sum(o.total_paise for o in active_orders if o.payment_status == "paid" or o.status == "delivered")
    cod_pending_paise = sum(
        o.total_paise for o in active_orders if o.payment_mode == "cod" and not o.cod_collected and o.status != "delivered"
    )
    refunded_paise = sum(o.total_paise for o in orders if o.payment_status == "refunded")

    counts = {
        "total": len(orders),
        "new": sum(1 for o in orders if o.status == "new"),
        "verify_pending": sum(1 for o in orders if o.payment_status == "verification_pending" and o.status not in ("rejected", "cancelled")),
        "accepted": sum(1 for o in orders if o.status == "accepted"),
        "preparing": sum(1 for o in orders if o.status == "preparing"),
        "out_for_delivery": sum(1 for o in orders if o.status == "out_for_delivery"),
        "delivered": sum(1 for o in orders if o.status == "delivered"),
        "rejected": sum(1 for o in orders if o.status == "rejected"),
        "cancelled": sum(1 for o in orders if o.status == "cancelled"),
    }

    item_sales: dict[str, dict] = {}
    for o in active_orders:
        for item in o.items:
            bucket = item_sales.setdefault(
                item.product_name_snapshot,
                {"name": item.product_name_snapshot, "emoji": item.product_emoji_snapshot, "qty": 0, "revenue_paise": 0},
            )
            bucket["qty"] += item.quantity
            bucket["revenue_paise"] += item.line_total_paise
    top_items = sorted(item_sales.values(), key=lambda x: x["qty"], reverse=True)[:6]

    low_stock = (
        db.query(Product)
        .filter(Product.stock_qty <= 10)
        .order_by(Product.stock_qty.asc())
        .all()
    )

    return {
        "revenue_paise": revenue_paise,
        "cod_pending_paise": cod_pending_paise,
        "refunded_paise": refunded_paise,
        "counts": counts,
        "top_items": top_items,
        "low_stock": [
            {"id": p.id, "name": p.name, "emoji": p.emoji, "stock_qty": p.stock_qty, "is_available": p.is_available}
            for p in low_stock
        ],
        "store": serialize_settings(get_store_settings(db)),
        "database": {
            "type": "sqlite" if is_sqlite else "postgresql",
            "persistent": not is_sqlite,
        },
    }


@app.get("/api/admin/orders")
def admin_orders(
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = None,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = (
        db.query(Order)
        .options(joinedload(Order.items), joinedload(Order.payment), joinedload(Order.delivery_partner), joinedload(Order.logs))
        .filter(Order.status != "awaiting_payment")
    )
    if status_filter and status_filter != "all":
        q = q.filter(Order.status == status_filter)
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(
            or_(
                Order.order_code.ilike(term),
                Order.customer_name.ilike(term),
                Order.customer_phone.ilike(term),
                Order.hostel_block.ilike(term),
                Order.room_number.ilike(term),
            )
        )
    orders = q.order_by(Order.created_at.desc()).all()
    return [serialize_order(o, include_otp=True, include_logs=True) for o in orders]


@app.post("/api/admin/orders/{order_code}/action")
def admin_order_action(
    order_code: str,
    payload: AdminOrderActionRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    order = _load_order(db, order_code)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")

    old = order.status
    action = payload.action
    note = ""

    if action == "verify_payment":
        if order.status in ("rejected", "cancelled"):
            raise HTTPException(status_code=400, detail="Cannot verify payment on a rejected or cancelled order.")
        if order.payment_mode != "online" or order.payment_status == "paid":
            raise HTTPException(status_code=400, detail="Order does not have a pending online payment to verify.")
        order.payment_status = "paid"
        if order.payment:
            order.payment.status = "captured"
            order.payment.verified_at = utcnow()
        note = f"Owner verified UPI payment ({order.payment.gateway_payment_id if order.payment else ''})."
    elif action == "reject_payment":
        if order.payment_status != "verification_pending":
            raise HTTPException(status_code=400, detail="No pending UPI verification on this order.")
        _restore_order_stock(db, order)
        order.payment_status = "failed"
        order.status = "rejected"
        order.reject_reason = (payload.reason or "UPI payment not received / invalid UTR").strip()
        if order.payment:
            order.payment.status = "failed"
        note = f"Payment rejected: {order.reject_reason}. Stock restored."
    elif action == "accept":
        if order.status != "new":
            raise HTTPException(status_code=400, detail="Only NEW orders can be accepted.")
        order.status = "accepted"
        note = "Order accepted by owner."
    elif action == "reject":
        if order.status not in ("new", "accepted", "preparing"):
            raise HTTPException(status_code=400, detail="Order can no longer be rejected.")
        _restore_order_stock(db, order)
        order.status = "rejected"
        order.reject_reason = (payload.reason or "Item unavailable right now").strip()
        note = f"Rejected: {order.reject_reason}. Stock restored."
        if order.payment_status == "paid":
            order.payment_status = "refunded"
            if order.payment:
                order.payment.status = "refunded"
            note += " Auto-refund marked."
    elif action == "preparing":
        if order.status not in ("new", "accepted"):
            raise HTTPException(status_code=400, detail="Invalid status transition to preparing.")
        order.status = "preparing"
        note = "Kitchen started preparing snacks."
    elif action == "assign":
        if not payload.delivery_partner_id:
            raise HTTPException(status_code=400, detail="Please select a delivery partner.")
        partner = db.get(User, payload.delivery_partner_id)
        if not partner or partner.role not in ("delivery", "admin"):
            raise HTTPException(status_code=404, detail="Delivery partner not found.")
        order.delivery_partner_id = partner.id
        note = f"Assigned to {partner.name} ({partner.phone})."
    elif action == "out_for_delivery":
        if order.status not in ("accepted", "preparing"):
            raise HTTPException(status_code=400, detail="Order must be accepted/preparing first.")
        if payload.delivery_partner_id:
            partner = db.get(User, payload.delivery_partner_id)
            if not partner:
                raise HTTPException(status_code=404, detail="Delivery partner not found.")
            order.delivery_partner_id = partner.id
        order.status = "out_for_delivery"
        note = "Dispatched — out for hostel delivery."
    elif action == "deliver":
        if order.status not in ("preparing", "out_for_delivery", "accepted"):
            raise HTTPException(status_code=400, detail="Order is not ready to be marked delivered.")
        if order.payment_mode == "online" and order.payment_status == "verification_pending":
            raise HTTPException(status_code=400, detail="Please verify the UPI payment first before marking delivered.")
        if order.payment_mode == "cod":
            order.cod_collected = True
            order.payment_status = "paid"
            if order.payment:
                order.payment.status = "captured"
                order.payment.verified_at = utcnow()
        order.status = "delivered"
        note = "Marked delivered by admin."

    db.add(
        OrderStatusLog(
            order_id=order.id,
            old_status=old,
            new_status=order.status,
            changed_by_id=admin.id,
            changed_by_name=admin.name,
            note=note,
        )
    )
    db.commit()
    return {"order": serialize_order(_load_order(db, order_code), include_otp=True, include_logs=True)}


@app.delete("/api/admin/orders/{order_code}")
def admin_delete_order(
    order_code: str,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    order = _load_order(db, order_code)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    # Restore stock if order was still active (not yet delivered/rejected/cancelled)
    if order.status in ("awaiting_payment", "new", "accepted", "preparing", "out_for_delivery"):
        _restore_order_stock(db, order)
    db.delete(order)
    db.commit()
    return {"ok": True, "deleted_order_code": order_code.upper()}


@app.get("/api/admin/products")
def admin_products(_admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    prods = db.query(Product).options(joinedload(Product.category)).order_by(Product.id.desc()).all()
    return [serialize_product(p) for p in prods]


@app.post("/api/admin/products", status_code=201)
def admin_create_product(
    payload: ProductCreateRequest,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not db.get(Category, payload.category_id):
        raise HTTPException(status_code=404, detail="Category not found.")
    prod = Product(
        category_id=payload.category_id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        emoji=payload.emoji.strip() or "🍿",
        accent_color=payload.accent_color.strip() or "#FF5200",
        price_paise=payload.price_paise,
        mrp_paise=max(payload.mrp_paise or payload.price_paise, payload.price_paise),
        stock_qty=payload.stock_qty,
        is_veg=payload.is_veg,
        is_bestseller=payload.is_bestseller,
        prep_minutes=payload.prep_minutes,
        is_available=payload.is_available,
    )
    db.add(prod)
    db.commit()
    db.refresh(prod)
    return serialize_product(db.query(Product).options(joinedload(Product.category)).filter(Product.id == prod.id).first())


@app.put("/api/admin/products/{product_id}")
def admin_update_product(
    product_id: int,
    payload: ProductUpdateRequest,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    prod = db.get(Product, product_id)
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(prod, field, value.strip() if isinstance(value, str) else value)
    if prod.mrp_paise < prod.price_paise:
        prod.mrp_paise = prod.price_paise
    db.commit()
    return serialize_product(db.query(Product).options(joinedload(Product.category)).filter(Product.id == prod.id).first())


@app.delete("/api/admin/products/{product_id}")
def admin_delete_product(
    product_id: int,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    prod = db.get(Product, product_id)
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")
    # Preserve historical order items while safely removing product from catalog
    db.query(OrderItem).filter(OrderItem.product_id == product_id).update({"product_id": None})
    db.delete(prod)
    db.commit()
    return {"ok": True}


@app.delete("/api/admin/categories/{category_id}")
def admin_delete_category(
    category_id: int,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    cat = db.get(Category, category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found.")
    prod_count = db.query(func.count(Product.id)).filter(Product.category_id == category_id).scalar() or 0
    if prod_count > 0:
        raise HTTPException(status_code=400, detail=f"Move or delete the {prod_count} snack(s) in this category first.")
    db.delete(cat)
    db.commit()
    return {"ok": True}


@app.post("/api/admin/categories", status_code=201)
def admin_create_category(
    payload: CategoryCreateRequest,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    slug = slugify(payload.name)
    if db.query(Category).filter(or_(Category.name == payload.name.strip(), Category.slug == slug)).first():
        raise HTTPException(status_code=409, detail="Category already exists.")
    cat = Category(name=payload.name.strip(), slug=slug, icon=payload.icon.strip() or "🍿", sort_order=payload.sort_order)
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return {"id": cat.id, "name": cat.name, "slug": cat.slug, "icon": cat.icon, "sort_order": cat.sort_order}


@app.get("/api/admin/customers")
def admin_customers(_admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    customers = db.query(User).filter(User.role == "customer").order_by(User.created_at.desc()).all()
    rows = []
    for c in customers:
        orders = db.query(Order).filter(Order.customer_id == c.id, Order.status != "awaiting_payment").all()
        valid = [o for o in orders if o.status not in ("cancelled", "rejected")]
        rows.append(
            {
                **serialize_user(c),
                "total_orders": len(orders),
                "delivered_orders": sum(1 for o in orders if o.status == "delivered"),
                "lifetime_spend_paise": sum(o.total_paise for o in valid),
            }
        )
    return sorted(rows, key=lambda r: r["lifetime_spend_paise"], reverse=True)


@app.put("/api/admin/customers/{customer_id}/status")
def admin_toggle_customer_status(
    customer_id: int,
    payload: dict,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    customer = db.get(User, customer_id)
    if not customer or customer.role != "customer":
        raise HTTPException(status_code=404, detail="Customer not found.")
    is_active = bool(payload.get("is_active", True))
    customer.is_active = is_active
    db.commit()
    db.refresh(customer)
    return serialize_user(customer)


@app.get("/api/admin/delivery-partners")
def admin_delivery_partners(_admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    partners = db.query(User).filter(User.role == "delivery").order_by(User.id.asc()).all()
    result = []
    for p in partners:
        active_cnt = db.query(func.count(Order.id)).filter(
            Order.delivery_partner_id == p.id,
            Order.status.in_(["accepted", "preparing", "out_for_delivery"]),
        ).scalar() or 0
        done_cnt = db.query(func.count(Order.id)).filter(
            Order.delivery_partner_id == p.id,
            Order.status == "delivered",
        ).scalar() or 0
        result.append({**serialize_user(p), "active_deliveries": active_cnt, "completed_deliveries": done_cnt})
    return result


@app.post("/api/admin/delivery-partners", status_code=201)
def admin_add_delivery_partner(
    payload: DeliveryPartnerCreateRequest,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    phone = clean_phone(payload.phone)
    if db.query(User.id).filter(User.phone == phone).first():
        raise HTTPException(status_code=409, detail="Phone number already registered.")
    partner = User(
        name=payload.name.strip(),
        phone=phone,
        password_hash=hash_password(payload.password),
        role="delivery",
    )
    db.add(partner)
    db.commit()
    db.refresh(partner)
    return serialize_user(partner)


@app.put("/api/admin/delivery-partners/{partner_id}")
def admin_update_delivery_partner(
    partner_id: int,
    payload: DeliveryPartnerUpdateRequest,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    partner = db.get(User, partner_id)
    if not partner or partner.role != "delivery":
        raise HTTPException(status_code=404, detail="Delivery partner not found.")
    if payload.name is not None:
        partner.name = payload.name.strip()
    if payload.phone is not None:
        new_phone = clean_phone(payload.phone)
        conflict = db.query(User.id).filter(User.phone == new_phone, User.id != partner.id).first()
        if conflict:
            raise HTTPException(status_code=409, detail="This phone number is already used by another account.")
        partner.phone = new_phone
    if payload.password:
        partner.password_hash = hash_password(payload.password)
    if payload.is_active is not None:
        partner.is_active = payload.is_active
    db.commit()
    db.refresh(partner)
    return serialize_user(partner)


@app.delete("/api/admin/delivery-partners/{partner_id}")
def admin_delete_delivery_partner(
    partner_id: int,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    partner = db.get(User, partner_id)
    if not partner or partner.role != "delivery":
        raise HTTPException(status_code=404, detail="Delivery partner not found.")
    # Unassign past & active orders safely before removing partner
    db.query(Order).filter(Order.delivery_partner_id == partner_id).update({"delivery_partner_id": None})
    db.delete(partner)
    db.commit()
    return {"ok": True}


@app.put("/api/admin/account")
def admin_update_account(
    payload: AdminCredentialsUpdateRequest,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not verify_password(payload.current_password, admin.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if payload.name is not None:
        admin.name = payload.name.strip()
    if payload.email is not None:
        admin.email = payload.email.strip() or None
    if payload.phone is not None:
        new_phone = clean_phone(payload.phone)
        conflict = db.query(User.id).filter(User.phone == new_phone, User.id != admin.id).first()
        if conflict:
            raise HTTPException(status_code=409, detail="This mobile number is already used by another account.")
        admin.phone = new_phone
    if payload.new_password:
        admin.password_hash = hash_password(payload.new_password)
    db.commit()
    db.refresh(admin)
    return {"access_token": create_access_token(admin), "user": serialize_user(admin)}


@app.put("/api/admin/store/settings")
def admin_update_settings(
    payload: StoreSettingsUpdateRequest,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    st = get_store_settings(db)
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(st, field, value.strip() if isinstance(value, str) else value)
    if st.is_open:
        st.paused_reason = None
    db.commit()
    db.refresh(st)
    return serialize_settings(st)


@app.post("/api/admin/orders/clear-demo")
def admin_clear_demo_data(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    # Safely clear all orders, payments, logs, and initial sample demo accounts
    # while keeping Owner Admin, Store Settings, Categories, and Menu intact.
    db.query(OrderStatusLog).delete(synchronize_session=False)
    db.query(Payment).delete(synchronize_session=False)
    db.query(OrderItem).delete(synchronize_session=False)
    deleted_orders = db.query(Order).delete(synchronize_session=False)
    demo_phones = ["7777777777", "7777777776", "8888888888", "8888888887"]
    deleted_users = (
        db.query(User)
        .filter(User.role != "admin", User.phone.in_(demo_phones))
        .delete(synchronize_session=False)
    )
    db.commit()
    return {"ok": True, "deleted_orders": deleted_orders, "deleted_demo_users": deleted_users}


# ---------------------------------------------------------------------------
# Delivery Partner Portal
# ---------------------------------------------------------------------------

@app.get("/api/delivery/orders")
def delivery_orders(user: User = Depends(require_delivery_or_admin), db: Session = Depends(get_db)):
    q = db.query(Order).options(joinedload(Order.items), joinedload(Order.payment), joinedload(Order.delivery_partner))
    if user.role == "delivery":
        q = q.filter(Order.delivery_partner_id == user.id)
    else:
        q = q.filter(Order.status.in_(["accepted", "preparing", "out_for_delivery", "delivered"]))
    orders = q.order_by(Order.created_at.desc()).all()
    # Hide delivery OTP from delivery partner so they must ask customer at the door!
    return [serialize_order(o, include_otp=False) for o in orders]


@app.post("/api/delivery/orders/{order_code}/out-for-delivery")
def delivery_pickup(
    order_code: str,
    user: User = Depends(require_delivery_or_admin),
    db: Session = Depends(get_db),
):
    order = _load_order(db, order_code)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    if user.role == "delivery" and order.delivery_partner_id != user.id:
        raise HTTPException(status_code=403, detail="This order is not assigned to you.")
    if order.status not in ("accepted", "preparing"):
        raise HTTPException(status_code=400, detail="Order is not ready for pickup.")

    old = order.status
    order.status = "out_for_delivery"
    db.add(
        OrderStatusLog(
            order_id=order.id,
            old_status=old,
            new_status="out_for_delivery",
            changed_by_id=user.id,
            changed_by_name=user.name,
            note=f"Picked up by {user.name} — on the way!",
        )
    )
    db.commit()
    return {"order": serialize_order(_load_order(db, order_code), include_otp=False)}


@app.post("/api/delivery/orders/{order_code}/deliver")
def delivery_complete(
    order_code: str,
    payload: DeliveryCompleteRequest,
    user: User = Depends(require_delivery_or_admin),
    db: Session = Depends(get_db),
):
    order = _load_order(db, order_code)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    if user.role == "delivery" and order.delivery_partner_id != user.id:
        raise HTTPException(status_code=403, detail="This order is not assigned to you.")
    if order.status not in ("accepted", "preparing", "out_for_delivery"):
        raise HTTPException(status_code=400, detail="Order cannot be marked delivered right now.")
    if payload.otp.strip() != order.delivery_otp:
        raise HTTPException(status_code=400, detail="Incorrect 4-digit OTP. Please confirm with the student.")
    if order.payment_mode == "cod" and not payload.cod_collected:
        raise HTTPException(status_code=400, detail="Please confirm COD cash collection before completing delivery.")

    old = order.status
    order.status = "delivered"
    if order.payment_mode == "cod":
        order.cod_collected = True
        order.payment_status = "paid"
        if order.payment:
            order.payment.status = "captured"
            order.payment.verified_at = utcnow()
    db.add(
        OrderStatusLog(
            order_id=order.id,
            old_status=old,
            new_status="delivered",
            changed_by_id=user.id,
            changed_by_name=user.name,
            note="Delivered & verified with customer OTP." + (" COD cash collected." if order.payment_mode == "cod" else ""),
        )
    )
    db.commit()
    return {"order": serialize_order(_load_order(db, order_code), include_otp=False)}


# ---------------------------------------------------------------------------
# Frontend Static Hosting
# ---------------------------------------------------------------------------

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/sw.js")
def serve_sw():
    return FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/api/app-qr")
def app_download_qr(request: Request):
    # Generate a crisp printable QR code pointing directly to this live app URL
    forwarded_proto = request.headers.get("x-forwarded-proto")
    scheme = forwarded_proto or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    app_url = f"{scheme}://{host}/"
    qr = qrcode.QRCode(version=None, box_size=10, border=3)
    qr.add_data(app_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#13161f", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(
        content=buf.getvalue(),
        media_type="image/png",
        headers={"Content-Disposition": 'inline; filename="HostelBite-App-QR.png"', "Cache-Control": "no-store"},
    )


@app.get("/")
def serve_index():
    return FileResponse(STATIC_DIR / "index.html")
