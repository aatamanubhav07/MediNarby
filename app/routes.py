"""HTTP routes: four pages and a small JSON API.

Live updates use short polling (every 3 seconds from the frontend). For a
small pilot that is simpler and more reliable than websockets, works
through every proxy, and survives page refreshes; it can be swapped for
SSE/websockets later without changing the data model. A locked phone is
woken by Firebase Cloud Messaging instead (app/push.py, hooked below
after each database commit); with no Firebase file on the server that
bell is simply off and polling carries on exactly as before.
"""

from __future__ import annotations

import json
import secrets
from datetime import timedelta

from flask import (Blueprint, Response, current_app, jsonify, redirect,
                   render_template, request, send_file, send_from_directory)

from . import auth, demo_payment, push, scanner
from .catalog import alternatives, serialize_product
from .db import get_db
from .orders import (ACTIVE_RIDER_STATUSES, RIDER_ACTIONS, NoPharmaciesError,
                     ValidationError, accept_proposal, audit_prescription,
                     apply_timeouts, cancel_by_customer, cancel_by_pharmacy,
                     cart_products, create_order, decline_proposal,
                     delivery_failed, drop_by_rider, get_order,
                     linked_pharmacy_count, normalize_phone,
                     pharmacist_decision, quote,
                     serialize_order, transition, valid_coordinates)
from .utils import error_response, iso, token_hash, utcnow
from .verification import (VerificationError,
                           apply_verification_timeouts, customer_decision,
                           pharmacy_confirm, submit_verification,
                           verification_state)

bp = Blueprint("main", __name__)


def cfg():
    return current_app.config["MEDINEARBY"]


@bp.before_request
def _lazy_timeouts():
    """No cron on the free host: a SEARCHING order past its window is
    ended as TIMED_OUT just before any API read or action, so every
    screen (and a late pharmacy Accept) sees the truth."""
    if request.path.startswith("/api/") and request.path != "/api/health":
        # One customer push per order this call actually ended -- the
        # transition itself, never a push on every read.
        for order_id in apply_timeouts(get_db(), cfg()):
            push.notify_customer(get_db(), cfg(), order_id)
        apply_verification_timeouts(get_db())  # 3-min customer clock


# ---------------------------------------------------------------- pages
# The login wall is enforced HERE, on the server, before any template is
# chosen - not by hiding things in the browser. A visitor who is not
# logged in as a customer is never sent the customer app's markup at all,
# and a console's markup is only ever sent to that exact role. Someone
# logged in as the wrong kind of account is sent back to their own app,
# so a customer does not even see a staff login screen.
HOME = {"customer": "/", "pharmacy": "/pharmacy", "rider": "/rider"}


def _customer_login(next_path="/"):
    return render_template("customer_login.html", user=None, next_path=next_path)


def _wall(role: str, next_path: str = "/"):
    """None if the visitor may see this role's page, else the response to
    send instead (their own app, or a login screen with nothing else)."""
    user = auth.current_user()
    if user is not None:
        return None if user["role"] == role else redirect(HOME[user["role"]])
    if role == "customer":
        return _customer_login(next_path)
    return render_template("portal_login.html", user=None, role=role,
                           heading=role.capitalize(), home_url=HOME[role])


@bp.get("/")
def customer_page():
    blocked = _wall("customer")
    if blocked is not None:
        return blocked
    return render_template("customer.html", user=auth.current_user())


@bp.get("/product/<int:product_id>")
def product_page(product_id):
    # Same customer wall as the shop: a guest gets only the login screen
    # (and returns here after logging in), staff go back to their own app.
    blocked = _wall("customer", f"/product/{product_id}")
    if blocked is not None:
        return blocked
    return render_template("product.html", user=auth.current_user(),
                           product_id=product_id)


@bp.get("/orders")
def my_orders_page():
    blocked = _wall("customer", "/orders")
    if blocked is not None:
        return blocked
    return render_template("my_orders.html", user=auth.current_user())


@bp.get("/orders/<int:order_id>")
def my_order_page(order_id):
    blocked = _wall("customer", f"/orders/{order_id}")
    if blocked is not None:
        return blocked
    return render_template("track.html", user=auth.current_user())


@bp.get("/track/<token>")
def track_page(token):
    # The private token alone is no longer enough: tracking needs the
    # customer's login too, and the API checks the order is theirs.
    blocked = _wall("customer", request.path)
    if blocked is not None:
        return blocked
    return render_template("track.html", user=auth.current_user())


@bp.get("/pharmacy")
def pharmacy_page():
    blocked = _wall("pharmacy")
    if blocked is not None:
        return blocked
    return render_template("pharmacy.html", heading="Pharmacy",
                           user=auth.current_user(), home_url="/pharmacy")


@bp.get("/rider")
def rider_page():
    blocked = _wall("rider")
    if blocked is not None:
        return blocked
    return render_template("rider.html", heading="Rider",
                           user=auth.current_user(), home_url="/rider")


@bp.get("/robots.txt")
def robots():
    # Portals are unlisted direct links, never linked from the customer
    # app; keep them (and private tracking/API URLs) out of search engines.
    return Response("User-agent: *\nDisallow: /pharmacy\nDisallow: /rider\n"
                    "Disallow: /track/\nDisallow: /orders\nDisallow: /api/\n",
                    mimetype="text/plain")


@bp.get("/service-worker.js")
def service_worker():
    # Root path so its scope is the whole site. It caches static shell files
    # only -- never API, order or prescription data.
    response = send_from_directory(current_app.static_folder, "service-worker.js")
    response.headers["Cache-Control"] = "no-cache"
    return response


# ------------------------------------------------- customer API (login first)
# Only /api/health is public. The catalog, pricing, alternatives, orders
# and tracking all need a customer session (or customer bearer token).
@bp.get("/api/health")
def health():
    get_db().execute("SELECT 1")
    return jsonify(status="ok")


@bp.get("/api/config")
@auth.require_role("customer")
def public_config():
    c = cfg()
    return jsonify(
        map_center={"lat": c.map_center_lat, "lng": c.map_center_lng},
        delivery_fee_paise=c.delivery_fee_paise,
        free_delivery_threshold_paise=c.free_delivery_threshold_paise,
        delivery_estimate_minutes=c.delivery_estimate_minutes,
        linked_pharmacies=linked_pharmacy_count(get_db()),
        ai_scanner_enabled=bool(c.gemini_api_key),
        prescription_max_age_days=c.prescription_max_age_days,
        near_expiry_days=c.near_expiry_days,
        verification_delay_minutes=c.verification_delay_minutes,
        rebroadcast_extra_minutes=c.rebroadcast_extra_minutes,
    )


@bp.get("/api/products")
@auth.require_role("customer")
def products():
    """Medicine library search: ?q=&category=&prescription=required|not_required
    &limit=&offset=. Blocked controlled items are shown as not available for
    delivery and are never orderable. No stock/availability exists here."""
    db = get_db()
    where, params = ["active = 1"], []
    q = (request.args.get("q") or "").strip()
    if q:
        like = f"%{q}%"
        where.append("(name LIKE ? OR brand LIKE ? OR composition_json LIKE ?"
                     " OR category LIKE ? OR sku LIKE ?)")
        params += [like] * 5
    if request.args.get("category"):
        where.append("category = ?"); params.append(request.args["category"])
    rx = request.args.get("prescription")
    if rx in ("required", "not_required"):
        where.append("prescription_required = ?")
        params.append(1 if rx == "required" else 0)
    try:
        limit = min(500, max(1, int(request.args.get("limit", 60))))
        offset = max(0, int(request.args.get("offset", 0)))
    except ValueError:
        return error_response("Invalid limit/offset.", 400, "validation_error")
    clause = " AND ".join(where)
    total = db.execute(f"SELECT COUNT(*) AS n FROM products WHERE {clause}",
                       params).fetchone()["n"]
    rows = db.execute(
        f"SELECT * FROM products WHERE {clause}"
        " ORDER BY blocked, prescription_required, name LIMIT ? OFFSET ?",
        (*params, limit, offset)).fetchall()
    categories = [r["category"] for r in db.execute(
        "SELECT DISTINCT category FROM products WHERE active = 1 AND category != ''"
        " ORDER BY category")]
    return jsonify(products=[serialize_product(r) for r in rows], total=total,
                   limit=limit, offset=offset, categories=categories)


@bp.get("/api/products/<int:product_id>")
@auth.require_role("customer")
def product_detail(product_id):
    """One catalog item for its dedicated page, with exact same-salt
    options. Blocked items are described as not available and offered no
    alternatives; non-drug/Ayurvedic items have no salt to match on
    (catalog.alternatives already returns none for them). No stock or
    availability exists here -- the first linked pharmacy to accept an
    order confirms it has the item."""
    db = get_db()
    product = db.execute("SELECT * FROM products WHERE id = ? AND active = 1",
                         (product_id,)).fetchone()
    if product is None:
        return error_response("Medicine not found.", 404, "not_found")
    return jsonify(product=serialize_product(product),
                   alternatives=[] if product["blocked"]
                   else alternatives(db, product),
                   note="Same composition, strength and form. You choose - "
                        "nothing is substituted automatically, the "
                        "prescription rule stays the same, and the pharmacist "
                        "confirms before dispensing.")


@bp.get("/api/products/<int:product_id>/alternatives")
@auth.require_role("customer")
def product_alternatives(product_id):
    """Exact same salt(s) + strengths + dosage form. The customer chooses;
    nothing is auto-substituted and a pharmacist confirms before dispensing."""
    db = get_db()
    product = db.execute("SELECT * FROM products WHERE id = ? AND active = 1",
                         (product_id,)).fetchone()
    if product is None:
        return error_response("Medicine not found.", 404, "not_found")
    return jsonify(product=serialize_product(product),
                   alternatives=[] if product["blocked"] else alternatives(db, product),
                   note="Same composition, strength and form. You choose - "
                        "nothing is substituted automatically, the "
                        "prescription rule stays the same, and the pharmacist "
                        "confirms before dispensing.")


@bp.post("/api/delivery-pricing")
@auth.require_role("customer")
def delivery_pricing_preview():
    """Exact checkout pricing for a cart, for the logged-in account, so
    the customer sees the real delivery charge before placing the order.
    A phone in the body is ignored - pricing follows the account."""
    user = auth.current_user()
    try:
        return jsonify(quote(get_db(), cfg(), request.get_json(silent=True) or {},
                             customer_id=user["id"], phone=user["mobile"]))
    except ValidationError as exc:
        return error_response(str(exc), 400, "validation_error")


@bp.post("/api/orders")
@auth.require_role("customer")
def place_order():
    """JSON for a no-prescription order; multipart (``order`` JSON field +
    ``prescription`` photo) when any item needs a prescription. The scanner
    gate runs BEFORE the order is broadcast to pharmacies."""
    db, c = get_db(), cfg()
    upload = request.files.get("prescription")
    if request.form.get("order"):
        try:
            payload = json.loads(request.form["order"])
        except ValueError:
            return error_response("Invalid order.", 400, "validation_error")
    else:
        payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return error_response("Invalid order.", 400, "validation_error")
    # Pay on delivery (the default, unchanged) or the honest demo QR
    # (app/demo_payment.py: no gateway, no real money). Nothing else.
    payment_method = payload.get("payment_method", "pay_on_delivery")
    if payment_method not in ("pay_on_delivery", "demo_upi_qr"):
        return error_response("Invalid payment method.", 400, "validation_error")
    stored_path = None
    try:
        products = cart_products(db, payload)
        rx_products = [p for p in products if p["prescription_required"]]
        prescription = None
        if rx_products:
            if upload is None or not upload.filename:
                return error_response(
                    "A prescription photo is required for: "
                    + ", ".join(p["name"] for p in rx_products) + ".",
                    400, "prescription_required")
            if payload.get("prescription_consent") is not True:
                return error_response(
                    "Please tick the consent box for prescription checking.",
                    400, "consent_required")
            customer = payload.get("customer") or {}
            patient = str(payload.get("patient_name") or customer.get("name")
                          or auth.current_user()["display_name"]).strip()
            if len(patient) < 2:
                return error_response("Patient name is required.", 400,
                                      "validation_error")
            data = upload.read(scanner.MAX_BYTES + 1)
            prescription = scanner.scan_prescription(
                db, c, data, patient, rx_products)
            prescription["patient_name"] = patient
            c.upload_dir.mkdir(parents=True, exist_ok=True)
            name = secrets.token_hex(24) + prescription["extension"]
            stored_path = c.upload_dir / name
            stored_path.write_bytes(data)  # private dir, random name, no URL
            prescription["stored_name"] = name
        if payment_method == "demo_upi_qr":
            # The whole order is validated, the scanner gate above has
            # passed and the server has priced it -- but NO order is
            # created or broadcast yet. That happens only on demo
            # success (or pay on delivery) below.
            attempt, attempt_token = demo_payment.create_attempt(
                db, c, payload, prescription, auth.current_user())
            return jsonify(demo_payment=demo_payment.serialize_attempt(
                attempt, attempt_token)), 200
        order, token = create_order(db, c, payload, prescription,
                                    account=auth.current_user())
    except scanner.ScannerRejected as exc:
        return error_response("Prescription not accepted. " + " ".join(exc.reasons),
                              422, "prescription_rejected", reasons=exc.reasons)
    except scanner.ScannerUnavailable as exc:
        return error_response(str(exc), 503, "scanner_unavailable")
    except ValidationError as exc:
        if stored_path:
            stored_path.unlink(missing_ok=True)
        return error_response(str(exc), 400, "validation_error")
    except NoPharmaciesError as exc:
        if stored_path:
            stored_path.unlink(missing_ok=True)
        return error_response(str(exc), 503, "no_pharmacies")
    push.notify_new_order(db, c, order["id"])  # after the commit; never raises
    return jsonify(
        order=serialize_order(db, order),
        tracking_url=f"/track/{token}",
    ), 201


# --------------------------------------- demo payment (no real money)
# Customer-only, own attempt only (another customer gets a plain 404,
# staff 403, guests 401). See app/demo_payment.py: the QR is harmless
# plain text and success/failure are rehearsal buttons, not a gateway.
def _demo_payment_call(work):
    try:
        return work(), None
    except demo_payment.DemoPaymentError as exc:
        return None, error_response(exc.message, exc.status, exc.code)
    except ValidationError as exc:
        return None, error_response(str(exc), 400, "validation_error")
    except NoPharmaciesError as exc:
        return None, error_response(str(exc), 503, "no_pharmacies")


def _demo_order_response(result):
    order, tracking_url, created = result
    if created:  # exactly once: a duplicate success creates nothing
        push.notify_new_order(get_db(), cfg(), order["id"])
    return jsonify(order=serialize_order(get_db(), order),
                   tracking_url=tracking_url), 201 if created else 200


@bp.post("/api/demo-payments/<token>/success")
@auth.require_role("customer")
def demo_payment_success(token):
    """Create/broadcast the order once, marked demo_paid. A duplicate
    returns the same order; expired is 409 demo_payment_expired."""
    result, error = _demo_payment_call(lambda: demo_payment.succeed(
        get_db(), cfg(), token, auth.current_user()))
    return error or _demo_order_response(result)


@bp.post("/api/demo-payments/<token>/fail")
@auth.require_role("customer")
def demo_payment_fail(token):
    """No order, no broadcast, first-order free delivery untouched."""
    result, error = _demo_payment_call(lambda: demo_payment.fail(
        get_db(), cfg(), token, auth.current_user()))
    return error or jsonify(
        demo_payment=demo_payment.serialize_attempt(result, token))


@bp.post("/api/demo-payments/<token>/retry")
@auth.require_role("customer")
def demo_payment_retry(token):
    """Fresh reference/QR/expiry at a re-quoted amount, same token. An
    attempt that already became an order is a 409, not a second QR."""
    result, error = _demo_payment_call(lambda: demo_payment.retry(
        get_db(), cfg(), token, auth.current_user()))
    return error or jsonify(
        demo_payment=demo_payment.serialize_attempt(result, token))


@bp.post("/api/demo-payments/<token>/pay-on-delivery")
@auth.require_role("customer")
def demo_payment_pay_on_delivery(token):
    """Place the same validated order as pay on delivery, once."""
    result, error = _demo_payment_call(lambda: demo_payment.pay_on_delivery(
        get_db(), cfg(), token, auth.current_user()))
    return error or _demo_order_response(result)


@bp.get("/api/track/<token>")
@auth.require_role("customer")
def track(token):
    db = get_db()
    order = db.execute("SELECT * FROM orders WHERE tracking_token_hash = ?",
                       (token_hash(token),)).fetchone()
    user = auth.current_user()
    # New orders: only the account that placed it. An order from before
    # accounts existed has no owner, so its private token must be paired
    # with a login on the same mobile - never the number alone, and never
    # a stranger holding a forwarded link. Anything else is a plain 404.
    if order is None or not (
            order["customer_id"] == user["id"] if order["customer_id"] is not None
            else order["customer_phone"] == user["mobile"]):
        return error_response("This tracking link is not valid.", 404, "not_found")
    return jsonify(order=serialize_order(db, order))


@bp.get("/api/customer/orders")
@auth.require_role("customer")
def my_orders():
    """This account's orders only. Pre-account orders are deliberately not
    listed by mobile number: without SMS OTP a number is unverified, so
    they stay reachable only through their private tracking link."""
    db = get_db()
    rows = db.execute(
        "SELECT * FROM orders WHERE customer_id = ?"
        " ORDER BY created_at DESC, id DESC LIMIT 100",
        (auth.current_user()["id"],)).fetchall()
    return jsonify(orders=[serialize_order(db, r) for r in rows])


@bp.post("/api/customer/orders/<int:order_id>/cancel")
@auth.require_role("customer")
def my_order_cancel(order_id):
    """Own order only, any time before pickup; reason optional."""
    db = get_db()
    order = get_order(db, order_id)
    if order is None or order["customer_id"] != auth.current_user()["id"]:
        return error_response("Order not found.", 404, "not_found")
    reason = str((request.get_json(silent=True) or {}).get("reason") or "").strip()
    if not cancel_by_customer(db, order_id, auth.current_user()["id"], reason):
        return error_response(
            "This order can no longer be cancelled - the rider has already "
            "picked up the medicine, or the order is already closed.",
            409, "conflict")
    push.notify_customer(db, cfg(), order_id)
    return jsonify(order=serialize_order(db, get_order(db, order_id)))


@bp.get("/api/customer/orders/<int:order_id>")
@auth.require_role("customer")
def my_order(order_id):
    db = get_db()
    order = get_order(db, order_id)
    if order is None or order["customer_id"] != auth.current_user()["id"]:
        return error_response("Order not found.", 404, "not_found")
    return jsonify(order=serialize_order(db, order))


def _verification_error(exc):
    return error_response(str(exc), exc.status, exc.code)


@bp.post("/api/customer/orders/<int:order_id>/verification")
@auth.require_role("customer")
def my_order_verification(order_id):
    """MediNearby Verification: the owning customer accepts the scanned
    medicine, or rejects it with a reason. Silence is never acceptance, and
    the customer may still cancel the order any time before pickup."""
    db = get_db()
    order = get_order(db, order_id)
    if order is None or order["customer_id"] != auth.current_user()["id"]:
        return error_response("Order not found.", 404, "not_found")
    try:
        customer_decision(db, order, request.get_json(silent=True) or {})
    except VerificationError as exc:
        return _verification_error(exc)
    return jsonify(order=serialize_order(db, get_order(db, order_id)))


# ---------------------------------------------------------------- auth
def _user_json(user) -> dict:
    data = {"role": user["role"], "display_name": user["display_name"]}
    if user["role"] == "customer":
        data["mobile"] = user["mobile"]  # internal username stays internal
    else:
        data["username"] = user["username"]
    if user["role"] == "pharmacy":
        shop = auth.pharmacy_for_user(get_db(), user["id"])
        data["shop"] = ({"name": shop["shop_name"], "address": shop["address"],
                         "alerts_enabled": bool(shop["alerts_enabled"])}
                        if shop else None)
    return data


def _locked():
    return error_response(
        f"Too many failed attempts. Please try again in "
        f"{auth.LOCKOUT_MINUTES} minutes.", 429, "rate_limited")


def _logged_in(user, want_token: bool, status: int = 200):
    if want_token:
        token, expires = auth.start_session(user["id"], kind="bearer")
        return jsonify(access_token=token, token_type="Bearer",
                       expires_at=expires, user=_user_json(user)), status
    response = jsonify(user=_user_json(user))
    response.status_code = status
    return auth.set_session_cookie(response, auth.start_session(user["id"]))


def _staff_login(body):
    """Pharmacy/rider only. A customer account, an unknown username and a
    wrong password all fail identically; a role in the body narrows it to
    that one portal."""
    role = body.get("role")
    allowed = (role,) if role in auth.ROLES else auth.ROLES
    return auth.attempt_login(body.get("username"), body.get("password"),
                              request.remote_addr or "", allowed)


def _customer_credentials(body):
    """(user, locked, error_response) for a mobile + password login."""
    try:
        mobile = normalize_phone(body.get("mobile"))
    except ValidationError:
        # Same generic failure as a wrong password - and still counted.
        auth.record_failure("customer:invalid", request.remote_addr or "")
        return None, False, None
    user, locked = auth.attempt_login(auth.customer_username(mobile),
                                      body.get("password"),
                                      request.remote_addr or "", ("customer",))
    return user, locked, None


@bp.post("/api/auth/customer/signup")
def customer_signup():
    """Name + mobile + password. No OTP: real SMS OTP needs a paid SMS
    provider, and a fake one would only pretend to verify (docs/API.md).
    ``{"client": "app"}`` returns a bearer token instead of a cookie."""
    body = request.get_json(silent=True) or {}
    try:
        mobile = normalize_phone(body.get("mobile"))
    except ValidationError as exc:
        return error_response(str(exc), 400, "validation_error")
    key = "signup:" + mobile
    if auth.login_locked(key, request.remote_addr or ""):
        return _locked()
    try:
        user = auth.create_customer(get_db(), body.get("name"), mobile,
                                    str(body.get("password") or ""))
    except auth.AccountExistsError as exc:
        auth.record_failure(key, request.remote_addr or "")
        return error_response(str(exc), 409, "account_exists")
    except ValueError as exc:
        return error_response(str(exc), 400, "validation_error")
    return _logged_in(user, body.get("client") == "app", status=201)


@bp.post("/api/auth/customer/login")
def customer_login():
    body = request.get_json(silent=True) or {}
    user, locked, _ = _customer_credentials(body)
    if locked:
        return _locked()
    if user is None:
        return error_response("Wrong mobile number or password.", 401, "unauthorized")
    return _logged_in(user, body.get("client") == "app")


@bp.post("/api/auth/login")
def login():
    """Staff cookie login for the unlisted pharmacy/rider portals. There
    is no public signup for either - accounts come from setup_users.py."""
    body = request.get_json(silent=True) or {}
    user, locked = _staff_login(body)
    if locked:
        return _locked()
    if user is None:
        return error_response("Wrong username or password.", 401, "unauthorized")
    return _logged_in(user, False)


@bp.post("/api/auth/token")
def login_token():
    """Bearer-token login for the mobile app - same accounts, all three
    kinds: ``{mobile, password}`` for a customer, ``{username, password,
    role}`` for pharmacy/rider. The token is shown once, stored hashed,
    expires, and logout revokes it."""
    body = request.get_json(silent=True) or {}
    if body.get("mobile") or body.get("role") == "customer":
        user, locked, _ = _customer_credentials(body)
        message = "Wrong mobile number or password."
    else:
        user, locked = _staff_login(body)
        message = "Wrong username or password."
    if locked:
        return _locked()
    if user is None:
        return error_response(message, 401, "unauthorized")
    return _logged_in(user, True)


@bp.post("/api/auth/logout")
def logout():
    auth.end_session()
    response = jsonify(status="logged-out")
    response.delete_cookie(auth.COOKIE_NAME, path="/")
    return response


@bp.get("/api/auth/me")
def me():
    user = auth.current_user()
    if user is None:
        return error_response("Please log in.", 401, "unauthorized")
    return jsonify(user=_user_json(user))


# ---------------------------------------------------------------- push
# Firebase device tokens for the Android apps (app/push.py). Any logged-in
# account, cookie or bearer, but the app must match the role: a customer
# login can only register the customer app, pharmacy/rider only the
# partner app -- a customer phone can never be rung as a shop.
def _push_token(body):
    """A loosely validated FCM token, or None. FCM token shapes change,
    so this only refuses the empty, the absurd and whitespace."""
    token = body.get("token") if isinstance(body, dict) else None
    if not isinstance(token, str):
        return None
    token = token.strip()
    if not 10 <= len(token) <= 4096 or any(c.isspace() for c in token):
        return None
    return token


@bp.post("/api/push/register")
@auth.require_login
def push_register():
    body = request.get_json(silent=True) or {}
    token = _push_token(body)
    if token is None:
        return error_response("A valid device token is required.", 400,
                              "validation_error")
    app_name = body.get("app")
    if app_name not in ("customer", "partner"):
        return error_response('App must be "customer" or "partner".', 400,
                              "validation_error")
    platform = str(body.get("platform") or "android").strip().lower()
    if not platform.replace("-", "").replace("_", "").isalnum() \
            or len(platform) > 20:
        return error_response("Invalid platform.", 400, "validation_error")
    user = auth.current_user()
    expected = "customer" if user["role"] == "customer" else "partner"
    if app_name != expected:
        return error_response("This account does not use that app.", 403,
                              "forbidden")
    # Re-registering a token reassigns it to this user (app/push.py), so
    # a phone that changed hands or switched login rings only its
    # current owner. Logout deliberately leaves tokens in place -- the
    # app re-registers on the next login, which reassigns them then.
    push.register_token(get_db(), user["id"], token, app_name, platform)
    return jsonify(status="registered")


@bp.post("/api/push/unregister")
@auth.require_login
def push_unregister():
    token = _push_token(request.get_json(silent=True) or {})
    if token is None:
        return error_response("A valid device token is required.", 400,
                              "validation_error")
    push.unregister_token(get_db(), auth.current_user()["id"], token)
    return jsonify(status="unregistered")


# ---------------------------------------------------------------- pharmacy
def _my_shop():
    """(shop_row, error_response) for the logged-in pharmacy."""
    shop = auth.pharmacy_for_user(get_db(), auth.current_user()["id"])
    if shop is None:  # login from the old single-pharmacy version
        return None, (error_response("This pharmacy login has no shop details yet. "
                                    "The owner must run: python setup_users.py", 409, "conflict"))
    return shop, None


@bp.get("/api/pharmacy/orders")
@auth.require_role("pharmacy")
def pharmacy_orders():
    """Open proposals for this shop + this shop's own orders. Another
    shop's accepted orders are never included."""
    shop, error = _my_shop()
    if error:
        return error
    db = get_db()
    rows = db.execute(
        """
        SELECT * FROM orders
        WHERE (status = 'SEARCHING'
               AND NOT EXISTS (SELECT 1 FROM order_declines
                               WHERE order_id = orders.id AND pharmacy_id = ?))
           OR (pharmacy_id = ?
               AND (status NOT IN ('DELIVERED', 'DELIVERY_FAILED')
               OR created_at >= ?))
        ORDER BY CASE status WHEN 'SEARCHING' THEN 0 WHEN 'ACCEPTED' THEN 1
                             ELSE 2 END, created_at ASC
        LIMIT 100
        """,
        (shop["id"], shop["id"], iso(utcnow() - timedelta(days=1))),
    ).fetchall()
    return jsonify(alerts_enabled=bool(shop["alerts_enabled"]), orders=[
        serialize_order(db, r,
                        customer="proposal" if r["status"] == "SEARCHING" else "full",
                        prescription="summary" if r["status"] == "SEARCHING" else "full")
        for r in rows])


@bp.post("/api/pharmacy/alerts")
@auth.require_role("pharmacy")
def pharmacy_alerts():
    """Owner On/Off for the ringing alarm. Off silences the in-app alarm
    and the FCM push for THIS shop only; orders still arrive quietly."""
    shop, error = _my_shop()
    if error:
        return error
    body = request.get_json(silent=True) or {}
    if not isinstance(body.get("enabled"), bool):
        return error_response("Please choose alerts on or off.", 400,
                              "validation_error")
    db = get_db()
    db.execute("UPDATE pharmacies SET alerts_enabled = ? WHERE id = ?",
               (1 if body["enabled"] else 0, shop["id"]))
    db.commit()
    return jsonify(alerts_enabled=body["enabled"])


@bp.post("/api/pharmacy/orders/<int:order_id>/<action>")
@auth.require_role("pharmacy")
def pharmacy_action(order_id, action):
    if action not in ("accept", "decline", "cancel"):
        return error_response("Unknown action.", 404, "not_found")
    shop, error = _my_shop()
    if error:
        return error
    db = get_db()
    if get_order(db, order_id) is None:
        return error_response("Order not found.", 404, "not_found")
    if action == "accept":
        if not accept_proposal(db, order_id, shop["id"]):
            return error_response("This order is no longer open - another "
                                 "pharmacy may have accepted it first.", 409, "conflict")
        # A no-prescription order is rider-visible now; a prescription
        # one is not, until the pharmacist verifies it below.
        push.notify_rider_order(db, cfg(), order_id)
        push.notify_customer(db, cfg(), order_id)
        return jsonify(order=serialize_order(db, get_order(db, order_id),
                                             customer="full", prescription="full"))
    if action == "cancel":
        reason = str((request.get_json(silent=True) or {}).get("reason")
                     or "").strip()
        if len(reason) < 3:
            return error_response("Please give a reason for cancelling - "
                                  "the customer is shown it.", 400,
                                  "validation_error")
        status = cancel_by_pharmacy(db, order_id, shop["id"], reason,
                                    cfg().rebroadcast_extra_minutes)
        if status is None:
            return error_response(
                "Your shop cannot cancel this order now - it is not yours, "
                "the rider has already picked it up, or a prescription "
                "check is still owed (verify or reject it instead).",
                409, "conflict")
        if status == "SEARCHING":  # rebroadcast: remaining shops only
            push.notify_new_order(db, cfg(), order_id)
        push.notify_customer(db, cfg(), order_id)
        return jsonify(status=status,
                       order=serialize_order(db, get_order(db, order_id),
                                             customer="full",
                                             prescription="summary"
                                             if status == "SEARCHING" else "full"))
    status = decline_proposal(db, order_id, shop["id"])
    if status is None:
        return error_response("This order is no longer open.", 409, "conflict")
    if status == "UNAVAILABLE":  # the last shop said no; still searching = no push
        push.notify_customer(db, cfg(), order_id)
    return jsonify(status=status)


@bp.post("/api/pharmacy/orders/<int:order_id>/verify-prescription")
@bp.post("/api/pharmacy/orders/<int:order_id>/reject-prescription")
@auth.require_role("pharmacy")
def prescription_decision(order_id):
    shop, error = _my_shop()
    if error:
        return error
    db = get_db()
    if get_order(db, order_id) is None:
        return error_response("Order not found.", 404, "not_found")
    verify = request.path.endswith("verify-prescription")
    reason = str((request.get_json(silent=True) or {}).get("reason") or "")
    if not pharmacist_decision(db, order_id, shop["id"],
                               auth.current_user()["id"], verify, reason):
        return error_response("This order is not waiting for your prescription "
                              "verification.", 409, "conflict")
    if verify:  # only now is a prescription order rider-visible
        push.notify_rider_order(db, cfg(), order_id)
    push.notify_customer(db, cfg(), order_id)
    return jsonify(order=serialize_order(db, get_order(db, order_id),
                                         customer="full", prescription="full"))


@bp.post("/api/pharmacy/orders/<int:order_id>/verification/confirm")
@auth.require_role("pharmacy")
def pharmacy_verification_confirm(order_id):
    """The accepting pharmacy confirms a barcode the catalog does not
    know yet (the mapping is saved), or refuses with a reason."""
    shop, error = _my_shop()
    if error:
        return error
    db = get_db()
    order = get_order(db, order_id)
    if order is None:
        return error_response("Order not found.", 404, "not_found")
    try:
        pharmacy_confirm(db, order, shop["id"],
                         request.get_json(silent=True) or {})
    except VerificationError as exc:
        return _verification_error(exc)
    if verification_state(db, order_id) == "awaiting_customer":
        push.notify_verification(db, cfg(), order_id)
    return jsonify(order=serialize_order(db, get_order(db, order_id),
                                         customer="full", prescription="full"))


@bp.get("/api/pharmacy/orders/<int:order_id>/prescription-image")
@auth.require_role("pharmacy")
def prescription_image(order_id):
    """ONLY the accepting pharmacy, authenticated and audit-logged. Other
    shops, riders and anonymous requests get nothing; there is no public URL."""
    shop, error = _my_shop()
    if error:
        return error
    db = get_db()
    order = get_order(db, order_id)
    rx = db.execute("SELECT * FROM prescriptions WHERE order_id = ?",
                    (order_id,)).fetchone()
    if order is None or rx is None or order["pharmacy_id"] != shop["id"]:
        return error_response("Not found.", 404, "not_found")
    path = cfg().upload_dir / rx["stored_name"]
    if not path.is_file():
        return error_response("Prescription image is no longer stored.", 404, "not_found")
    audit_prescription(db, order_id, shop["id"], auth.current_user()["id"], "viewed")
    db.commit()
    response = send_file(path, mimetype=rx["mime_type"])
    response.headers["Cache-Control"] = "no-store, private"
    return response


# ---------------------------------------------------------------- rider
@bp.get("/api/rider/orders")
@auth.require_role("rider")
def rider_orders():
    """Accepted orders waiting for a rider (pickup shop + drop location,
    no customer phone yet) + this rider's own orders."""
    db, user = get_db(), auth.current_user()
    rows = db.execute(
        """
        SELECT * FROM orders
        WHERE status = 'ACCEPTED'
           OR (rider_id = ? AND (status IN ('RIDER_ASSIGNED', 'PICKED_UP')
               OR (status IN ('DELIVERED', 'CANCELLED', 'DELIVERY_FAILED')
                   AND created_at >= ?)))
        ORDER BY CASE status WHEN 'RIDER_ASSIGNED' THEN 0 WHEN 'PICKED_UP' THEN 0
                             WHEN 'ACCEPTED' THEN 1 ELSE 2 END, created_at ASC
        LIMIT 100
        """,
        (user["id"], iso(utcnow() - timedelta(days=1))),
    ).fetchall()
    return jsonify(orders=[
        serialize_order(db, r, prescription="none",
                        customer="full" if r["rider_id"] == user["id"] else "proposal")
        for r in rows])


@bp.post("/api/rider/orders/<int:order_id>/verification")
@auth.require_role("rider")
def rider_verification(order_id):
    """MediNearby Verification: the assigned rider scans every item at
    the pharmacy. A wrong or expired pack is blocked with nothing saved;
    an unknown barcode goes to the pharmacy, a matched one straight to
    the customer. The rider never sees a prescription here either."""
    db, user = get_db(), auth.current_user()
    order = get_order(db, order_id)
    if order is None:
        return error_response("Order not found.", 404, "not_found")
    try:
        submit_verification(db, cfg(), order, user["id"],
                            request.get_json(silent=True) or {})
    except VerificationError as exc:
        return _verification_error(exc)
    # A matched barcode goes straight to the customer; an unknown one
    # waits for the pharmacy first, and that confirm pushes instead.
    if verification_state(db, order_id) == "awaiting_customer":
        push.notify_verification(db, cfg(), order_id)
    return jsonify(order=serialize_order(db, get_order(db, order_id),
                                         customer="full", prescription="none"))


@bp.post("/api/rider/orders/<int:order_id>/delivery-failed")
@auth.require_role("rider")
def rider_delivery_failed(order_id):
    """Picked up, but the medicine could not be handed over. The reason
    is required, the medicine goes back to the pharmacy, and pay on
    delivery means nothing was charged."""
    db, user = get_db(), auth.current_user()
    if get_order(db, order_id) is None:
        return error_response("Order not found.", 404, "not_found")
    reason = str((request.get_json(silent=True) or {}).get("reason")
                 or "").strip()
    if len(reason) < 3:
        return error_response(
            "Please give a short reason, for example: customer refused, "
            "no answer at the door, or wrong address.", 400,
            "validation_error")
    if not delivery_failed(db, order_id, user["id"], reason):
        return error_response(
            "Only your picked-up order can be marked as a failed "
            "delivery.", 409, "conflict")
    push.notify_customer(db, cfg(), order_id)
    return jsonify(order=serialize_order(db, get_order(db, order_id),
                                         customer="full", prescription="none"))


@bp.post("/api/rider/orders/<int:order_id>/<action>")
@auth.require_role("rider")
def rider_action(order_id, action):
    if action not in (*RIDER_ACTIONS, "drop"):
        return error_response("Unknown action.", 404, "not_found")
    db, user = get_db(), auth.current_user()
    if get_order(db, order_id) is None:
        return error_response("Order not found.", 404, "not_found")
    if action == "drop":
        reason = str((request.get_json(silent=True) or {}).get("reason")
                     or "").strip()
        if not drop_by_rider(db, order_id, user["id"], reason):
            return error_response(
                "Only your assigned order can be given back, and only "
                "before pickup.", 409, "conflict")
        # Rider-visible again -- to every rider except the one who just
        # gave it back.
        push.notify_rider_order(db, cfg(), order_id, exclude_user_id=user["id"])
        push.notify_customer(db, cfg(), order_id)
        return jsonify(status="ACCEPTED")
    expected, new = RIDER_ACTIONS[action]
    order = get_order(db, order_id)
    if (action == "picked-up" and order["status"] == "RIDER_ASSIGNED"
            and order["rider_id"] == user["id"]
            and verification_state(db, order_id)
            not in ("accepted", "timed_out")):
        return error_response(
            "Pickup is blocked for now. Scan every medicine at the "
            "pharmacy; the customer then has 3 minutes to confirm it. "
            "If they do not respond in time, you may pick it up.",
            409, "verification_required")
    if action == "accept":
        done = transition(db, order_id, expected, new, rider_id=user["id"])
    else:  # only the assigned rider may pick up / deliver
        done = transition(db, order_id, expected, new, require_rider=user["id"])
    if not done:
        return error_response("This order is no longer available for that step.", 409, "conflict")
    push.notify_customer(db, cfg(), order_id)  # assigned / picked up / delivered
    return jsonify(order=serialize_order(db, get_order(db, order_id), customer="full", prescription="none"))


@bp.post("/api/rider/orders/<int:order_id>/location")
@auth.require_role("rider")
def rider_location(order_id):
    body = request.get_json(silent=True) or {}
    try:
        lat, lng = valid_coordinates(body.get("lat"), body.get("lng"))
    except ValidationError as exc:
        return error_response(str(exc), 400, "validation_error")
    db, user = get_db(), auth.current_user()
    placeholders = ",".join("?" * len(ACTIVE_RIDER_STATUSES))
    cursor = db.execute(
        f"UPDATE orders SET rider_lat = ?, rider_lng = ?, rider_location_at = ?,"
        f" updated_at = ? WHERE id = ? AND rider_id = ? AND status IN ({placeholders})",
        (lat, lng, iso(), iso(), order_id, user["id"], *ACTIVE_RIDER_STATUSES),
    )
    if cursor.rowcount != 1:
        db.rollback()
        return error_response("Location is only accepted for your active order.", 409, "conflict")
    db.commit()
    return jsonify(status="ok")
