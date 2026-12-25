import hashlib
import hmac
import json
import os
import tempfile

import pytest
from fastapi.testclient import TestClient

_tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
_tmp.close()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp.name}"
os.environ["DEFAULT_UPI_ID"] = ""

from app.config import settings
from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, phone: str, password: str) -> dict:
    r = client.post("/api/auth/login", json={"phone": phone, "password": password})
    assert r.status_code == 200, r.text
    token = r.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _ensure_student(client: TestClient, phone: str = "7777777777", password: str = "student123") -> dict:
    r = client.post("/api/auth/login", json={"phone": phone, "password": password})
    if r.status_code == 401:
        r = client.post(
            "/api/auth/register",
            json={
                "name": "Test Student",
                "phone": phone,
                "password": password,
                "hostel_block": "Boys Hostel - B",
                "room_number": "304",
            },
        )
        assert r.status_code == 201, r.text
    assert r.status_code == 200 or r.status_code == 201
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def _ensure_rider(client: TestClient, admin_hdr: dict, phone: str = "8888888888", password: str = "delivery123") -> dict:
    r = client.post("/api/auth/login", json={"phone": phone, "password": password})
    if r.status_code == 401:
        cr = client.post(
            "/api/admin/delivery-partners",
            json={"name": "Ravi Kumar", "phone": phone, "password": password},
            headers=admin_hdr,
        )
        assert cr.status_code == 201, cr.text
        r = client.post("/api/auth/login", json={"phone": phone, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def test_health_and_catalog(client: TestClient):
    assert client.get("/api/health").json()["status"] == "ok"
    cats = client.get("/api/categories").json()
    assert len(cats) >= 5
    prods = client.get("/api/products").json()
    assert len(prods) >= 20
    # Verify fresh database starts with ZERO sample orders
    admin_hdr = _login(client, "9999999999", "admin123")
    assert client.get("/api/admin/orders", headers=admin_hdr).json() == []
    assert client.get("/api/admin/customers", headers=admin_hdr).json() == []
    assert client.get("/api/admin/delivery-partners", headers=admin_hdr).json() == []
    page = client.get("/")
    assert page.status_code == 200
    assert "HostelBite" in page.text


def test_full_online_order_payment_admin_and_otp_delivery(client: TestClient):
    admin_hdr = _login(client, "9999999999", "admin123")
    student_hdr = _ensure_student(client, "7777777777", "student123")
    rider_hdr = _ensure_rider(client, admin_hdr, "8888888888", "delivery123")

    popcorn = next(p for p in client.get("/api/products").json() if "Butter Popcorn" in p["name"])
    initial_stock = popcorn["stock_qty"]

    # Before Owner configures UPI ID, online order MUST be blocked (no fake auto-paid!)
    blocked_online = client.post(
        "/api/orders",
        json={
            "items": [{"product_id": popcorn["id"], "quantity": 2}],
            "hostel_block": "Boys Hostel - C",
            "room_number": "408",
            "payment_mode": "online",
        },
        headers=student_hdr,
    )
    assert blocked_online.status_code == 400

    # Owner configures real UPI ID & Payee Name in Store Settings
    st_upd = client.put(
        "/api/admin/store/settings",
        json={"upi_id": "owner@ybl", "upi_payee_name": "HostelBite Snacks"},
        headers=admin_hdr,
    )
    assert st_upd.status_code == 200
    assert st_upd.json()["online_payment_enabled"] is True

    # Place online order with idempotency key
    idem = "test-idem-key-001"
    payload = {
        "items": [{"product_id": popcorn["id"], "quantity": 2}],
        "hostel_block": "Boys Hostel - C",
        "room_number": "408",
        "customer_note": "Extra butter please",
        "payment_mode": "online",
        "idempotency_key": idem,
    }
    r1 = client.post("/api/orders", json=payload, headers=student_hdr)
    assert r1.status_code == 201, r1.text
    order = r1.json()["order"]
    session = r1.json()["payment_session"]
    code = order["order_code"]
    otp = order["delivery_otp"]
    assert order["status"] == "awaiting_payment"
    # NO fake demo_signature must ever be returned!
    assert session["mode"] == "upi_qr"
    assert "demo_signature" not in session
    assert "upi://pay?pa=owner@ybl" in session["upi_link"]

    # Dynamic QR image endpoint returns valid PNG
    qr_res = client.get(f"/api/orders/{code}/upi-qr")
    assert qr_res.status_code == 200
    assert qr_res.headers["content-type"] == "image/png"
    assert qr_res.content.startswith(b"\x89PNG")

    # Double-tap replay returns same order without double stock deduction
    r2 = client.post("/api/orders", json=payload, headers=student_hdr)
    assert r2.json()["order"]["order_code"] == code
    assert r2.json()["idempotency_replay" if "idempotency_replay" in r2.json() else "idempotent_replay"] is True

    after_stock = next(p for p in client.get("/api/products").json() if p["id"] == popcorn["id"])["stock_qty"]
    assert after_stock == initial_stock - 2

    # Invalid payment signature must still be rejected
    bad_pay = client.post(
        f"/api/orders/{code}/pay/verify",
        json={
            "gateway_order_id": "order_fake",
            "gateway_payment_id": "pay_fake",
            "signature": "forged_signature",
            "method": "upi",
        },
        headers=student_hdr,
    )
    assert bad_pay.status_code == 400

    # Student submits UTR -> status MUST be verification_pending, NEVER auto-paid!
    utr_res = client.post(
        f"/api/orders/{code}/pay/submit-utr",
        json={"utr_number": "435912345678"},
        headers=student_hdr,
    )
    assert utr_res.status_code == 200
    assert utr_res.json()["order"]["status"] == "new"
    assert utr_res.json()["order"]["payment_status"] == "verification_pending"

    # Customer cannot access admin endpoint
    assert client.get("/api/admin/dashboard", headers=student_hdr).status_code == 403

    # Owner verifies UTR after checking PhonePe/GPay -> NOW marked PAID!
    ver = client.post(f"/api/admin/orders/{code}/action", json={"action": "verify_payment"}, headers=admin_hdr)
    assert ver.status_code == 200
    assert ver.json()["order"]["payment_status"] == "paid"

    # Admin accepts, assigns rider, moves to preparing
    assert client.post(f"/api/admin/orders/{code}/action", json={"action": "accept"}, headers=admin_hdr).status_code == 200
    assert client.post(f"/api/admin/orders/{code}/action", json={"action": "preparing"}, headers=admin_hdr).status_code == 200
    riders = client.get("/api/admin/delivery-partners", headers=admin_hdr).json()
    ravi = next(r for r in riders if r["phone"] == "8888888888")
    assert client.post(
        f"/api/admin/orders/{code}/action",
        json={"action": "assign", "delivery_partner_id": ravi["id"]},
        headers=admin_hdr,
    ).status_code == 200

    # Delivery partner view MUST hide the OTP
    d_orders = client.get("/api/delivery/orders", headers=rider_hdr).json()
    assigned = next(o for o in d_orders if o["order_code"] == code)
    assert "delivery_otp" not in assigned

    # Rider picks up
    assert client.post(f"/api/delivery/orders/{code}/out-for-delivery", headers=rider_hdr).status_code == 200

    # Wrong OTP fails
    assert client.post(f"/api/delivery/orders/{code}/deliver", json={"otp": "0000"}, headers=rider_hdr).status_code == 400

    # Right OTP succeeds
    done = client.post(f"/api/delivery/orders/{code}/deliver", json={"otp": otp}, headers=rider_hdr)
    assert done.status_code == 200
    assert done.json()["order"]["status"] == "delivered"


def test_cod_reject_restores_stock_and_webhook_and_pause(client: TestClient):
    student_hdr = _login(client, "7777777777", "student123")
    admin_hdr = _login(client, "9999999999", "admin123")

    samosa = next(p for p in client.get("/api/products").json() if "Samosa" in p["name"])
    before = samosa["stock_qty"]

    r = client.post(
        "/api/orders",
        json={
            "items": [{"product_id": samosa["id"], "quantity": 3}],
            "hostel_block": "Block A",
            "room_number": "102",
            "payment_mode": "cod",
        },
        headers=student_hdr,
    )
    assert r.status_code == 201
    code = r.json()["order"]["order_code"]

    # Reject restores stock
    rej = client.post(
        f"/api/admin/orders/{code}/action",
        json={"action": "reject", "reason": "Oven busy"},
        headers=admin_hdr,
    )
    assert rej.status_code == 200
    assert rej.json()["order"]["status"] == "rejected"
    after = next(p for p in client.get("/api/products").json() if p["id"] == samosa["id"])["stock_qty"]
    assert after == before

    # Below minimum order (₹40) must be blocked
    too_small = client.post(
        "/api/orders",
        json={
            "items": [{"product_id": samosa["id"], "quantity": 1}],
            "hostel_block": "Block A",
            "room_number": "102",
            "payment_mode": "online",
        },
        headers=student_hdr,
    )
    assert too_small.status_code == 400

    # Webhook verification flow
    onl = client.post(
        "/api/orders",
        json={
            "items": [{"product_id": samosa["id"], "quantity": 2}],
            "hostel_block": "Block A",
            "room_number": "102",
            "payment_mode": "online",
        },
        headers=student_hdr,
    )
    assert onl.status_code == 201, onl.text
    onl_code = onl.json()["order"]["order_code"]
    gw_oid = onl.json()["order"]["payment"]["gateway_order_id"]
    wh_body = json.dumps({
        "event": "payment.captured",
        "payload": {"payment": {"entity": {"order_id": gw_oid, "id": "pay_wh_001", "method": "upi"}}},
    }).encode("utf-8")
    wh_sig = hmac.new(settings.razorpay_webhook_secret.encode("utf-8"), wh_body, hashlib.sha256).hexdigest()
    wh_res = client.post("/api/webhooks/razorpay", content=wh_body, headers={"x-razorpay-signature": wh_sig})
    assert wh_res.status_code == 200
    assert client.get(f"/api/orders/{onl_code}", headers=student_hdr).json()["payment_status"] == "paid"

    # Admin can permanently delete a single order (e.g. test order)
    del_res = client.delete(f"/api/admin/orders/{onl_code}", headers=admin_hdr)
    assert del_res.status_code == 200
    assert client.get(f"/api/orders/{onl_code}", headers=admin_hdr).status_code == 404

    # Admin pauses store -> new orders blocked
    client.put("/api/admin/store/settings", json={"is_open": False, "paused_reason": "Rain"}, headers=admin_hdr)
    blocked = client.post(
        "/api/orders",
        json={"items": [{"product_id": samosa["id"], "quantity": 1}], "hostel_block": "A", "room_number": "1", "payment_mode": "cod"},
        headers=student_hdr,
    )
    assert blocked.status_code == 503
    client.put("/api/admin/store/settings", json={"is_open": True}, headers=admin_hdr)


def test_no_demo_buttons_and_admin_full_crud(client: TestClient):
    # Ensure no 1-click demo login buttons or hardcoded credentials leak in HTML
    html = client.get("/").text
    assert "demo-chip" not in html
    assert "admin123" not in html
    assert "delivery123" not in html

    admin_hdr = _login(client, "9999999999", "admin123")

    # Delivery partner CRUD: Create -> Edit -> Disable -> Enable -> Delete
    new_rider = client.post(
        "/api/admin/delivery-partners",
        json={"name": "Kiran Rider", "phone": "6666666666", "password": "riderpass1"},
        headers=admin_hdr,
    )
    assert new_rider.status_code == 201, new_rider.text
    rid = new_rider.json()["id"]

    upd_rider = client.put(
        f"/api/admin/delivery-partners/{rid}",
        json={"name": "Kiran Express", "phone": "6666666665", "password": "newriderpass", "is_active": False},
        headers=admin_hdr,
    )
    assert upd_rider.status_code == 200
    assert upd_rider.json()["name"] == "Kiran Express"
    assert upd_rider.json()["phone"] == "6666666665"
    assert upd_rider.json()["is_active"] is False

    # Disabled partner cannot login
    assert client.post("/api/auth/login", json={"phone": "6666666665", "password": "newriderpass"}).status_code == 403

    # Re-enable and login with new phone + password
    assert client.put(f"/api/admin/delivery-partners/{rid}", json={"is_active": True}, headers=admin_hdr).status_code == 200
    assert client.post("/api/auth/login", json={"phone": "6666666665", "password": "newriderpass"}).status_code == 200

    # Delete partner safely
    assert client.delete(f"/api/admin/delivery-partners/{rid}", headers=admin_hdr).status_code == 200
    assert client.post("/api/auth/login", json={"phone": "6666666665", "password": "newriderpass"}).status_code == 401

    # Menu category & product CRUD (including deleting a previously ordered product)
    cat = client.post("/api/admin/categories", json={"name": "Ice Creams", "icon": "🍦", "sort_order": 9}, headers=admin_hdr)
    assert cat.status_code == 201
    cid = cat.json()["id"]

    prod = client.post(
        "/api/admin/products",
        json={
            "category_id": cid,
            "name": "Choco Cone",
            "description": "Crunchy waffle cone",
            "emoji": "🍦",
            "price_paise": 5000,
            "mrp_paise": 6000,
            "stock_qty": 15,
            "is_veg": True,
        },
        headers=admin_hdr,
    )
    assert prod.status_code == 201
    pid = prod.json()["id"]

    # Student orders the new snack
    student_hdr = _login(client, "7777777777", "student123")
    ord_res = client.post(
        "/api/orders",
        json={"items": [{"product_id": pid, "quantity": 1}], "hostel_block": "A", "room_number": "101", "payment_mode": "cod"},
        headers=student_hdr,
    )
    assert ord_res.status_code == 201

    # Admin updates & then safely deletes product even though it exists in an order!
    assert client.put(f"/api/admin/products/{pid}", json={"price_paise": 5500, "stock_qty": 20}, headers=admin_hdr).status_code == 200
    assert client.delete(f"/api/admin/products/{pid}", headers=admin_hdr).status_code == 200
    # Empty category can now be deleted
    assert client.delete(f"/api/admin/categories/{cid}", headers=admin_hdr).status_code == 200

    # Owner Admin credentials update (wrong current password rejected)
    bad = client.put(
        "/api/admin/account",
        json={"current_password": "wrong", "name": "Shiva Owner"},
        headers=admin_hdr,
    )
    assert bad.status_code == 400

    ok = client.put(
        "/api/admin/account",
        json={
            "current_password": "admin123",
            "name": "Shiva Owner",
            "phone": "9876543210",
            "new_password": "OwnerStrongPassword99",
        },
        headers=admin_hdr,
    )
    assert ok.status_code == 200
    # Old password fails, new phone + password works from any device!
    assert client.post("/api/auth/login", json={"phone": "9999999999", "password": "admin123"}).status_code == 401
    fresh = client.post("/api/auth/login", json={"phone": "9876543210", "password": "OwnerStrongPassword99"})
    assert fresh.status_code == 200
    assert fresh.json()["user"]["role"] == "admin"
    assert fresh.json()["user"]["name"] == "Shiva Owner"

    # Clear demo orders endpoint leaves Owner Admin & menu intact while resetting orders/demo users
    new_admin_hdr = {"Authorization": f"Bearer {fresh.json()['access_token']}"}
    clr = client.post("/api/admin/orders/clear-demo", headers=new_admin_hdr)
    assert clr.status_code == 200
    assert clr.json()["ok"] is True
    assert client.get("/api/admin/orders", headers=new_admin_hdr).json() == []
    assert len(client.get("/api/products").json()) >= 20


def test_ist_utc_timestamps_cod_label_and_db_url_normalization(client: TestClient):
    from app.config import _load_database_url

    # Health exposes persistence status
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert "database_type" in health
    assert "persistent_db" in health

    # Database URL normalizer handles Neon psql paste & postgres:// legacy scheme
    old_env = os.environ.get("DATABASE_URL")
    try:
        os.environ["DATABASE_URL"] = "psql 'postgres://user:pass@ep-cool.neon.tech/neondb?sslmode=require'"
        norm = _load_database_url()
        assert norm.startswith(("postgresql+psycopg://", "postgresql+psycopg2://"))
        assert norm.endswith("user:pass@ep-cool.neon.tech/neondb?sslmode=require")
    finally:
        if old_env is not None:
            os.environ["DATABASE_URL"] = old_env

    # Ensure UI never mislabels COD as PREPAID
    js = client.get("/static/app.js").text
    assert "PREPAID ✓" not in js
    assert "COD • PAID (CASH)" in js
    assert "Asia/Kolkata" in js

    # Ensure created_at always includes explicit UTC offset (+00:00)
    admin_hdr = _login(client, "9876543210", "OwnerStrongPassword99")
    student_hdr = _ensure_student(client, "7777777777", "student123")
    popcorn = next(p for p in client.get("/api/products").json() if "Butter Popcorn" in p["name"])
    ord_res = client.post(
        "/api/orders",
        json={"items": [{"product_id": popcorn["id"], "quantity": 1}], "hostel_block": "A", "room_number": "1", "payment_mode": "cod"},
        headers=student_hdr,
    )
    assert ord_res.status_code == 201
    created_at = ord_res.json()["order"]["created_at"]
    assert created_at.endswith("+00:00") or created_at.endswith("Z"), f"Missing TZ in {created_at}"
    client.delete(f"/api/admin/orders/{ord_res.json()['order']['order_code']}", headers=admin_hdr)


def test_one_phone_one_role_anti_spoof_spam_and_block(client: TestClient):
    admin_hdr = _login(client, "9876543210", "OwnerStrongPassword99")

    # Admin's phone CANNOT be reused by a customer (even with +91 or leading 0!)
    for variant in ("9876543210", "+919876543210", "09876543210"):
        dup_cust = client.post(
            "/api/auth/register",
            json={"name": "Fake", "phone": variant, "password": "password123", "hostel_block": "A", "room_number": "1"},
        )
        assert dup_cust.status_code == 409, f"Allowed duplicate variant {variant}"

    # Admin's phone CANNOT be reused as a delivery partner
    dup_rider = client.post(
        "/api/admin/delivery-partners",
        json={"name": "Fake Rider", "phone": "+91 9876543210", "password": "password123"},
        headers=admin_hdr,
    )
    assert dup_rider.status_code == 409

    # Create a dedicated prankster student to test spoofing, spam limit & blocking
    reg = client.post(
        "/api/auth/register",
        json={"name": "Spam Test", "phone": "6111111111", "password": "password123", "hostel_block": "C", "room_number": "99"},
    )
    assert reg.status_code == 201
    spam_hdr = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    spam_id = reg.json()["user"]["id"]
    popcorn = next(p for p in client.get("/api/products").json() if "Butter Popcorn" in p["name"])

    # Cannot spoof someone else's phone number on an order
    spoof = client.post(
        "/api/orders",
        json={
            "items": [{"product_id": popcorn["id"], "quantity": 1}],
            "hostel_block": "C",
            "room_number": "99",
            "customer_phone": "9876543210",
            "payment_mode": "cod",
        },
        headers=spam_hdr,
    )
    assert spoof.status_code == 400

    # Max 3 active orders per customer
    created_codes = []
    for _ in range(3):
        r = client.post(
            "/api/orders",
            json={"items": [{"product_id": popcorn["id"], "quantity": 1}], "hostel_block": "C", "room_number": "99", "payment_mode": "cod"},
            headers=spam_hdr,
        )
        assert r.status_code == 201
        created_codes.append(r.json()["order"]["order_code"])
    fourth = client.post(
        "/api/orders",
        json={"items": [{"product_id": popcorn["id"], "quantity": 1}], "hostel_block": "C", "room_number": "99", "payment_mode": "cod"},
        headers=spam_hdr,
    )
    assert fourth.status_code == 429

    # Owner blocks prankster -> immediately barred from login & API
    blk = client.put(f"/api/admin/customers/{spam_id}/status", json={"is_active": False}, headers=admin_hdr)
    assert blk.status_code == 200
    assert blk.json()["is_active"] is False
    assert client.get("/api/orders/mine", headers=spam_hdr).status_code == 401
    assert client.post("/api/auth/login", json={"phone": "6111111111", "password": "password123"}).status_code == 403

    # Clean up test orders
    for code in created_codes:
        client.delete(f"/api/admin/orders/{code}", headers=admin_hdr)

