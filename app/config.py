import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    app_name: str = "HostelBite"
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./hostelbite.db")
    jwt_secret: str = os.getenv("JWT_SECRET", "hostelbite-dev-secret-change-in-prod-2026")
    jwt_algorithm: str = "HS256"
    jwt_expire_hours: int = 72
    # Set these env vars in production to connect live Razorpay checkout & webhooks.
    razorpay_key_id: str = os.getenv("RAZORPAY_KEY_ID", "")
    razorpay_key_secret: str = os.getenv("RAZORPAY_KEY_SECRET", "hostelbite-demo-rzp-secret")
    razorpay_webhook_secret: str = os.getenv("RAZORPAY_WEBHOOK_SECRET", "hostelbite-demo-webhook-secret")

    @property
    def is_live_razorpay(self) -> bool:
        return bool(self.razorpay_key_id and os.getenv("RAZORPAY_KEY_SECRET"))


settings = Settings()
