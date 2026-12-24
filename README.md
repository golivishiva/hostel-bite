# HostelBite — College Hostel Snack Delivery

End-to-end production-ready web app for college hostel snack delivery (Swiggy/Zomato-style storefront, live Owner Admin dashboard, Delivery Partner OTP portal, Razorpay-compatible HMAC payment verification & webhooks, atomic stock control, and SQLite WAL / PostgreSQL database).

## Run Locally
```bash
cd c:\smart_url_shorten\hostelbite
uvicorn app.main:app --host 0.0.0.0 --port 8080
```
Open: `http://localhost:8080`

## Demo Accounts
- **Student:** `7777777777` / `student123`
- **Owner Admin:** `9999999999` / `admin123`
- **Delivery Partner:** `8888888888` / `delivery123`

## Production Environment Variables
- `DATABASE_URL` (e.g. PostgreSQL URL on Supabase/Render/Neon)
- `JWT_SECRET` (strong random secret)
- `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`
