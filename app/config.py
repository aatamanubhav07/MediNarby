"""Application configuration.

Settings come from environment variables. For local development a simple
``.env`` file in the project root is also read (see ``.env.example``);
real environment variables always take priority over the file.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """Load KEY=VALUE lines from ``path`` without overriding the real env."""
    if not path.is_file():
        return
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


def _env_bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Config:
    database_path: Path
    host: str = "127.0.0.1"
    port: int = 5000
    debug: bool = False
    cookie_secure: bool = False  # set True behind HTTPS in production
    session_hours: int = 12
    # Delivery pricing (founder's rules): Rs. 20 normally, FREE when the
    # medicine subtotal is Rs. 200 or more, and FREE on a customer's
    # first order. The rules themselves live in app/orders.py and are
    # always applied on the server.
    delivery_fee_paise: int = 2000  # Rs. 20.00
    free_delivery_threshold_paise: int = 20000  # Rs. 200.00
    delivery_estimate_minutes: int = 40
    # Demo payment QR only (app/demo_payment.py): no gateway, no real
    # money. A demo QR stays usable for this long, then it must be retried.
    demo_payment_expiry_minutes: int = 5
    # Honest delay display, computed on the server from real order
    # timestamps (never invented). A stage is "taking longer than usual"
    # past its threshold; past delivery_estimate_minutes overall the
    # order is plainly shown as delayed. SEARCHING orders that no pharmacy
    # accepts within search_timeout_minutes end as TIMED_OUT (evaluated
    # lazily on API reads - no cron needed on PythonAnywhere).
    search_delay_minutes: int = 3
    search_timeout_minutes: int = 10
    prescription_check_delay_minutes: int = 5
    rider_search_delay_minutes: int = 5
    rider_pickup_delay_minutes: int = 15
    rider_delivery_delay_minutes: int = 20
    gps_stale_minutes: int = 2
    # MediNearby Verification and the last-moment shop change.
    # near_expiry_days counts back from the END of the printed expiry
    # month; verification_delay_minutes is when waiting for the pharmacy
    # or the customer is shown as taking longer than usual;
    # rebroadcast_extra_minutes is the disclosed estimate added when a
    # shop cannot give the medicine at the last moment (the original
    # delivery promise itself is never silently moved).
    near_expiry_days: int = 30
    verification_delay_minutes: int = 5
    rebroadcast_extra_minutes: int = 10
    # Where the customer map opens before they drop a pin (Rohtak).
    # Pharmacies are NOT configured here: every linked shop has its own
    # name, address and pin, added with setup_users.py.
    map_center_lat: float = 28.8955
    map_center_lng: float = 76.6066
    # Private prescription images: outside static/, random names, no public
    # URL. Defaults beside the database (see from_env).
    upload_dir: Path | None = None
    # Prescription scanner. The key comes from the environment ONLY, is never
    # in code/JS/git, and repr=False keeps it out of logs. No key = local
    # checks + pharmacist manual verification (AI extraction honestly off).
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = "gemini-3.8-flash"
    scanner_timeout_seconds: int = 35
    # MediNearby/pharmacy POLICY, not Indian law: Rule 65 has no universal
    # prescription expiry (docs/SCANNER.md). Older than this is rejected by
    # the AI gate for a fresh prescription.
    prescription_max_age_days: int = 180
    api_token_days: int = 7  # bearer tokens for the future mobile app
    cors_allowed_origins: tuple = ()  # exact origins only, never "*"
    # Firebase Cloud Messaging (app/push.py). The service-account JSON is
    # uploaded by the owner himself to the server only -- never in code, a
    # ZIP or git. No file = push silently off, the site exactly as before.
    # The Firebase project id is read from the file itself.
    firebase_service_account_file: Path | None = None  # set in from_env

    @classmethod
    def from_env(cls, overrides: dict | None = None) -> "Config":
        _load_dotenv(PROJECT_ROOT / ".env")
        db = Path(os.environ.get("DATABASE_PATH", PROJECT_ROOT / "medinearby.db"))
        if not db.is_absolute():
            db = PROJECT_ROOT / db
        values = dict(
            database_path=db,
            host=os.environ.get("HOST", "127.0.0.1"),
            port=int(os.environ.get("PORT", "5000")),
            debug=_env_bool("FLASK_DEBUG"),
            cookie_secure=_env_bool("COOKIE_SECURE"),
            session_hours=int(os.environ.get("SESSION_HOURS", "12")),
            delivery_fee_paise=int(os.environ.get("DELIVERY_FEE_PAISE", "2000")),
            free_delivery_threshold_paise=int(
                os.environ.get("FREE_DELIVERY_THRESHOLD_PAISE", "20000")),
            delivery_estimate_minutes=int(os.environ.get("DELIVERY_ESTIMATE_MINUTES", "40")),
            demo_payment_expiry_minutes=int(os.environ.get(
                "DEMO_PAYMENT_EXPIRY_MINUTES", "5")),
            search_delay_minutes=int(os.environ.get("SEARCH_DELAY_MINUTES", "3")),
            search_timeout_minutes=int(os.environ.get("SEARCH_TIMEOUT_MINUTES", "10")),
            prescription_check_delay_minutes=int(os.environ.get(
                "PRESCRIPTION_CHECK_DELAY_MINUTES", "5")),
            rider_search_delay_minutes=int(os.environ.get("RIDER_SEARCH_DELAY_MINUTES", "5")),
            rider_pickup_delay_minutes=int(os.environ.get("RIDER_PICKUP_DELAY_MINUTES", "15")),
            rider_delivery_delay_minutes=int(os.environ.get(
                "RIDER_DELIVERY_DELAY_MINUTES", "20")),
            gps_stale_minutes=int(os.environ.get("GPS_STALE_MINUTES", "2")),
            near_expiry_days=int(os.environ.get("NEAR_EXPIRY_DAYS", "30")),
            verification_delay_minutes=int(os.environ.get(
                "VERIFICATION_DELAY_MINUTES", "5")),
            rebroadcast_extra_minutes=int(os.environ.get(
                "REBROADCAST_EXTRA_MINUTES", "10")),
            map_center_lat=float(os.environ.get("MAP_CENTER_LAT", cls.map_center_lat)),
            map_center_lng=float(os.environ.get("MAP_CENTER_LNG", cls.map_center_lng)),
            gemini_api_key=os.environ.get("GEMINI_API_KEY", "").strip(),
            gemini_model=os.environ.get("GEMINI_MODEL", cls.gemini_model).strip(),
            scanner_timeout_seconds=int(os.environ.get("SCANNER_TIMEOUT_SECONDS", "35")),
            prescription_max_age_days=int(
                os.environ.get("PRESCRIPTION_MAX_AGE_DAYS", "180")),
            api_token_days=int(os.environ.get("API_TOKEN_DAYS", "7")),
            cors_allowed_origins=tuple(
                o.strip() for o in os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",")
                if o.strip() and o.strip() != "*"),  # wildcard+credentials is unsafe
        )
        firebase = Path(os.environ.get(
            "FIREBASE_SERVICE_ACCOUNT_FILE", "firebase-service-account.json"))
        values["firebase_service_account_file"] = (
            firebase if firebase.is_absolute() else PROJECT_ROOT / firebase)
        if os.environ.get("UPLOAD_DIR"):
            upload = Path(os.environ["UPLOAD_DIR"])
            values["upload_dir"] = upload if upload.is_absolute() else PROJECT_ROOT / upload
        values.update(overrides or {})
        if not values.get("upload_dir"):
            values["upload_dir"] = (Path(values["database_path"]).parent
                                    / "private_uploads" / "prescriptions")
        return cls(**values)
