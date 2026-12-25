import os
from dataclasses import dataclass


def _load_database_url() -> str:
    raw = (
        os.getenv("DATABASE_URL")
        or os.getenv("NEON_DATABASE_URL")
        or os.getenv("POSTGRES_URL")
        or os.getenv("DATABASEURL")
        or os.getenv("databaseurl")
        or ""
    ).strip()
    # Handle accidental surrounding quotes or `psql '...'` copy-paste from Neon dashboard
    if raw.startswith("psql "):
        raw = raw[5:].strip()
    raw = raw.strip("'\"")
    if not raw:
        return "sqlite:///./hostelbite.db"
    # SQLAlchemy 2.0 requires postgresql:// instead of legacy postgres://
    if raw.startswith("postgres://"):
        raw = "postgresql://" + raw[len("postgres://"):]
    # Explicitly select whichever PostgreSQL driver is installed (works on Python 3.12/3.13/3.14)
    if raw.startswith("postgresql://"):
        try:
            import psycopg  # noqa: F401
            raw = "postgresql+psycopg://" + raw[len("postgresql://"):]
        except ImportError:
            raw = "postgresql+psycopg2://" + raw[len("postgresql://"):]
    return raw


def _load_jwt_secret() -> str:
    return (
        os.getenv("JWT_SECRET")
        or os.getenv("JWT")
        or os.getenv("jwt")
        or "hostelbite-dev-secret-change-in-prod-2026"
    ).strip()


@dataclass(frozen=True)
class Settings:
    app_name: str = "HostelBite"
    database_url: str = _load_database_url()
    jwt_secret: str = _load_jwt_secret()
    jwt_algorithm: str = "HS256"
    jwt_expire_hours: int = int(os.getenv("JWT_EXPIRE_HOURS", "720"))  # 30 days persistent login
    # Optional owner admin defaults (used when initializing an empty database)
    admin_name: str = os.getenv("ADMIN_NAME", "Owner Admin")
    admin_phone: str = os.getenv("ADMIN_PHONE", "9999999999")
    admin_password: str = os.getenv("ADMIN_PASSWORD", "admin123")
    admin_email: str = os.getenv("ADMIN_EMAIL", "owner@hostelbite.in")
    # Default owner UPI ID for dynamic QR checkout (editable anytime in Admin Store Settings)
    default_upi_id: str = os.getenv("DEFAULT_UPI_ID", "8885452700@ybl")
    default_upi_payee_name: str = os.getenv("DEFAULT_UPI_PAYEE_NAME", "HostelBite")
    # Set these env vars in production to connect live Razorpay checkout & webhooks.
    razorpay_key_id: str = os.getenv("RAZORPAY_KEY_ID", "")
    razorpay_key_secret: str = os.getenv("RAZORPAY_KEY_SECRET", "hostelbite-demo-rzp-secret")
    razorpay_webhook_secret: str = os.getenv("RAZORPAY_WEBHOOK_SECRET", "hostelbite-demo-webhook-secret")

    @property
    def is_live_razorpay(self) -> bool:
        return bool(self.razorpay_key_id and os.getenv("RAZORPAY_KEY_SECRET"))


settings = Settings()
