"""Demo payment QR checkout. DEMO ONLY -- no real money, ever.

This is deliberately NOT a payment integration:

- No gateway, no UPI app/URI/id, no PIN, no card, no bank anything, and
  nothing here can be paid. The QR is a real, scannable QR code (made
  locally by the vendored MIT encoder in app/qrcodegen.py, no CDN and
  no external API), but it encodes only harmless plain text saying it
  is a MediNearby demo, the amount and a demo reference. It contains
  no name, phone or address, and scanning it with a payment app cannot
  charge anyone.
- "Success" and "failure" are buttons the customer taps to rehearse the
  two outcomes. Nobody verifies a payment, because there is none.

Flow: POST /api/orders with payment_method="demo_upi_qr" validates the
whole order and runs the prescription scanner gate first (in the route),
then stores a pending attempt here instead of an order -- nothing is
broadcast to pharmacies, and a failed/expired attempt creates no order
row, so it cannot burn the first-order free delivery. Only a demo
success (or choosing pay on delivery instead) creates the order, once,
inside the same BEGIN IMMEDIATE transaction that claims the attempt, so
a double click can never make two orders. The amount is always priced
on the server; if it would no longer match the QR the customer was
shown, success refuses cleanly and a retry re-quotes a fresh QR.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import string
from datetime import datetime, timedelta, timezone

from .orders import (DEMO_PAYMENT_LABEL, create_order, delivery_pricing,
                     ensure_pharmacies_linked, get_order, validate_order)
from .qrcodegen import QrCode
from .utils import iso, new_token, token_hash, utcnow

LABEL = DEMO_PAYMENT_LABEL  # "Demo payment - no real money will be charged"

# Exactly what create_order needs back; anything else the scanner
# returned (image size, file extension) is not kept.
_PRESCRIPTION_KEYS = ("stored_name", "mime_type", "sha256", "dhash",
                      "patient_name", "verdict", "score", "signals",
                      "ai_enabled", "extraction")


class DemoPaymentError(Exception):
    """A clean API refusal: human message, HTTP status, stable code."""

    def __init__(self, message: str, status: int, code: str):
        super().__init__(message)
        self.message, self.status, self.code = message, status, code


def qr_text(reference: str, amount_paise: int) -> str:
    """Harmless plain text only. NOT payable: no payment URI, no account,
    no personal data -- a payment app scanning this finds only words."""
    return ("MEDINEARBY DEMO PAYMENT\n"
            f"{LABEL}\n"
            f"Amount: Rs. {amount_paise // 100}.{amount_paise % 100:02d}\n"
            f"Ref: {reference}\n"
            "Not a real payment code.")


def qr_svg(text: str) -> str:
    """A real QR code for ``text`` as a self-contained SVG string.

    Encoded locally (vendored Nayuki encoder, app/qrcodegen.py); black
    modules on white with the standard 4-module quiet zone, no script,
    no external reference. The path is built only from module
    coordinates, so nothing from the text is ever interpolated."""
    qr = QrCode.encode_text(text, QrCode.Ecc.MEDIUM)
    border, size = 4, qr.get_size()
    total = size + border * 2
    path = "".join(
        f"M{x + border},{y + border}h1v1h-1z"
        for y in range(size) for x in range(size) if qr.get_module(x, y))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}"'
            f' role="img" aria-label="MediNearby demo payment QR code"'
            f' shape-rendering="crispEdges">'
            f'<rect width="{total}" height="{total}" fill="#ffffff"/>'
            f'<path d="{path}" fill="#000000"/></svg>')


def _expires(config):
    return utcnow() + timedelta(minutes=config.demo_payment_expiry_minutes)


def _is_expired(attempt) -> bool:
    try:
        moment = datetime.fromisoformat(str(attempt["expires_at"]))
    except (TypeError, ValueError):
        return True
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return utcnow() >= moment


def attempt_status(attempt) -> str:
    """Stored status, with a pending attempt past its window honestly
    shown as expired (no cron needed to sweep rows)."""
    if attempt["status"] == "pending" and _is_expired(attempt):
        return "expired"
    return attempt["status"]


def serialize_attempt(attempt, token: str) -> dict:
    text = qr_text(attempt["reference"], attempt["amount_paise"])
    return {
        "token": token,
        "reference": attempt["reference"],
        "amount_paise": attempt["amount_paise"],
        "qr_text": text,
        "qr_svg": qr_svg(text),
        "expires_at": attempt["expires_at"],
        "status": attempt_status(attempt),
        "label": LABEL,
    }


def _fresh_reference(db: sqlite3.Connection) -> str:
    alphabet = string.ascii_uppercase + string.digits
    for _ in range(20):
        reference = "DEMO-" + "".join(secrets.choice(alphabet) for _ in range(6))
        if db.execute("SELECT 1 FROM demo_payment_attempts WHERE reference = ?",
                      (reference,)).fetchone() is None:
            return reference
    raise DemoPaymentError("Could not start the demo payment. Please try again.",
                           503, "demo_payment_unavailable")  # pragma: no cover


def _priced(db, config, payload, prescription, account) -> int:
    """Full order validation + linked-pharmacy check + server price.
    Raises ValidationError / NoPharmaciesError exactly as order
    creation would, before any QR is shown or refreshed."""
    validated = validate_order(db, payload, prescription, account)
    ensure_pharmacies_linked(db)
    pricing = delivery_pricing(db, config, validated["subtotal"],
                               validated["phone"], account["id"])
    return pricing["total_paise"]


def create_attempt(db, config, payload: dict, prescription, account):
    """Store a pending demo checkout. Returns (attempt_row, token).

    The caller (the route) has already run the prescription scanner
    gate and stored the private image; no order exists yet."""
    amount = _priced(db, config, payload, prescription, account)
    token, now = new_token(), iso()
    stored_rx = ({k: prescription.get(k) for k in _PRESCRIPTION_KEYS}
                 if prescription is not None else None)
    cursor = db.execute(
        "INSERT INTO demo_payment_attempts (token_hash, customer_id,"
        " reference, amount_paise, status, payload_json, prescription_json,"
        " expires_at, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)",
        (token_hash(token), account["id"], _fresh_reference(db), amount,
         json.dumps(payload),
         json.dumps(stored_rx) if stored_rx is not None else None,
         iso(_expires(config)), now, now))
    db.commit()
    return _by_id(db, cursor.lastrowid), token


def _by_id(db, attempt_id):
    return db.execute("SELECT * FROM demo_payment_attempts WHERE id = ?",
                      (attempt_id,)).fetchone()


def _own(db, token: str, account):
    """This customer's attempt only. Another customer holding the token
    gets the same plain 404 as a made-up one; staff and guests never
    reach here (the routes are customer-only)."""
    attempt = db.execute(
        "SELECT * FROM demo_payment_attempts"
        " WHERE token_hash = ? AND customer_id = ?",
        (token_hash(token), account["id"])).fetchone()
    if attempt is None:
        raise DemoPaymentError("This demo payment was not found.", 404, "not_found")
    return attempt


def _stored(attempt):
    payload = json.loads(attempt["payload_json"])
    prescription = (json.loads(attempt["prescription_json"])
                    if attempt["prescription_json"] else None)
    return payload, prescription


def _existing(db, attempt):
    return get_order(db, attempt["order_id"]), f"/orders/{attempt['order_id']}", False


def _create_from(db, config, attempt, account, *, demo: bool):
    """Create the order and claim the attempt. Caller holds BEGIN
    IMMEDIATE and commits, so claim + order are one atomic step."""
    payload, prescription = _stored(attempt)
    if demo:
        # The QR showed a server-priced amount. If pricing would now
        # differ (for example another order used the first-order free
        # delivery meanwhile), refuse rather than quietly create an
        # order for a different amount; retry re-quotes a fresh QR.
        if _priced(db, config, payload, prescription, account) \
                != attempt["amount_paise"]:
            raise DemoPaymentError(
                "The order total has changed since this demo QR was made, "
                "so it was not used. Please retry the demo payment to see "
                "a fresh QR with the correct amount.",
                409, "demo_payment_amount_changed")
        payment = {"payment_method": "demo_upi_qr",
                   "payment_status": "demo_paid",
                   "demo_payment_reference": attempt["reference"]}
        new_status = "paid"
    else:
        payment, new_status = None, "pay_on_delivery"
    order, tracking_token = create_order(
        db, config, payload, prescription, account=account,
        payment=payment, _transaction_open=True)
    cursor = db.execute(
        "UPDATE demo_payment_attempts SET status = ?, order_id = ?,"
        " updated_at = ? WHERE id = ? AND order_id IS NULL",
        (new_status, order["id"], iso(), attempt["id"]))
    if cursor.rowcount != 1:  # pragma: no cover - BEGIN IMMEDIATE prevents it
        raise DemoPaymentError("This demo payment is already completed.",
                               409, "demo_payment_already_completed")
    return order, f"/track/{tracking_token}", True


def _in_transaction(db, work):
    db.execute("BEGIN IMMEDIATE")
    try:
        result = work()
        db.execute("COMMIT")
        return result
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def succeed(db, config, token: str, account):
    """Demo success: create/broadcast the order ONCE.

    Returns (order, tracking_url, created). A duplicate success (or a
    success after pay on delivery was chosen) returns the same order,
    never a second one. Expired -> 409 demo_payment_expired; failed ->
    409 (retry first); changed amount -> 409 (attempt stays pending)."""
    def work():
        attempt = _own(db, token, account)
        if attempt["order_id"] is not None:
            return _existing(db, attempt)
        if attempt["status"] == "failed":
            raise DemoPaymentError(
                "This demo payment failed. Please retry it, or choose pay "
                "on delivery.", 409, "demo_payment_failed")
        if _is_expired(attempt):
            raise DemoPaymentError(
                "This demo QR has expired. Please retry the demo payment "
                "for a fresh QR.", 409, "demo_payment_expired")
        return _create_from(db, config, attempt, account, demo=True)
    return _in_transaction(db, work)


def fail(db, config, token: str, account):
    """Demo failure: no order, no broadcast, nothing burned. Idempotent
    for an already-failed attempt; a completed one cannot be failed."""
    def work():
        attempt = _own(db, token, account)
        if attempt["order_id"] is not None:
            raise DemoPaymentError(
                "This demo payment is already completed and the order is "
                "placed.", 409, "demo_payment_already_completed")
        db.execute("UPDATE demo_payment_attempts SET status = 'failed',"
                   " updated_at = ? WHERE id = ?", (iso(), attempt["id"]))
        return _by_id(db, attempt["id"])
    return _in_transaction(db, work)


def retry(db, config, token: str, account):
    """Fresh reference, QR and expiry at a re-quoted server amount, same
    token, for a pending/failed/expired attempt. An attempt that
    already became an order is a clean 409
    (demo_payment_already_completed), never a second QR."""
    def work():
        attempt = _own(db, token, account)
        if attempt["order_id"] is not None:
            raise DemoPaymentError(
                "This demo payment is already completed and the order is "
                "placed.", 409, "demo_payment_already_completed")
        payload, prescription = _stored(attempt)
        amount = _priced(db, config, payload, prescription, account)
        db.execute(
            "UPDATE demo_payment_attempts SET reference = ?,"
            " amount_paise = ?, status = 'pending', expires_at = ?,"
            " updated_at = ? WHERE id = ?",
            (_fresh_reference(db), amount, iso(_expires(config)), iso(),
             attempt["id"]))
        return _by_id(db, attempt["id"])
    return _in_transaction(db, work)


def pay_on_delivery(db, config, token: str, account):
    """Give up on the demo QR and place the same validated order as pay
    on delivery, once. Duplicates (including after a demo success)
    return the existing order. Returns (order, tracking_url, created)."""
    def work():
        attempt = _own(db, token, account)
        if attempt["order_id"] is not None:
            return _existing(db, attempt)
        return _create_from(db, config, attempt, account, demo=False)
    return _in_transaction(db, work)
