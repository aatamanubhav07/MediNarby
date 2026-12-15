"""Firebase Cloud Messaging (FCM) push: the screen-off order alarm.

Polling rings the pharmacy page only while it is open. This module adds
the missing half: a data-only, high-priority FCM message to the Android
apps, so a locked partner phone can ring for a new order and a customer
phone can show an order update. The in-app polling/ringing is unchanged
and remains the fallback.

Privacy, deliberately strict: a push payload carries ONLY a type, the
public order code (``MN-XXXXXX``) and, for customer order updates, the
order status. Never a medicine name, prescription detail, customer
name/mobile/address, or an amount. The app must fetch the real order
from this server with its own login; FCM is only a wake-up bell.

Optional by design: with no Firebase service-account file (see
``Config.firebase_service_account_file``), an invalid one, or the
``cryptography`` package not installed yet, push is silently disabled
and the site behaves exactly as before. The service-account JSON is
uploaded by the owner himself to the server only -- it is never in
code, a ZIP, git or a test. The Firebase project id is read from that
file, so there is no second setting to get wrong.

Transport: FCM HTTP v1 with a service-account OAuth2 JWT (RS256),
signed with ``cryptography`` -- one well-known dependency with binary
wheels, instead of the google-auth stack; the JWT flow below is small
and standard. ``requests`` is used as-is, so the ``http_proxy`` /
``https_proxy`` environment of the PythonAnywhere free tier is honoured
(``.googleapis.com`` is on its allowlist). The access token is cached
until shortly before it expires.

Sending is inline and synchronous, on purpose: the pilot has a handful
of shops/riders, each request has a short timeout, and inline keeps
database/app-context handling and tests simple and deterministic. The
trade-off is that an order request can wait a few seconds extra when
FCM is slow (at most one timeout per registered device). A push failure
can NEVER fail or roll back an order: every public function here
catches everything, logs without tokens or secrets, and returns.
Triggers are hooked in app/routes.py, always after the database commit.
"""

from __future__ import annotations

import base64
import json
import logging
import re
import threading
import time
from datetime import timedelta

import requests
from flask import current_app, has_app_context

from .utils import iso, utcnow

TIMEOUT_SECONDS = 5
# A new-order alarm that arrives ten minutes late is worse than none
# (the search window itself is ten minutes); customer updates may wait
# longer for a phone to come back online.
TTL_SECONDS = {"new_order": 600, "rider_order": 600,
               "order_update": 3600, "verification": 180}
STALE_TOKEN_DAYS = 90  # apps re-register on launch; older rows are dead
_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
_DEFAULT_TOKEN_URI = "https://oauth2.googleapis.com/token"
_PROJECT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,62}$")

_lock = threading.Lock()
_cache: dict = {}  # path+mtime -> {project_id, access_token, expires_at}


def _logger():
    return current_app.logger if has_app_context() else logging.getLogger(__name__)


# ------------------------------------------------------------ token store
def prune_stale(db) -> None:
    """Drop device tokens no app has refreshed in STALE_TOKEN_DAYS."""
    db.execute("DELETE FROM push_tokens WHERE updated_at < ?",
               (iso(utcnow() - timedelta(days=STALE_TOKEN_DAYS)),))


def register_token(db, user_id: int, token: str, app: str, platform: str) -> None:
    """Store a device token, reassigning it to this user if another
    account held it (a phone changed hands, or the same phone switched
    from the pharmacy login to the rider login). One token, one user,
    always -- so an alarm can never ring the previous owner."""
    prune_stale(db)
    now = iso()
    db.execute(
        "INSERT INTO push_tokens (user_id, token, app, platform,"
        " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)"
        " ON CONFLICT(token) DO UPDATE SET user_id = excluded.user_id,"
        " app = excluded.app, platform = excluded.platform,"
        " updated_at = excluded.updated_at",
        (user_id, token, app, platform, now, now))
    db.commit()


def unregister_token(db, user_id: int, token: str) -> None:
    """Delete a token only if it belongs to this user."""
    db.execute("DELETE FROM push_tokens WHERE token = ? AND user_id = ?",
               (token, user_id))
    db.commit()


def _tokens(db, where: str, params: tuple) -> list[str]:
    fresh = iso(utcnow() - timedelta(days=STALE_TOKEN_DAYS))
    rows = db.execute(
        "SELECT t.token FROM push_tokens t JOIN users u ON u.id = t.user_id"
        f" WHERE t.updated_at >= ? AND {where}", (fresh, *params)).fetchall()
    return [r["token"] for r in rows]


# ------------------------------------------------------------ credentials
def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _service_account(config) -> dict | None:
    """The owner's Firebase service-account JSON, or None (push off)."""
    path = config.firebase_service_account_file
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _logger().warning("push: service account file is unreadable; push off")
        return None
    if not isinstance(data, dict) or not _PROJECT_ID_RE.match(
            str(data.get("project_id") or "")) \
            or not str(data.get("client_email") or "").strip() \
            or not str(data.get("private_key") or "").strip():
        _logger().warning("push: service account file is incomplete; push off")
        return None
    token_uri = str(data.get("token_uri") or _DEFAULT_TOKEN_URI)
    if not token_uri.startswith("https://"):
        _logger().warning("push: service account token_uri is not https; push off")
        return None
    data["token_uri"] = token_uri
    return data


def _signed_jwt(account: dict, now: int) -> str:
    """An RS256 service-account JWT for the firebase.messaging scope.

    ``cryptography`` is imported here, lazily, so a server that has not
    run pip install yet still starts and simply has no push."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    header = {"alg": "RS256", "typ": "JWT"}
    if account.get("private_key_id"):
        header["kid"] = str(account["private_key_id"])
    claims = {"iss": account["client_email"], "scope": _SCOPE,
              "aud": account["token_uri"], "iat": now, "exp": now + 3600}
    signing_input = ".".join(
        _b64url(json.dumps(part, separators=(",", ":")).encode("utf-8"))
        for part in (header, claims))
    key = serialization.load_pem_private_key(
        str(account["private_key"]).encode("utf-8"), password=None)
    signature = key.sign(signing_input.encode("ascii"),
                         padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input}.{_b64url(signature)}"


def _credentials(config) -> tuple[str, str] | None:
    """(project_id, access_token), cached until near expiry, or None
    when push is not configured / not usable. Never raises for a
    missing file or package; the caller catches the rest."""
    account = _service_account(config)
    if account is None:
        return None
    path = config.firebase_service_account_file
    try:
        stamp = (str(path), path.stat().st_mtime_ns, path.stat().st_size)
    except OSError:
        return None
    with _lock:
        cached = _cache.get(stamp)
        if cached and cached["expires_at"] > time.time() + 60:
            return cached["project_id"], cached["access_token"]
        try:
            assertion = _signed_jwt(account, int(time.time()))
        except ImportError:
            _logger().warning("push: cryptography is not installed; push off")
            return None
        except Exception:
            _logger().warning("push: service account key cannot sign; push off")
            return None
        response = requests.post(
            account["token_uri"],
            data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                  "assertion": assertion},
            timeout=TIMEOUT_SECONDS)
        if response.status_code != 200:
            _logger().warning("push: OAuth token request failed (HTTP %s)",
                              response.status_code)
            return None
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        access_token = str(body.get("access_token") or "")
        if not access_token:
            _logger().warning("push: OAuth response had no access token")
            return None
        _cache.clear()
        _cache[stamp] = {
            "project_id": account["project_id"],
            "access_token": access_token,
            "expires_at": time.time() + int(body.get("expires_in") or 3600)}
        return account["project_id"], access_token


# ---------------------------------------------------------------- sending
def _http_post(url: str, access_token: str, payload: dict):
    """The one FCM network call (tests replace this; no test touches the
    network). requests honours the proxy environment by default."""
    return requests.post(
        url, json=payload, timeout=TIMEOUT_SECONDS,
        headers={"Authorization": f"Bearer {access_token}",
                 "Content-Type": "application/json; charset=UTF-8"})


def _token_is_dead(response) -> bool:
    """True only when FCM blames the registration token itself:
    UNREGISTERED (app uninstalled / token rotated), SENDER_ID_MISMATCH,
    or INVALID_ARGUMENT about the token. A payload bug must never prune
    every device, so a bare 400 is not enough."""
    try:
        data = response.json()
    except ValueError:
        return False
    error = data.get("error") if isinstance(data, dict) else None
    if not isinstance(error, dict):
        return False
    codes = {str(d.get("errorCode") or "") for d in error.get("details") or []
             if isinstance(d, dict)}
    if codes & {"UNREGISTERED", "SENDER_ID_MISMATCH"}:
        return True
    message = str(error.get("message") or "").lower()
    if "INVALID_ARGUMENT" in codes or error.get("status") == "INVALID_ARGUMENT":
        return "token" in message or "registration" in message
    return response.status_code == 404 and error.get("status") == "NOT_FOUND"


def _send(db, config, tokens: list[str], data: dict) -> None:
    if not tokens:
        return  # nobody registered: no file read, no network, as before
    credentials = _credentials(config)
    if credentials is None:
        return  # push not configured: the site behaves exactly as before
    project_id, access_token = credentials
    url = (f"https://fcm.googleapis.com/v1/projects/{project_id}"
           "/messages:send")
    dead = []
    for token in tokens:
        payload = {"message": {
            "token": token,
            "data": data,  # data-only: the app builds its own alarm
            "android": {
                "priority": "HIGH",
                "ttl": f"{TTL_SECONDS[data['type']]}s",
                # One pending message per order+type per device: a newer
                # status replaces an undelivered older one.
                "collapse_key": f"{data['type']}-{data['order_code']}",
            }}}
        try:
            response = _http_post(url, access_token, payload)
        except Exception as exc:  # one bad device must not stop the rest
            _logger().warning("push: %s send failed (%s)",
                              data["type"], type(exc).__name__)
            continue
        if response.status_code == 200:
            continue
        _logger().warning("push: %s send got HTTP %s",
                          data["type"], response.status_code)
        if _token_is_dead(response):
            dead.append(token)
    if dead:
        db.executemany("DELETE FROM push_tokens WHERE token = ?",
                       [(t,) for t in dead])
        db.commit()


def _order(db, order_id: int):
    return db.execute("SELECT id, public_code, status, customer_id"
                      " FROM orders WHERE id = ?", (order_id,)).fetchone()


def _safe(work) -> None:
    """Push is a bell, never a gate: no failure here may reach an order."""
    try:
        work()
    except Exception as exc:
        _logger().warning("push: notification skipped (%s)", type(exc).__name__)


# ------------------------------------------------------- public triggers
def notify_new_order(db, config, order_id: int) -> None:
    """Alarm every linked pharmacy that has not declined this order.
    The same call serves a brand-new order (nobody has declined) and a
    last-moment rebroadcast (the cancelling shop and earlier decliners
    are already in order_declines, so they are not rung again)."""
    def work():
        order = _order(db, order_id)
        if order is None or order["status"] != "SEARCHING":
            return
        tokens = _tokens(
            db, "u.role = 'pharmacy' AND t.app = 'partner'"
            " AND EXISTS (SELECT 1 FROM pharmacies p WHERE p.user_id = u.id"
            "   AND p.alerts_enabled = 1"  # owner turned alerts off: quiet
            "   AND NOT EXISTS (SELECT 1 FROM order_declines d"
            "                   WHERE d.order_id = ? AND d.pharmacy_id = p.id))",
            (order_id,))
        _send(db, config, tokens,
              {"type": "new_order", "order_code": order["public_code"]})
    _safe(work)


def notify_rider_order(db, config, order_id: int,
                       exclude_user_id: int | None = None) -> None:
    """Alarm all riders when an order becomes rider-visible (a pharmacy
    accepted it, a prescription was verified, or a rider gave it back --
    that rider is excluded, they just said no)."""
    def work():
        order = _order(db, order_id)
        if order is None or order["status"] != "ACCEPTED":
            return
        where = "u.role = 'rider' AND t.app = 'partner'"
        params: tuple = ()
        if exclude_user_id is not None:
            where += " AND u.id != ?"
            params = (exclude_user_id,)
        _send(db, config, _tokens(db, where, params),
              {"type": "rider_order", "order_code": order["public_code"]})
    _safe(work)


def _customer_tokens(db, order) -> list[str]:
    if order["customer_id"] is None:  # order from before accounts
        return []
    return _tokens(db, "u.id = ? AND u.role = 'customer' AND t.app = 'customer'",
                   (order["customer_id"],))


def notify_customer(db, config, order_id: int) -> None:
    """Order update to the owning customer: type, order code and the
    order's current status, read fresh from the database so a stale
    row can never announce the wrong status."""
    def work():
        order = _order(db, order_id)
        if order is not None:
            _send(db, config, _customer_tokens(db, order),
                  {"type": "order_update", "order_code": order["public_code"],
                   "status": order["status"]})
    _safe(work)


def notify_verification(db, config, order_id: int) -> None:
    """The barcode verification card is waiting for the customer's
    accept. Type and order code only, like every other payload."""
    def work():
        order = _order(db, order_id)
        if order is not None:
            _send(db, config, _customer_tokens(db, order),
                  {"type": "verification", "order_code": order["public_code"]})
    _safe(work)
