"""Order domain logic: validation, pricing, proposals, state machine.

The model (no shop inventory anywhere):

1. The master catalog holds medicine names and prices, so the server
   prices every order itself. The browser sends product ids and
   quantities only; any client-sent price, fee or total is ignored.
2. A new order is a *proposal* to every linked pharmacy. Nothing checks
   whether a shop has the medicine -- the owner answers that question.
3. "Do not accept" hides the proposal for that shop only. The first
   "Accept" wins, atomically, and means the medicine is available at
   that shop at the catalog price. The pharmacy never enters a price.
4. A no-prescription order goes straight to the riders on acceptance.
   A prescription order first passes the strict scanner gate
   (app/scanner.py), then ONLY the accepting pharmacist sees the image and
   must verify it before riders see the order; a pharmacist rejection ends
   the order and is never rebroadcast. Riders never see a prescription.
5. If every linked pharmacy declines, the order ends as UNAVAILABLE
   instead of leaving the customer waiting forever.

Delivery pricing, always applied here on the server: Rs. 20 normally,
FREE when the medicine subtotal is Rs. 200 or more, and FREE on a
customer's first order. "First" is judged by the logged-in account (and
its account mobile, so an order placed before accounts existed still
counts) - never by a phone number typed at checkout, which the server
ignores. An earlier order that ended UNAVAILABLE or
PRESCRIPTION_REJECTED does not count: a customer must not lose free
delivery because no pharmacy had the medicine. Neither does
DELIVERY_FAILED: payment is on delivery, nothing was handed over or
charged and the medicine went back to the pharmacy, so there was no
first delivery to be free. (The honest trade-off: a customer who keeps
refusing deliveries keeps the offer too -- worth a manual look if it
ever happens in the pilot, not a rule that punishes a genuine missed
delivery.)
"""

from __future__ import annotations

import re
import secrets
import sqlite3
import string
from datetime import date

from .utils import iso, new_token, token_hash, utcnow
from .verification import reset_verification, verification_for

# action -> (status the order must be in, status it moves to)
RIDER_ACTIONS = {
    "accept": ("ACCEPTED", "RIDER_ASSIGNED"),
    "picked-up": ("RIDER_ASSIGNED", "PICKED_UP"),
    "delivered": ("PICKED_UP", "DELIVERED"),
}
ACTIVE_RIDER_STATUSES = ("RIDER_ASSIGNED", "PICKED_UP")

PHONE_RE = re.compile(r"^(?:\+91[\s-]?|0)?([6-9]\d{9})$")


class ValidationError(ValueError):
    pass


class NoPharmaciesError(RuntimeError):
    """No shop is linked yet, so an order proposal would go nowhere."""


def _text(value, field: str, minimum: int, maximum: int) -> str:
    if not isinstance(value, str) or not minimum <= len(value.strip()) <= maximum:
        raise ValidationError(f"{field} must be {minimum}-{maximum} characters.")
    return value.strip()


def normalize_phone(value) -> str:
    """One canonical form (+91XXXXXXXXXX) so 098..., +91 98... and 98...
    are all recognised as the same customer."""
    match = PHONE_RE.match(re.sub(r"[\s-]", "", str(value or "")))
    if not match:
        raise ValidationError("Enter a valid 10-digit Indian mobile number.")
    return "+91" + match.group(1)


def optional_coordinates(lat, lng):
    """A delivery pin is optional: a complete address is enough, and no
    fake default pin is ever saved. Half a pin is still an error."""
    if lat in (None, "") and lng in (None, ""):
        return None, None
    return valid_coordinates(lat, lng)


def valid_coordinates(lat, lng) -> tuple[float, float]:
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        raise ValidationError("A valid map location is required.") from None
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
        raise ValidationError("A valid map location is required.")
    return lat, lng


def _priced_items(db: sqlite3.Connection, raw_items):
    """Validate cart items and price them from the catalog.

    Returns (products, quantities, subtotal_paise). Only ids and
    quantities are read from the client -- never a price.
    """
    if not isinstance(raw_items, list) or not raw_items:
        raise ValidationError("Add at least one item to the order.")
    quantities: dict[int, int] = {}
    for item in raw_items:
        if not isinstance(item, dict):
            raise ValidationError("Invalid item in order.")
        product_id, quantity = item.get("product_id"), item.get("quantity")
        if not isinstance(product_id, int) or isinstance(product_id, bool) \
                or not isinstance(quantity, int) or isinstance(quantity, bool) \
                or not 1 <= quantity <= 20:
            raise ValidationError("Each quantity must be between 1 and 20.")
        quantities[product_id] = quantities.get(product_id, 0) + quantity
        if quantities[product_id] > 20:
            raise ValidationError("Each quantity must be between 1 and 20.")
    placeholders = ",".join("?" * len(quantities))
    products = db.execute(
        f"SELECT * FROM products WHERE active = 1 AND id IN ({placeholders})",
        tuple(quantities),
    ).fetchall()
    if len(products) != len(quantities):
        raise ValidationError("One of the selected items is no longer in the catalog.")
    blocked = [p for p in products if p["blocked"]]
    if blocked:  # controlled items are in the library, never orderable
        raise ValidationError(
            f"{blocked[0]['name']} is not available for delivery on MediNearby.")
    subtotal = sum(p["price_paise"] * quantities[p["id"]] for p in products)
    return products, quantities, subtotal


def delivery_pricing(db: sqlite3.Connection, config, subtotal_paise: int,
                     phone: str | None, customer_id: int | None = None) -> dict:
    """Apply the delivery rules for the logged-in account. ``phone`` is the
    account's normalised mobile, taken from the session by the route -
    never from the request body, so editing checkout cannot manufacture
    another first order."""
    reasons = []
    if phone is not None or customer_id is not None:
        earlier = db.execute(
            "SELECT 1 FROM orders WHERE (customer_id = ? OR customer_phone = ?)"
            " AND status NOT IN ('UNAVAILABLE', 'PRESCRIPTION_REJECTED',"
            " 'TIMED_OUT', 'CANCELLED', 'DELIVERY_FAILED') LIMIT 1",
            (customer_id, phone),
        ).fetchone()
        if earlier is None:
            reasons.append("FIRST_ORDER")
    if subtotal_paise >= config.free_delivery_threshold_paise:
        reasons.append("ORDER_VALUE")
    fee = 0 if reasons else config.delivery_fee_paise
    return {
        "subtotal_paise": subtotal_paise,
        "delivery_fee_paise": fee,
        "total_paise": subtotal_paise + fee,
        "free_delivery_reasons": reasons,
    }


def quote(db: sqlite3.Connection, config, payload: dict,
          customer_id: int | None = None, phone: str | None = None) -> dict:
    """Checkout price preview for a cart, priced for the logged-in
    account. Any phone in the payload is ignored on purpose."""
    if not isinstance(payload, dict):
        raise ValidationError("Invalid request.")
    products, _, subtotal = _priced_items(db, payload.get("items"))
    pricing = delivery_pricing(db, config, subtotal, phone, customer_id)
    pricing["prescription_required"] = any(p["prescription_required"] for p in products)
    return pricing


def cart_products(db: sqlite3.Connection, payload: dict):
    """Validated catalog rows for a cart (used by the prescription gate)."""
    if not isinstance(payload, dict):
        raise ValidationError("Invalid order.")
    return _priced_items(db, payload.get("items"))[0]


def scheduled_from(payload: dict):
    """Optional scheduled-repeat request: (every_days, next_date) or Nones.

    A reminder/request only -- nothing is auto-dispensed. Each repeat needs
    a valid prescription (or a repeat instruction the doctor wrote, Rule 65)
    and a pharmacist check.
    """
    raw = payload.get("scheduled") or {}
    if not isinstance(raw, dict) or not raw:
        return None, None
    days, next_date = raw.get("repeat_every_days"), raw.get("next_date")
    if days in ("", None):
        days = None
    if days is not None and (not isinstance(days, int) or isinstance(days, bool)
                             or not 1 <= days <= 365):
        raise ValidationError("Scheduled repeat must be every 1-365 days.")
    if next_date in ("", None):
        next_date = None
    if next_date is not None:
        try:
            parsed = date.fromisoformat(str(next_date))
        except ValueError:
            raise ValidationError("Scheduled next date must be YYYY-MM-DD.") from None
        if parsed < date.today():
            raise ValidationError("Scheduled next date cannot be in the past.")
        next_date = parsed.isoformat()
    if days is None and next_date is None:
        return None, None
    return days, next_date


def linked_pharmacy_count(db: sqlite3.Connection) -> int:
    return db.execute("SELECT COUNT(*) AS n FROM pharmacies").fetchone()["n"]


PAY_ON_DELIVERY = {"payment_method": "pay_on_delivery",
                   "payment_status": "pay_on_delivery",
                   "demo_payment_reference": None}
DEMO_PAYMENT_LABEL = "Demo payment - no real money will be charged"


def validate_order(db: sqlite3.Connection, payload: dict, prescription=None,
                   account=None) -> dict:
    """Validate a WHOLE order without storing or broadcasting anything.

    create_order uses this, and so does the demo-payment checkout
    (app/demo_payment.py), which must reject a bad address, cart or
    scheduled request before it ever shows a demo QR."""
    if not isinstance(payload, dict):
        raise ValidationError("Invalid order.")
    customer = payload.get("customer") or {}
    # Identity comes from the session: the account mobile is the order's
    # mobile whatever checkout sent, and the order is tied to the account.
    name = _text(customer.get("name")
                 or (account["display_name"] if account is not None else None),
                 "Name", 2, 80)
    address = _text(customer.get("address"), "Address", 8, 300)
    notes = _text(customer.get("notes") or "", "Notes", 0, 300)
    phone = (account["mobile"] if account is not None
             else normalize_phone(customer.get("phone")))
    lat, lng = optional_coordinates(customer.get("lat"), customer.get("lng"))
    products, quantities, subtotal = _priced_items(db, payload.get("items"))
    requires_rx = any(p["prescription_required"] for p in products)
    if requires_rx and prescription is None:
        raise ValidationError("A prescription photo is required for this order.")
    repeat_days, next_date = scheduled_from(payload)
    return {"name": name, "address": address, "notes": notes, "phone": phone,
            "lat": lat, "lng": lng, "products": products,
            "quantities": quantities, "subtotal": subtotal,
            "requires_rx": requires_rx, "repeat_days": repeat_days,
            "next_date": next_date}


def ensure_pharmacies_linked(db: sqlite3.Connection) -> None:
    if linked_pharmacy_count(db) == 0:
        raise NoPharmaciesError(
            "No pharmacy is linked to MediNearby yet, so orders cannot "
            "be placed. Please try again later.")


def create_order(db: sqlite3.Connection, config, payload: dict, prescription=None,
                 account=None, payment: dict | None = None,
                 _transaction_open: bool = False):
    """Validate and store an order proposal. Returns (order_row, token).

    ``payment`` is server-set only (pay on delivery by default, or a
    completed DEMO payment from app/demo_payment.py) -- never read from
    the request body here. ``_transaction_open`` lets the demo-payment
    claim and this insert be one atomic BEGIN IMMEDIATE transaction; the
    caller then commits or rolls back."""
    v = validate_order(db, payload, prescription, account)
    name, address, notes, phone = v["name"], v["address"], v["notes"], v["phone"]
    lat, lng, products, quantities = v["lat"], v["lng"], v["products"], v["quantities"]
    subtotal, requires_rx = v["subtotal"], v["requires_rx"]
    repeat_days, next_date = v["repeat_days"], v["next_date"]
    payment = {**PAY_ON_DELIVERY, **(payment or {})}
    if payment["payment_method"] not in ("pay_on_delivery", "demo_upi_qr") \
            or payment["payment_status"] not in ("pay_on_delivery", "demo_paid"):
        raise ValidationError("Invalid payment method.")

    # BEGIN IMMEDIATE serialises order creation, so two orders placed at
    # the same moment from the same number cannot both claim the
    # first-order free delivery.
    if not _transaction_open:
        db.execute("BEGIN IMMEDIATE")
    try:
        ensure_pharmacies_linked(db)
        pricing = delivery_pricing(db, config, subtotal, phone,
                                   account["id"] if account is not None else None)
        free_reason = pricing["free_delivery_reasons"][0] \
            if pricing["free_delivery_reasons"] else None
        token = new_token()
        now = iso()
        alphabet = string.ascii_uppercase + string.digits
        cursor = None
        for _ in range(10):  # retry only on the astronomically unlikely code clash
            code = "MN-" + "".join(secrets.choice(alphabet) for _ in range(6))
            try:
                cursor = db.execute(
                    """
                    INSERT INTO orders (public_code, tracking_token_hash, customer_name,
                        customer_phone, customer_address, customer_notes, customer_lat,
                        customer_lng, status, subtotal_paise, delivery_fee_paise,
                        delivery_free_reason, total_paise, created_at, updated_at,
                        requires_prescription, scheduled_repeat_days,
                        scheduled_next_date, customer_id, payment_method,
                        payment_status, demo_payment_reference)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'SEARCHING', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (code, token_hash(token), name, phone, address, notes, lat, lng,
                     subtotal, pricing["delivery_fee_paise"], free_reason,
                     pricing["total_paise"], now, now, 1 if requires_rx else 0,
                     repeat_days, next_date,
                     account["id"] if account is not None else None,
                     payment["payment_method"], payment["payment_status"],
                     payment["demo_payment_reference"]),
                )
                break
            except sqlite3.IntegrityError:
                cursor = None  # statement rolled back; transaction still open
        if cursor is None:  # pragma: no cover
            raise ValidationError("Could not create the order. Please try again.")
        order_id = cursor.lastrowid
        db.executemany(
            "INSERT INTO order_items (order_id, product_id, name_snapshot,"
            " unit_price_paise, quantity, prescription_required, sku_snapshot)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(order_id, p["id"], p["name"], p["price_paise"], quantities[p["id"]],
              p["prescription_required"], p["sku"]) for p in products],
        )
        if prescription is not None:
            import json as _json
            db.execute(
                "INSERT INTO prescriptions (order_id, stored_name, mime_type,"
                " sha256, dhash, patient_name, verdict, risk_score, signals_json,"
                " ai_enabled, extraction_json, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (order_id, prescription["stored_name"], prescription["mime_type"],
                 prescription["sha256"], prescription["dhash"],
                 prescription["patient_name"], prescription["verdict"],
                 prescription["score"], _json.dumps(prescription["signals"]),
                 1 if prescription["ai_enabled"] else 0,
                 _json.dumps(prescription["extraction"])
                 if prescription["extraction"] else None, now))
        detail = (f"Demo payment completed ({payment['demo_payment_reference']}). "
                  f"{DEMO_PAYMENT_LABEL}."
                  if payment["payment_status"] == "demo_paid" else "")
        db.execute("INSERT INTO order_events (order_id, status, created_at, detail)"
                   " VALUES (?, 'SEARCHING', ?, ?)", (order_id, now, detail))
        if not _transaction_open:
            db.execute("COMMIT")
    except Exception:
        if not _transaction_open and db.in_transaction:
            db.execute("ROLLBACK")
        raise
    return get_order(db, order_id), token


def get_order(db: sqlite3.Connection, order_id: int):
    return db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()


def _record_event(db: sqlite3.Connection, order_id: int, status: str,
                  detail: str = "") -> None:
    db.execute("INSERT INTO order_events (order_id, status, created_at, detail)"
               " VALUES (?, ?, ?, ?)", (order_id, status, iso(), detail[:500]))


def accept_proposal(db: sqlite3.Connection, order_id: int, pharmacy_id: int) -> bool:
    """First accept wins. One conditional UPDATE, so two pharmacies
    tapping Accept at the same moment can never both get the order, a
    shop that already declined cannot take it back, and a late accept
    simply fails (the route turns that into a clean 409)."""
    cursor = db.execute(
        """
        UPDATE orders SET status = CASE WHEN requires_prescription = 1
                                        THEN 'VERIFYING_PRESCRIPTION'
                                        ELSE 'ACCEPTED' END,
               pharmacy_id = ?, updated_at = ?,
               rebroadcast_at = NULL, rebroadcast_extra_minutes = 0
        WHERE id = ? AND status = 'SEARCHING'
          AND NOT EXISTS (SELECT 1 FROM order_declines
                          WHERE order_id = orders.id AND pharmacy_id = ?)
        """,
        (pharmacy_id, iso(), order_id, pharmacy_id),
    )
    if cursor.rowcount != 1:
        db.rollback()
        return False
    _record_event(db, order_id, get_order(db, order_id)["status"])
    db.commit()
    return True


def audit_prescription(db, order_id, pharmacy_id, user_id, action, detail=""):
    db.execute("INSERT INTO prescription_audit (order_id, pharmacy_id, user_id,"
               " action, detail, created_at) VALUES (?, ?, ?, ?, ?, ?)",
               (order_id, pharmacy_id, user_id, action, detail, iso()))


def pharmacist_decision(db, order_id, pharmacy_id, user_id, verify: bool,
                        reason: str = "") -> bool:
    """The accepting pharmacist verifies (order -> riders) or rejects the
    prescription (order ends as PRESCRIPTION_REJECTED, never rebroadcast)."""
    new = "ACCEPTED" if verify else "PRESCRIPTION_REJECTED"
    cursor = db.execute(
        "UPDATE orders SET status = ?, prescription_reject_reason = ?,"
        " updated_at = ? WHERE id = ? AND pharmacy_id = ?"
        " AND status = 'VERIFYING_PRESCRIPTION'",
        (new, "" if verify else reason[:300], iso(), order_id, pharmacy_id))
    if cursor.rowcount != 1:
        db.rollback()
        return False
    if verify:
        db.execute("UPDATE prescriptions SET verified_by = ?, verified_at = ?"
                   " WHERE order_id = ?", (user_id, iso(), order_id))
    audit_prescription(db, order_id, pharmacy_id, user_id,
                       "verified" if verify else "rejected", reason[:300])
    _record_event(db, order_id, new)
    db.commit()
    return True


def decline_proposal(db: sqlite3.Connection, order_id: int, pharmacy_id: int) -> str | None:
    """Hide the proposal for this shop only.

    Returns the order's status afterwards ("SEARCHING", or "UNAVAILABLE"
    when this was the last linked pharmacy to decline), or None when the
    proposal is no longer open. Serialised with BEGIN IMMEDIATE so the
    all-declined check cannot race another shop's accept or decline.
    """
    db.execute("BEGIN IMMEDIATE")
    try:
        order = get_order(db, order_id)
        if order is None or order["status"] != "SEARCHING":
            db.execute("ROLLBACK")
            return None
        db.execute(
            "INSERT OR IGNORE INTO order_declines (order_id, pharmacy_id, created_at)"
            " VALUES (?, ?, ?)",
            (order_id, pharmacy_id, iso()),
        )
        declines = db.execute(
            "SELECT COUNT(*) AS n FROM order_declines WHERE order_id = ?",
            (order_id,),
        ).fetchone()["n"]
        status = "SEARCHING"
        if declines >= linked_pharmacy_count(db) > 0:
            db.execute(
                "UPDATE orders SET status = 'UNAVAILABLE', updated_at = ?"
                " WHERE id = ? AND status = 'SEARCHING'",
                (iso(), order_id),
            )
            _record_event(db, order_id, "UNAVAILABLE")
            status = "UNAVAILABLE"
        db.execute("COMMIT")
        return status
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def transition(db: sqlite3.Connection, order_id: int, expected: str, new: str,
               rider_id: int | None = None, require_rider: int | None = None) -> bool:
    """Move an order only if it is still in ``expected``. True on success."""
    sql = "UPDATE orders SET status = ?, updated_at = ?"
    params: list = [new, iso()]
    if rider_id is not None:
        sql += ", rider_id = ?"
        params.append(rider_id)
    sql += " WHERE id = ? AND status = ?"
    params += [order_id, expected]
    if require_rider is not None:
        sql += " AND rider_id = ?"
        params.append(require_rider)
    cursor = db.execute(sql, params)
    if cursor.rowcount != 1:
        db.rollback()
        return False
    _record_event(db, order_id, new)
    db.commit()
    return True


# ------------------------------------------------------------- scenarios
# Delay, cancellation, timeout and every other way an order can go.
# Delay is computed here from the real stored timestamps on every read -
# never stored as a flag someone could set, and never turned into an
# invented new arrival time. The order stays alive while delayed.

ACTIVE_STATUSES = ("SEARCHING", "VERIFYING_PRESCRIPTION", "ACCEPTED",
                   "RIDER_ASSIGNED", "PICKED_UP")
CUSTOMER_CANCELLABLE = ("SEARCHING", "VERIFYING_PRESCRIPTION", "ACCEPTED",
                        "RIDER_ASSIGNED")  # anything before pickup
PHARMACY_CANCELLABLE = ("ACCEPTED", "RIDER_ASSIGNED")
# Not VERIFYING_PRESCRIPTION: a pharmacist who has seen the prescription
# must verify or reject it - "cancel" must never become a way to pass a
# doubtful prescription to another shop.

_STAGE = {  # status -> (config threshold field, what is taking long)
    "SEARCHING": ("search_delay_minutes", "finding a pharmacy with your medicine"),
    "VERIFYING_PRESCRIPTION": ("prescription_check_delay_minutes",
                               "the pharmacist's prescription check"),
    "ACCEPTED": ("rider_search_delay_minutes", "finding a rider"),
    "RIDER_ASSIGNED": ("rider_pickup_delay_minutes", "the rider reaching the pharmacy"),
    "PICKED_UP": ("rider_delivery_delay_minutes", "the rider reaching you"),
}


def _parse(value):
    from datetime import datetime, timezone
    try:
        moment = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _minutes_between(start, end) -> int:
    return max(0, int((end - start).total_seconds() // 60))


def _events(db, order_id):
    return db.execute(
        "SELECT status, created_at, detail FROM order_events"
        " WHERE order_id = ? ORDER BY id", (order_id,)).fetchall()


def _stage_started(order, events):
    """When the order entered its current status, from the event log
    (updated_at moves on GPS pings, so it cannot be used for this)."""
    for event in reversed(events):
        if event["status"] == order["status"]:
            return _parse(event["created_at"])
    return _parse(order["created_at"])


def apply_timeouts(db: sqlite3.Connection, config) -> list[int]:
    """End SEARCHING orders no pharmacy accepted in the search window.

    Lazy evaluation: called before API reads/actions, so PythonAnywhere
    needs no cron and a late Accept can never revive a timed-out order.
    The window runs from the latest SEARCHING event, so an order
    rebroadcast after a pharmacy cancellation gets a fresh window.
    TIMED_OUT (nobody answered) stays distinct from UNAVAILABLE (every
    shop answered "do not accept"). Returns the ids this call actually
    ended, so the caller can push one customer update per real
    transition -- never one per read."""
    from datetime import timedelta
    now = utcnow()
    ended = []
    for order in db.execute(
            "SELECT * FROM orders WHERE status = 'SEARCHING'").fetchall():
        started = _stage_started(order, _events(db, order["id"]))
        if started is None or now - started < timedelta(
                minutes=config.search_timeout_minutes):
            continue
        cursor = db.execute(
            "UPDATE orders SET status = 'TIMED_OUT', updated_at = ?"
            " WHERE id = ? AND status = 'SEARCHING'", (iso(now), order["id"]))
        if cursor.rowcount == 1:
            _record_event(db, order["id"], "TIMED_OUT",
                          f"No pharmacy accepted within "
                          f"{config.search_timeout_minutes} minutes.")
            ended.append(order["id"])
    if ended:
        db.commit()
    return ended


def cancel_by_customer(db, order_id, customer_id, reason="") -> bool:
    """Customer cancellation, any time before pickup, own order only."""
    placeholders = ",".join("?" * len(CUSTOMER_CANCELLABLE))
    cursor = db.execute(
        f"UPDATE orders SET status = 'CANCELLED', cancelled_by = 'customer',"
        f" cancel_reason = ?, cancelled_at = ?, updated_at = ?"
        f" WHERE id = ? AND customer_id = ? AND status IN ({placeholders})",
        (reason[:300], iso(), iso(), order_id, customer_id,
         *CUSTOMER_CANCELLABLE))
    if cursor.rowcount != 1:
        db.rollback()
        return False
    _record_event(db, order_id, "CANCELLED",
                  "Cancelled by the customer."
                  + (f" Reason: {reason[:300]}" if reason else ""))
    db.commit()
    return True


def last_moment_message(extra_minutes: int) -> str:
    """What the customer is told, in plain English, for the whole
    re-search after a shop lets an order go at the last moment."""
    return ("This shop could not give your medicine at the last moment. "
            "We are getting it from another nearby shop - about "
            f"{extra_minutes} more minutes.")


def cancel_by_pharmacy(db, order_id, pharmacy_id, reason,
                       extra_minutes: int = 10) -> str | None:
    """The accepting shop cancels before pickup (reason required).

    If another linked pharmacy has not already declined, the order is
    rebroadcast to those shops only - the cancelling shop is recorded as
    declined, any rider is released, and a verified prescription must be
    verified again by whichever shop accepts next. The customer sees
    "pharmacy changed, finding another". If no shop is left, the order
    ends CANCELLED by the pharmacy, with the reason. While the order is
    being re-searched the customer keeps seeing the last-moment message
    and a revised estimate that includes ``extra_minutes`` (a disclosed
    estimate); the original delivery promise is never moved. Any
    MediNearby Verification is forgotten -- the next rider scans what
    the next shop actually gives. Returns the new status, or None when
    this shop may not cancel this order."""
    db.execute("BEGIN IMMEDIATE")
    try:
        order = get_order(db, order_id)
        if (order is None or order["pharmacy_id"] != pharmacy_id
                or order["status"] not in PHARMACY_CANCELLABLE):
            db.execute("ROLLBACK")
            return None
        shop = db.execute("SELECT shop_name FROM pharmacies WHERE id = ?",
                          (pharmacy_id,)).fetchone()
        name = shop["shop_name"] if shop else "The pharmacy"
        db.execute(
            "INSERT OR IGNORE INTO order_declines (order_id, pharmacy_id, created_at)"
            " VALUES (?, ?, ?)", (order_id, pharmacy_id, iso()))
        remaining = db.execute(
            "SELECT COUNT(*) AS n FROM pharmacies WHERE id NOT IN"
            " (SELECT pharmacy_id FROM order_declines WHERE order_id = ?)",
            (order_id,)).fetchone()["n"]
        if remaining:
            db.execute(
                "UPDATE orders SET status = 'SEARCHING', pharmacy_id = NULL,"
                " rider_id = NULL, rider_lat = NULL, rider_lng = NULL,"
                " rider_location_at = NULL, rebroadcast_at = ?,"
                " rebroadcast_extra_minutes = ?, updated_at = ? WHERE id = ?",
                (iso(), int(extra_minutes), iso(), order_id))
            reset_verification(db, order_id)
            # A new shop must do its own prescription check.
            db.execute("UPDATE prescriptions SET verified_by = NULL,"
                       " verified_at = NULL WHERE order_id = ?", (order_id,))
            _record_event(db, order_id, "PHARMACY_CHANGED",
                          f"{name} could not complete this order"
                          f" ({reason[:300]}). "
                          + last_moment_message(int(extra_minutes))
                          + " The extra time is an estimate.")
            _record_event(db, order_id, "SEARCHING",
                          "Sent again to the other linked pharmacies.")
            status = "SEARCHING"
        else:
            db.execute(
                "UPDATE orders SET status = 'CANCELLED',"
                " cancelled_by = 'pharmacy', cancel_reason = ?,"
                " cancelled_at = ?, updated_at = ? WHERE id = ?",
                (reason[:300], iso(), iso(), order_id))
            _record_event(db, order_id, "CANCELLED",
                          f"Cancelled by {name}. Reason: {reason[:300]}")
            status = "CANCELLED"
        db.execute("COMMIT")
        return status
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def drop_by_rider(db, order_id, rider_id, reason="") -> bool:
    """Assigned rider gives the order back before pickup: it returns to
    finding a rider, the customer sees the rider changed."""
    cursor = db.execute(
        "UPDATE orders SET status = 'ACCEPTED', rider_id = NULL,"
        " rider_lat = NULL, rider_lng = NULL, rider_location_at = NULL,"
        " updated_at = ? WHERE id = ? AND rider_id = ?"
        " AND status = 'RIDER_ASSIGNED'", (iso(), order_id, rider_id))
    if cursor.rowcount != 1:
        db.rollback()
        return False
    reset_verification(db, order_id)  # the next rider scans afresh
    _record_event(db, order_id, "RIDER_CHANGED",
                  "The rider could not continue"
                  + (f" ({reason[:300]})" if reason else "")
                  + ". Finding another rider.")
    _record_event(db, order_id, "ACCEPTED", "Waiting for a rider again.")
    db.commit()
    return True


def delivery_failed(db, order_id, rider_id, reason) -> bool:
    """The rider reached the customer but could not hand the medicine
    over (refused, no answer, wrong address...). Reason required. The
    medicine goes back to the pharmacy and, payment being on delivery,
    nothing is charged; the countdown simply stops."""
    cursor = db.execute(
        "UPDATE orders SET status = 'DELIVERY_FAILED',"
        " delivery_failed_reason = ?, delivery_failed_at = ?,"
        " updated_at = ? WHERE id = ? AND rider_id = ?"
        " AND status = 'PICKED_UP'",
        (reason[:300], iso(), iso(), order_id, rider_id))
    if cursor.rowcount != 1:
        db.rollback()
        return False
    _record_event(db, order_id, "DELIVERY_FAILED",
                  f"Delivery could not be completed ({reason[:300]}). "
                  "The medicine will be returned to the pharmacy and "
                  "nothing is charged.")
    db.commit()
    return True


_VERIFICATION_ACTIVITY = {
    "awaiting_pharmacy": "MediNearby Verification: your rider has scanned "
                         "your medicine at the pharmacy, and the pharmacy "
                         "is confirming the barcode.",
    "awaiting_customer": "MediNearby Verification is ready for your "
                         "review. Please check the medicine, batch and "
                         "expiry, then accept or reject it.",
    "rejected": "MediNearby Verification was not accepted. Your rider "
                "will replace or re-scan the medicine at the pharmacy.",
    "accepted": "MediNearby Verification accepted. Your rider can now "
                "pick up your medicine.",
    "timed_out": "MediNearby Verification: you did not respond within "
                 "3 minutes, so your rider may leave the pharmacy for "
                 "delivery. This was not recorded as your acceptance.",
}

_ACTIVITY = {
    "SEARCHING": "Your order is with the linked pharmacies - waiting for one to accept it.",
    "VERIFYING_PRESCRIPTION": "The pharmacist is checking your prescription.",
    "ACCEPTED": "The pharmacy is keeping your medicine ready - finding a rider.",
    "RIDER_ASSIGNED": "Your rider is on the way to the pharmacy.",
    "PICKED_UP": "Your rider has your medicine and is coming to you.",
}


def _distance_minutes(lat1, lng1, lat2, lng2) -> int:
    """Rough town riding time: straight-line distance at 20 km/h + buffer.
    An estimate input only, never presented as an exact arrival."""
    import math
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = (math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2)
         * math.sin(math.radians(lng2 - lng1) / 2) ** 2)
    km = 12742 * math.asin(min(1, math.sqrt(h)))
    return max(8, math.ceil(km / 20 * 60) + 5)


def _revised_estimate(order, shop, stage_minutes, gps_fresh) -> dict:
    """Honest remaining-time estimate for a delayed order.

    Typical minutes for the stages still left (the delivery leg uses the
    shop-to-customer distance, and a fresh rider GPS pin when there is
    one), minus the real time already spent in this stage - so it ticks
    down minute by minute and is recomputed from scratch when the stage
    changes. If a stage outlasts its estimate the estimate is NOT left
    sitting at zero and NOT silently reset: it is extended in plain
    5-minute steps and labelled as taking longer than expected."""
    status = order["status"]
    delivery_leg = 15
    if shop and order["customer_lat"] is not None:
        delivery_leg = _distance_minutes(
            shop["lat"], shop["lng"], order["customer_lat"], order["customer_lng"])
    pickup_leg = 10
    if gps_fresh and status == "PICKED_UP" and order["customer_lat"] is not None:
        delivery_leg = max(12, _distance_minutes(
            order["rider_lat"], order["rider_lng"],
            order["customer_lat"], order["customer_lng"]))
    if gps_fresh and status == "RIDER_ASSIGNED" and shop:
        pickup_leg = max(8, _distance_minutes(
            order["rider_lat"], order["rider_lng"], shop["lat"], shop["lng"]))
    current, later = {
        "SEARCHING": (3, (5 if order["requires_prescription"] else 0)
                      + 5 + pickup_leg + delivery_leg),
        "VERIFYING_PRESCRIPTION": (5, 5 + pickup_leg + delivery_leg),
        "ACCEPTED": (5, pickup_leg + delivery_leg),
        "RIDER_ASSIGNED": (pickup_leg, delivery_leg),
        "PICKED_UP": (delivery_leg, 0),
    }[status]
    extended = stage_minutes >= current
    if extended:  # this stage alone rolls in disclosed 5-minute steps
        stage_left = current + 5 * ((stage_minutes - current) // 5 + 1) - stage_minutes
    else:
        stage_left = current - stage_minutes
    remaining = max(1, stage_left + later)
    return {
        "remaining_minutes": remaining,
        "extended": extended,
        "basis": "typical time for the stages still left"
                 + (", shop/rider distance included" if shop and order["customer_lat"] is not None else ", address only - no map pin" if order["customer_lat"] is None else ""),
        "message": (f"Revised estimate: about {remaining} more min. "
                    + ("This is taking longer than expected, so the "
                       "estimate has been updated - it is an estimate, "
                       "not a promise." if extended else
                       "An estimate from the current stage, not a promise.")),
    }


def scenario(order, events, config, shop=None, verification=None,
             verification_since=None) -> dict:
    """Everything the screens need to show this order honestly: delay,
    outcome, delivery time, stale GPS and which buttons are allowed.
    All computed from stored timestamps; no new arrival time is invented."""
    now = utcnow()
    created = _parse(order["created_at"]) or now
    status = order["status"]
    keys = order.keys() if hasattr(order, "keys") else ()
    demo_paid = "payment_status" in keys and order["payment_status"] == "demo_paid"
    demo_reference = order["demo_payment_reference"] \
        if "demo_payment_reference" in keys else None
    data = {
        "delayed": False, "delay": None, "outcome": None,
        "delivery": None, "gps_stale": False, "gps_age_minutes": None,
        "customer_can_cancel": status in CUSTOMER_CANCELLABLE,
        "pharmacy_can_cancel": status in PHARMACY_CANCELLABLE,
        "rider_can_drop": status == "RIDER_ASSIGNED",
        "payment_note": (
            "Demo payment completed (no real money) - "
            f"{DEMO_PAYMENT_LABEL}."
            + (f" Reference {demo_reference}." if demo_reference else "")
            if demo_paid else
            "Pay on delivery - nothing is charged online."),
        "promise_minutes": config.delivery_estimate_minutes,
        "age_minutes": _minutes_between(created, now),
        # The countdown's source of truth is the SERVER: promise moment,
        # server clock and remaining seconds (negative once late). The
        # browser only ticks smoothly between polls - changing a phone
        # clock can never make an order look on time.
        "server_now": iso(now),
        "promise_at": None, "remaining_seconds": None,
        "estimate": None, "activity": None,
    }
    if status in ACTIVE_STATUSES:
        from datetime import timedelta
        promise = created + timedelta(minutes=config.delivery_estimate_minutes)
        data["promise_at"] = iso(promise)
        data["remaining_seconds"] = int((promise - now).total_seconds())
    if status in ACTIVE_STATUSES:
        field, what = _STAGE[status]
        threshold = getattr(config, field)
        started = _stage_started(order, events) or created
        stage_minutes = _minutes_between(started, now)
        overall = data["age_minutes"] - config.delivery_estimate_minutes
        stage_delayed = stage_minutes >= threshold
        # MediNearby Verification waiting is its own honest delay: the
        # rider is at the shop, and either the pharmacy or the customer
        # has not answered yet.
        verification_wait, verification_delayed = None, False
        state = (verification or {}).get("state")
        if status == "RIDER_ASSIGNED" and state in (
                "awaiting_pharmacy", "awaiting_customer", "rejected"):
            since = _parse(verification_since) if verification_since else None
            if since is not None:
                verification_wait = _minutes_between(since, now)
                verification_delayed = (verification_wait
                                        >= config.verification_delay_minutes)
            if verification_delayed:
                what = {"awaiting_pharmacy":
                        "MediNearby Verification - the pharmacy confirming "
                        "the scanned barcode",
                        "awaiting_customer":
                        "MediNearby Verification - waiting for your review "
                        "of the scanned medicine",
                        "rejected":
                        "MediNearby Verification - the rider replacing or "
                        "re-scanning the medicine"}[state]
        if overall > 0 or stage_delayed or verification_delayed:
            data["delayed"] = True
            data["delay"] = {
                "past_promise": overall > 0,
                "delayed_by_minutes": max(0, overall),
                "stage": status, "stage_minutes": stage_minutes,
                "stage_threshold_minutes": threshold,
                "verification_state": state if verification_delayed else None,
                "verification_wait_minutes": verification_wait,
                "message": (
                    f"Delayed by {overall} min - this order has passed the "
                    f"{config.delivery_estimate_minutes}-minute time. Sorry "
                    f"for the wait: {what} is taking longer than usual. The "
                    "order is still active."
                    if overall > 0 else
                    f"Taking longer than usual - {what} has taken "
                    f"{verification_wait if verification_delayed else stage_minutes} "
                    "min so far. The order is still active."),
            }
        if order["rider_location_at"] and status in ACTIVE_RIDER_STATUSES:
            seen = _parse(order["rider_location_at"])
            if seen:
                age = _minutes_between(seen, now)
                data["gps_age_minutes"] = age
                data["gps_stale"] = (now - seen).total_seconds() >= \
                    config.gps_stale_minutes * 60
        last = _parse(events[-1]["created_at"]) if events else created
        gps_at = _parse(order["rider_location_at"]) \
            if order["rider_location_at"] else None
        if gps_at and (last is None or gps_at > last):
            last = gps_at
        message = _ACTIVITY[status]
        if status == "SEARCHING" and order["rebroadcast_at"]:
            message = last_moment_message(order["rebroadcast_extra_minutes"])
        elif status == "RIDER_ASSIGNED" and state in _VERIFICATION_ACTIVITY:
            message = _VERIFICATION_ACTIVITY[state]
        data["activity"] = {
            "message": message,
            "last_update_at": iso(last) if last else None,
            "last_update_minutes_ago": _minutes_between(last, now) if last else None,
        }
        rebroadcast = status == "SEARCHING" and bool(order["rebroadcast_at"])
        if data["delayed"] or rebroadcast:
            data["estimate"] = _revised_estimate(
                order, shop, _minutes_between(
                    _stage_started(order, events) or created, now),
                bool(order["rider_location_at"]) and not data["gps_stale"])
            if rebroadcast:
                # The extra time the customer was told, inside the
                # estimate and labelled as one. promise_at above still
                # runs from created_at: the original promise is shown
                # late when it is late, never quietly rewritten.
                extra = order["rebroadcast_extra_minutes"]
                estimate = data["estimate"]
                estimate["remaining_minutes"] += extra
                estimate["rebroadcast_extra_minutes"] = extra
                estimate["basis"] += (", plus the last-moment shop-change "
                                      "allowance")
                estimate["message"] = (
                    f"Revised estimate: about {estimate['remaining_minutes']} "
                    f"more min, including about {extra} extra minutes while "
                    "we get your medicine from another nearby shop. This is "
                    "an estimate, not a promise, and your original "
                    f"{config.delivery_estimate_minutes}-minute time has "
                    "not been changed.")
    ended = None
    for event in reversed(events):
        if event["status"] == status:
            ended = event["created_at"]
            break
    if status == "DELIVERED" and ended:
        taken = _minutes_between(created, _parse(ended) or now)
        data["delivery"] = {
            "delivered_at": ended, "time_taken_minutes": taken,
            "on_time": taken <= config.delivery_estimate_minutes,
            "message": f"Delivered in {taken} min"
                       + (" - on time." if taken <= config.delivery_estimate_minutes
                          else f" - {taken - config.delivery_estimate_minutes} min"
                               " later than the "
                               f"{config.delivery_estimate_minutes}-minute time. Sorry."),
        }
    # A demo-paid order must never be told "pay on delivery" and must
    # never be promised a refund: no real money was ever taken, so there
    # is honestly nothing to refund. Pay-on-delivery wording is unchanged.
    demo_end = ("This was a demo payment, so no real money was taken and "
                "no real refund is needed.")
    outcomes = {
        "CANCELLED": (
            "Order cancelled",
            ("Cancelled by you. " if order["cancelled_by"] == "customer"
             else "Cancelled by the pharmacy. ")
            + (demo_end if demo_paid else
               "Nothing is charged - payment is only on delivery.")),
        "TIMED_OUT": (
            "No pharmacy accepted in time",
            f"No linked pharmacy accepted within "
            f"{config.search_timeout_minutes} minutes, so this order is "
            + (f"closed. {demo_end} " if demo_paid else
               "closed and nothing is charged. ")
            + "Please place a new order."),
        "UNAVAILABLE": (
            "Not available nearby",
            "Every linked pharmacy answered that this medicine is not "
            "available there, so this order is "
            + (f"closed. {demo_end}" if demo_paid else
               "closed and nothing is charged.")),
        "DELIVERY_FAILED": (
            "Delivery could not be completed",
            "Your rider could not hand the medicine over, so it will be "
            "returned to the pharmacy. "
            + (f"{demo_end} " if demo_paid else
               "Nothing is charged - payment is only on delivery. ")
            + "Please place a new order when you are ready."),
        "PRESCRIPTION_REJECTED": (
            "Prescription not accepted",
            "The pharmacist could not accept this prescription, so the "
            "order is "
            + (f"closed. {demo_end}" if demo_paid else
               "closed and nothing is charged.")),
    }
    if status in outcomes:
        title, message = outcomes[status]
        reason = (order["cancel_reason"] if status == "CANCELLED"
                  else order["delivery_failed_reason"]
                  if status == "DELIVERY_FAILED"
                  else order["prescription_reject_reason"]
                  if status == "PRESCRIPTION_REJECTED" else "")
        data["outcome"] = {
            "kind": status, "title": title, "message": message,
            "reason": reason or "",
            "by": (order["cancelled_by"] if status == "CANCELLED"
                   else "rider" if status == "DELIVERY_FAILED" else None),
            "at": (order["cancelled_at"] if status == "CANCELLED"
                   else order["delivery_failed_at"]
                   if status == "DELIVERY_FAILED" else ended),
        }
    return data


def serialize_order(db: sqlite3.Connection, order, *, customer: str = "tracking",
                    prescription: str = "summary", config=None) -> dict:
    """Order as JSON. ``customer`` controls how much of the customer is shown:

    - "full":     name, phone, address, notes (the shop/rider handling it)
    - "proposal": name, address, notes, but NO phone -- every linked shop
                  sees a proposal, so the number is shared only after a
                  shop accepts (same for an unassigned rider view)
    - "tracking": name and address only (the customer's own link)
    """
    items = db.execute(
        "SELECT product_id, name_snapshot, unit_price_paise, quantity,"
        " prescription_required,"
        " sku_snapshot FROM order_items"
        " WHERE order_id = ? ORDER BY id", (order["id"],),
    ).fetchall()
    events = _events(db, order["id"])
    if config is None:  # routes run inside the app; tests may pass one
        from flask import current_app, has_app_context
        if has_app_context():
            config = current_app.config["MEDINEARBY"]
        else:  # pragma: no cover
            from .config import Config
            config = Config.from_env()
    rider_name = None
    if order["rider_id"]:
        row = db.execute("SELECT display_name FROM users WHERE id = ?",
                         (order["rider_id"],)).fetchone()
        rider_name = row["display_name"] if row else None
    shop = None
    if order["pharmacy_id"]:
        row = db.execute(
            "SELECT shop_name, address, lat, lng FROM pharmacies WHERE id = ?",
            (order["pharmacy_id"],)).fetchone()
        if row:
            shop = {"name": row["shop_name"], "address": row["address"],
                    "lat": row["lat"], "lng": row["lng"]}
    verification, verification_since = verification_for(db, order["id"])
    data = {
        "id": order["id"],
        "code": order["public_code"],
        "status": order["status"],
        "items": [{"product_id": i["product_id"],
                   "name": i["name_snapshot"], "unit_price_paise": i["unit_price_paise"],
                   "quantity": i["quantity"], "sku": i["sku_snapshot"],
                   "prescription_required": bool(i["prescription_required"])}
                  for i in items],
        "requires_prescription": bool(order["requires_prescription"]),
        "scheduled": ({"repeat_every_days": order["scheduled_repeat_days"],
                       "next_date": order["scheduled_next_date"],
                       "note": "Reminder/request only. Each repeat needs a valid "
                               "prescription and a pharmacist check."}
                      if order["scheduled_repeat_days"] or order["scheduled_next_date"]
                      else None),
        "prescription_reject_reason": order["prescription_reject_reason"],
        "subtotal_paise": order["subtotal_paise"],
        "delivery_fee_paise": order["delivery_fee_paise"],
        "delivery_free_reason": order["delivery_free_reason"],
        "total_paise": order["total_paise"],
        "payment_method": order["payment_method"]
        if "payment_method" in order.keys() else "pay_on_delivery",
        "payment_status": order["payment_status"]
        if "payment_status" in order.keys() else "pay_on_delivery",
        "demo_payment_reference": order["demo_payment_reference"]
        if "demo_payment_reference" in order.keys() else None,
        "pharmacy": shop,  # None while searching -- no shop is invented
        "customer_location": ({"lat": order["customer_lat"],
                               "lng": order["customer_lng"]}
                              if order["customer_lat"] is not None else None),
        "rider_name": rider_name,
        "rider_location": (
            {"lat": order["rider_lat"], "lng": order["rider_lng"],
             "updated_at": order["rider_location_at"]}
            if order["rider_lat"] is not None else None
        ),
        "events": [{"status": e["status"], "at": e["created_at"],
                    "detail": e["detail"]} for e in events],
        "cancelled_by": order["cancelled_by"],
        "cancel_reason": order["cancel_reason"],
        "cancelled_at": order["cancelled_at"],
        "verification": verification,
        "delivery_failure": (
            {"reason": order["delivery_failed_reason"],
             "at": order["delivery_failed_at"]}
            if order["status"] == "DELIVERY_FAILED" else None),
        "last_moment_note": (
            last_moment_message(order["rebroadcast_extra_minutes"])
            if order["rebroadcast_at"] else None),
        **scenario(order, events, config, shop, verification,
                   verification_since),
        "created_at": order["created_at"],
        "updated_at": order["updated_at"],
    }
    # Prescription visibility: "none" for riders (never an image or URL),
    # "summary" = scanner verdict only (proposals, customer), "full" = the
    # accepting pharmacy alone, with the authenticated image endpoint.
    if order["requires_prescription"] and prescription != "none":
        import json as _json
        rx = db.execute("SELECT * FROM prescriptions WHERE order_id = ?",
                        (order["id"],)).fetchone()
        if rx:
            info = {"verdict": rx["verdict"], "ai_enabled": bool(rx["ai_enabled"]),
                    "risk_score": rx["risk_score"],
                    "verified": bool(rx["verified_at"])}
            if prescription == "full":
                info.update(
                    patient_name=rx["patient_name"],
                    signals=_json.loads(rx["signals_json"] or "[]"),
                    extraction=_json.loads(rx["extraction_json"])
                    if rx["extraction_json"] else None,
                    image_url=f"/api/pharmacy/orders/{order['id']}/prescription-image",
                    nmc_register_url="https://nmc.org.in/indian-medical-register")
            data["prescription"] = info
    if customer == "full":
        data["customer"] = {
            "name": order["customer_name"], "phone": order["customer_phone"],
            "address": order["customer_address"], "notes": order["customer_notes"],
        }
    elif customer == "proposal":
        data["customer"] = {
            "name": order["customer_name"], "address": order["customer_address"],
            "notes": order["customer_notes"],
        }
    else:
        data["customer"] = {"name": order["customer_name"],
                            "address": order["customer_address"]}
    return data
