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


def test_health_and_catalog(client: TestClient):
    assert client.get("/api/health").json()["status"] == "ok"
    cats = client.get("/api/categories").json()
    assert len(cats) >= 5
    prods = client.get("/api/products").json()
    assert len(prods) >= 20
    page = client.get("/")
    assert page.status_code == 200
    assert "HostelBite" in page.text


def test_full_online_order_payment_admin_and_otp_delivery(client: TestClient):
    student_hdr = _login(client, "7777777777", "student123")
    admin_hdr = _login(client, "9999999999", "admin123")
    rider_hdr = _login(client, "8888888888", "delivery123")

    popcorn = next(p for p in client.get("/api/products").json() if "Butter Popcorn" in p["name"])
    initial_stock = popcorn["stock_qty"]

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

    # Double-tap replay returns same order without double stock deduction
    r2 = client.post("/api/orders", json=payload, headers=student_hdr)
    assert r2.json()["order"]["order_code"] == code
    assert r2.json()["idempotent_replay"] is True

    after_stock = next(p for p in client.get("/api/products").json() if p["id"] == popcorn["id"])["stock_qty"]
    assert after_stock == initial_stock - 2

    # Invalid payment signature must be rejected
    bad_pay = client.post(
        f"/api/orders/{code}/pay/verify",
        json={
            "gateway_order_id": session["gateway_order_id"],
            "gateway_payment_id": session["demo_payment_id"],
            "signature": "forged_signature",
            "method": "upi",
        },
        headers=student_hdr,
    )
    assert bad_pay.status_code == 400

    # Valid payment signature marks order paid & NEW
    good_pay = client.post(
        f"/api/orders/{code}/pay/verify",
        json={
            "gateway_order_id": session["gateway_order_id"],
            "gateway_payment_id": session["demo_payment_id"],
            "signature": session["demo_signature"],
            "method": "upi",
        },
        headers=student_hdr,
    )
    assert good_pay.status_code == 200
    assert good_pay.json()["order"]["status"] == "new"
    assert good_pay.json()["order"]["payment_status"] == "paid"

    # Customer cannot access admin endpoint
    assert client.get("/api/admin/dashboard", headers=student_hdr).status_code == 403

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
    gw_oid = onl.json()["payment_session"]["gateway_order_id"]
    wh_body = json.dumps({
        "event": "payment.captured",
        "payload": {"payment": {"entity": {"order_id": gw_oid, "id": "pay_wh_001", "method": "upi"}}},
    }).encode("utf-8")
    wh_sig = hmac.new(settings.razorpay_webhook_secret.encode("utf-8"), wh_body, hashlib.sha256).hexdigest()
    wh_res = client.post("/api/webhooks/razorpay", content=wh_body, headers={"x-razorpay-signature": wh_sig})
    assert wh_res.status_code == 200
    assert client.get(f"/api/orders/{onl_code}", headers=student_hdr).json()["payment_status"] == "paid"

    # Admin pauses store -> new orders blocked
    client.put("/api/admin/store/settings", json={"is_open": False, "paused_reason": "Rain"}, headers=admin_hdr)
    blocked = client.post(
        "/api/orders",
        json={"items": [{"product_id": samosa["id"], "quantity": 1}], "hostel_block": "A", "room_number": "1", "payment_mode": "cod"},
        headers=student_hdr,
    )
    assert blocked.status_code == 503
    client.put("/api/admin/store/settings", json={"is_open": True}, headers=admin_hdr)
