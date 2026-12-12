"""Authentication: customer, pharmacy and rider - three separate walls.

Passwords are hashed with Werkzeug's scrypt hasher. Login creates a
server-side session row; the browser only holds a random token in an
HttpOnly, SameSite=Lax cookie, and only the token's hash is stored.
The future mobile app uses the same accounts with a bearer token
(``POST /api/auth/token``): also random, hashed at rest, expiring and
revocable on logout. Accounts are created with ``setup_users.py`` -- as many pharmacies and
riders as the pilot needs -- and there are no default passwords anywhere
in this codebase. Every pharmacy login owns exactly one shop row (name,
address, map pin) in the ``pharmacies`` table.
"""

from __future__ import annotations

import sqlite3
from datetime import timedelta
from functools import wraps

from flask import current_app, g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from .db import get_db
from .utils import error_response, iso, new_token, token_hash, utcnow

COOKIE_NAME = "medinearby_session"
ROLES = ("pharmacy", "rider")  # staff roles setup_users.py may create
# Login rate limiting: this many failures for one username+IP (or the
# larger number from one IP across usernames) inside the window locks
# further tries until the oldest failures fall out of the window.
# Temporary only - an account can never be locked forever.
MAX_FAILURES = 5
MAX_IP_FAILURES = 30
LOCKOUT_MINUTES = 15
CUSTOMER_PREFIX = "customer:"  # customer usernames can never be staff ones


def create_or_update_user(conn: sqlite3.Connection, username: str, password: str,
                          role: str, display_name: str) -> int:
    """Create a login, or reset its password. Returns the user id.

    A username can never silently change role: reusing a rider's username
    for a pharmacy (or the other way round) is an error, not an update.
    """
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    if len(password) < 8:
        raise ValueError("password must be at least 8 characters")
    username = username.strip().lower()
    if not username or ":" in username:
        raise ValueError("username is required and cannot contain ':'")
    existing = conn.execute(
        "SELECT id, role FROM users WHERE username = ?", (username,)).fetchone()
    if existing is not None and existing["role"] != role:
        raise ValueError(
            f"username {username!r} already belongs to a {existing['role']} account")
    conn.execute(
        """
        INSERT INTO users (username, password_hash, role, display_name, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(username) DO UPDATE SET
            password_hash = excluded.password_hash,
            display_name = excluded.display_name
        """,
        (username, generate_password_hash(password), role,
         display_name.strip(), iso()),
    )
    conn.commit()
    return conn.execute(
        "SELECT id FROM users WHERE username = ?", (username,)).fetchone()["id"]


def create_or_update_pharmacy(conn: sqlite3.Connection, username: str, password: str,
                              owner_name: str, shop_name: str, address: str,
                              lat: float, lng: float) -> int:
    """Create/update a pharmacy login together with its shop. Returns shop id."""
    lat, lng = float(lat), float(lng)
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
        raise ValueError("shop coordinates are not a valid map location")
    if not shop_name.strip() or not address.strip():
        raise ValueError("shop name and address are required")
    user_id = create_or_update_user(conn, username, password, "pharmacy", owner_name)
    conn.execute(
        """
        INSERT INTO pharmacies (user_id, shop_name, address, lat, lng, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id) DO UPDATE SET
            shop_name = excluded.shop_name, address = excluded.address,
            lat = excluded.lat, lng = excluded.lng
        """,
        (user_id, shop_name.strip(), address.strip(), lat, lng, iso()),
    )
    conn.commit()
    return conn.execute(
        "SELECT id FROM pharmacies WHERE user_id = ?", (user_id,)).fetchone()["id"]


def pharmacy_for_user(conn: sqlite3.Connection, user_id: int):
    """The shop owned by a pharmacy login, or None (legacy login with no shop)."""
    return conn.execute(
        "SELECT * FROM pharmacies WHERE user_id = ?", (user_id,)).fetchone()


# ---------------------------------------------------------------- customers
def customer_username(mobile: str) -> str:
    """Internal username for a customer. Staff usernames may not contain
    ':', so a customer can never collide with - or escalate into - a
    pharmacy/rider account, whatever mobile number they type."""
    return CUSTOMER_PREFIX + mobile


class AccountExistsError(ValueError):
    pass


def create_customer(conn: sqlite3.Connection, name: str, mobile: str,
                    password: str) -> sqlite3.Row:
    """Customer signup: name + mobile + password. ``mobile`` must already
    be normalised (+91XXXXXXXXXX). There is deliberately NO OTP here:
    real SMS OTP needs a paid SMS provider (see docs/API.md), and a fake
    one would be worse than none. The mobile is therefore unverified,
    which is why old pre-account orders are never handed to an account
    on the strength of the number alone."""
    name = str(name or "").strip()
    if not 2 <= len(name) <= 80:
        raise ValueError("Name must be 2-80 characters.")
    if len(str(password or "")) < 8:
        raise ValueError("Password must be at least 8 characters.")
    username = customer_username(mobile)
    if conn.execute("SELECT 1 FROM users WHERE username = ? OR mobile = ?",
                    (username, mobile)).fetchone():
        raise AccountExistsError(
            "An account with this mobile number already exists. Please log in.")
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, role, display_name,"
            " created_at, mobile) VALUES (?, ?, 'customer', ?, ?, ?)",
            (username, generate_password_hash(password), name, iso(), mobile))
        conn.commit()
    except sqlite3.IntegrityError:  # two signups for one number at once
        conn.rollback()
        raise AccountExistsError(
            "An account with this mobile number already exists. Please log in.") from None
    return conn.execute("SELECT * FROM users WHERE username = ?",
                        (username,)).fetchone()


def reset_customer_password(conn: sqlite3.Connection, mobile: str,
                            password: str) -> str:
    """Owner-side reset (setup_users.py) until SMS OTP exists. Revokes the
    customer's sessions too. Returns the customer's name."""
    if len(str(password or "")) < 8:
        raise ValueError("password must be at least 8 characters")
    user = conn.execute(
        "SELECT * FROM users WHERE username = ? AND role = 'customer'",
        (customer_username(mobile),)).fetchone()
    if user is None:
        raise ValueError(f"no customer account for {mobile}")
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                 (generate_password_hash(password), user["id"]))
    conn.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
    conn.execute("DELETE FROM login_attempts WHERE username = ?",
                 (user["username"],))
    conn.commit()
    return user["display_name"]


# ---------------------------------------------------------------- login
def _recent_failures(db, username: str, ip: str) -> tuple[int, int]:
    since = iso(utcnow() - timedelta(minutes=LOCKOUT_MINUTES))
    db.execute("DELETE FROM login_attempts WHERE attempted_at < ?", (since,))
    mine = db.execute(
        "SELECT COUNT(*) AS n FROM login_attempts WHERE username = ? AND ip = ?",
        (username, ip)).fetchone()["n"]
    total = db.execute(
        "SELECT COUNT(*) AS n FROM login_attempts WHERE ip = ?",
        (ip,)).fetchone()["n"] if ip else 0
    return mine, total


def login_locked(username: str, ip: str) -> bool:
    mine, total = _recent_failures(get_db(), username, ip)
    get_db().commit()
    return mine >= MAX_FAILURES or total >= MAX_IP_FAILURES


def record_failure(username: str, ip: str) -> None:
    db = get_db()
    db.execute("INSERT INTO login_attempts (username, ip, attempted_at)"
               " VALUES (?, ?, ?)", (username, ip, iso()))
    db.commit()


def attempt_login(username: str, password: str, ip: str = "",
                  allowed_roles: tuple = ROLES):
    """(user, locked). One generic failure for a wrong password, an
    unknown account and an account of the wrong kind alike - a login
    screen never reveals that an account exists, or which kind it is.
    Failures are rate-limited in the database (see MAX_FAILURES)."""
    username = str(username or "").strip().lower()
    ip = str(ip or "")
    if login_locked(username, ip):
        return None, True
    user = get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    if user is None or user["role"] not in allowed_roles or \
            not check_password_hash(user["password_hash"], str(password or "")):
        record_failure(username, ip)
        return None, False
    db = get_db()  # a real login clears this username+IP's failures
    db.execute("DELETE FROM login_attempts WHERE username = ? AND ip = ?",
               (username, ip))
    db.commit()
    return user, False


def start_session(user_id: int, kind: str = "cookie"):
    """Create a cookie session or an app bearer token. Returns (token, expiry)
    for bearer, just the token for the cookie path the website already uses."""
    cfg = current_app.config["MEDINEARBY"]
    token = new_token()
    life = (timedelta(days=cfg.api_token_days) if kind == "bearer"
            else timedelta(hours=cfg.session_hours))
    expires = iso(utcnow() + life)
    db = get_db()
    db.execute("DELETE FROM sessions WHERE expires_at < ?", (iso(),))
    db.execute(
        "INSERT INTO sessions (token_hash, user_id, created_at, expires_at, kind)"
        " VALUES (?, ?, ?, ?, ?)",
        (token_hash(token), user_id, iso(), expires, kind),
    )
    db.commit()
    return (token, expires) if kind == "bearer" else token


def _presented_token():
    """(token, kind): Authorization: Bearer wins, else the web cookie."""
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer ") and header[7:].strip():
        return header[7:].strip(), "bearer"
    return request.cookies.get(COOKIE_NAME), "cookie"


def end_session() -> None:
    """Revoke exactly the cookie session or bearer token that was presented."""
    token, _kind = _presented_token()
    if token:
        db = get_db()
        db.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash(token),))
        db.commit()


def current_user() -> sqlite3.Row | None:
    if "user" not in g:
        g.user = None
        token, g.auth_kind = _presented_token()
        if token:
            g.user = get_db().execute(
                """
                SELECT users.* FROM sessions
                JOIN users ON users.id = sessions.user_id
                WHERE sessions.token_hash = ? AND sessions.expires_at > ?
                  AND sessions.kind = ?
                """,
                (token_hash(token), iso(), g.auth_kind),
            ).fetchone()
    return g.user


def set_session_cookie(response, token: str):
    cfg = current_app.config["MEDINEARBY"]
    response.set_cookie(
        COOKIE_NAME, token,
        max_age=cfg.session_hours * 3600,
        httponly=True, samesite="Lax", secure=cfg.cookie_secure, path="/",
    )
    return response


def _csrf_refusal():
    """The X-Requested-With refusal for a state-changing cookie request,
    or None. A bearer token is never sent by a browser automatically,
    so the app does not need the header."""
    if g.get("auth_kind") != "bearer" and request.method not in ("GET", "HEAD") and \
            request.headers.get("X-Requested-With") != "MediNearby":
        return error_response("Invalid request.", 400, "invalid_request")
    return None


def require_login(view):
    """Any logged-in account (customer, pharmacy or rider), with the
    same CSRF header rule as require_role. Used by the push-token
    endpoints, which every app needs and which check the role against
    the app being registered themselves."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            return error_response("Please log in.", 401, "unauthorized")
        return _csrf_refusal() or view(*args, **kwargs)
    return wrapped


def require_role(role: str):
    """Reject anyone who is not logged in with exactly this role.

    State-changing requests must also carry the ``X-Requested-With``
    header our own frontend sends; together with the SameSite=Lax cookie
    and JSON-only bodies this blocks cross-site form posts.
    """
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None:
                return error_response("Please log in.", 401, "unauthorized")
            if user["role"] != role:
                return error_response("This account does not have access here.", 403, "forbidden")
            return _csrf_refusal() or view(*args, **kwargs)
        return wrapped
    return decorator
