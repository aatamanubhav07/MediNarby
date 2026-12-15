"""MediNearby Verification: scan the pack, check it, customer accepts.

Before pickup the assigned rider scans (or types) every item's barcode
at the pharmacy, with the batch and expiry printed on the pack. The
server then checks, honestly and only as far as the data allows:

- A barcode already mapped to a DIFFERENT catalog product blocks the
  whole submission: that is the wrong medicine. Nothing is saved.
- An expiry month already past blocks it too. An expiry close to its
  end is flagged near-expiry for the customer to see and judge.
- An UNKNOWN barcode proves nothing on its own -- there is no free
  complete Indian barcode database, and an ordinary EAN/GTIN barcode
  carries no batch or expiry at all (those are printed text the rider
  reads off the pack). So the accepting pharmacy must confirm an
  unknown barcode is this medicine; only then is the mapping saved
  (catalog data, never stock) and later orders recognise it.
- The customer then sees name, salt, batch and expiry and accepts or
  rejects, with exactly 3 minutes from the moment ALL items are ready
  for them. A rejection means the rider replaces or re-scans the
  medicine and submits a new round. If the customer simply does not
  respond in those 3 minutes the rider may leave for delivery, recorded
  honestly as timed_out - never as an acceptance.

GS1 DataMatrix codes (on some packs) can encode AI 01 (GTIN), AI 17
(expiry YYMMDD) and AI 10 (batch); both the parenthesised form a
scanner app shows and the raw form are parsed here on the server, so a
client can never dress up typed values as scanned ones. No real
barcode, batch or expiry is ever invented in this module.
"""

from __future__ import annotations

import calendar
import json
import re
from datetime import date, datetime, timedelta, timezone

from .catalog import composition_text
from .utils import iso, utcnow

CUSTOMER_RESPONSE_SECONDS = 180  # exactly 3 minutes, founder's rule
_BARCODE_RE = re.compile(r"^[A-Z0-9]{4,64}$")
_EXPIRY_RE = re.compile(r"^(\d{4})-(\d{2})(?:-(\d{2}))?$")
_AI_RE = re.compile(r"\((\d{2,4})\)")
# Raw GS1: fixed-length application identifiers we may meet, and the
# variable-length ones (batch 10, serial 21) that run to a GS separator
# or the end of the string. A variable field with no separator after it
# cannot be split from what follows -- that is a limit of the format,
# so parsing simply stops there rather than guessing.
_FIXED_AI = {"00": 18, "01": 14, "02": 14, "11": 6, "13": 6, "15": 6,
             "16": 6, "17": 6, "20": 2}
_VARIABLE_AI = {"10", "21", "22", "30", "37", "240", "241", "250", "251"}


class VerificationError(ValueError):
    """A clear, customer-safe English error with its HTTP status/code."""

    def __init__(self, message: str, status: int = 400,
                 code: str = "validation_error"):
        super().__init__(message)
        self.status, self.code = status, code


def normalize_barcode(value) -> str:
    """One canonical form: upper case, no spaces or hyphens, so a scanned
    code, a typed code and a TEST-... demo code all compare equal."""
    code = re.sub(r"[\s\-]+", "", str(value or "")).upper()
    if not _BARCODE_RE.match(code):
        raise VerificationError(
            "A barcode must be 4-64 letters or digits. Scan the pack "
            "again, or type the code printed under the barcode.")
    return code


def _gs1_expiry(value: str) -> str | None:
    """AI 17 YYMMDD -> YYYY-MM. DD may be 00 (end of month) in GS1."""
    if not re.fullmatch(r"\d{6}", value or ""):
        return None
    year, month = 2000 + int(value[:2]), int(value[2:4])
    return f"{year:04d}-{month:02d}" if 1 <= month <= 12 else None


def parse_gs1(text) -> dict:
    """{barcode, expiry, batch} from a GS1 string, {} if it is not one.

    Accepts the parenthesised form ``(01)...(17)YYMMDD(10)...``, the raw
    form (optional ``]d2``/``]C1`` symbology prefix, GS/FNC1 separators),
    and either with extra application identifiers, which are skipped.
    """
    raw = str(text or "").strip()
    fields: dict[str, str] = {}
    if _AI_RE.search(raw):
        parts = _AI_RE.split(raw)  # ['', '01', value, '17', value, ...]
        for ai, value in zip(parts[1::2], parts[2::2]):
            fields.setdefault(ai, value.strip(" \x1d"))
    else:
        raw = re.sub(r"^\](?:d2|C1|e0|Q3)", "", raw).replace(" ", "")
        if not re.match(r"^01\d{14}", raw):
            return {}
        pos = 0
        while pos < len(raw):
            if raw[pos] == "\x1d":
                pos += 1
                continue
            ai = next((raw[pos:pos + n] for n in (3, 2)
                       if raw[pos:pos + n] in _FIXED_AI
                       or raw[pos:pos + n] in _VARIABLE_AI), None)
            if ai is None:
                break
            pos += len(ai)
            if ai in _FIXED_AI:
                value, pos = raw[pos:pos + _FIXED_AI[ai]], pos + _FIXED_AI[ai]
                if len(value) < _FIXED_AI[ai]:
                    break
            else:
                end = raw.find("\x1d", pos)
                end = len(raw) if end < 0 else end
                value, pos = raw[pos:end], end
            fields.setdefault(ai, value)
    if "01" not in fields:
        return {}
    result = {"barcode": fields["01"]}
    if _gs1_expiry(fields.get("17", "")):
        result["expiry"] = _gs1_expiry(fields["17"])
    if fields.get("10"):
        result["batch"] = fields["10"][:50]
    return result


def _clean_expiry(value, name: str) -> str:
    match = _EXPIRY_RE.match(str(value or "").strip())
    if not match or not 1 <= int(match.group(2)) <= 12:
        raise VerificationError(
            f"Enter the expiry printed on the {name} pack as a month "
            "and year, for example 2027-08.")
    return f"{match.group(1)}-{match.group(2)}"


def _expiry_state(expiry: str, config, today: date) -> tuple[bool, bool]:
    """(expired, near_expiry). A medicine is good through the END of its
    printed expiry month; near expiry means that end is closer than
    ``near_expiry_days`` (default 30)."""
    year, month = int(expiry[:4]), int(expiry[5:7])
    if (year, month) < (today.year, today.month):
        return True, False
    end = date(year, month, calendar.monthrange(year, month)[1])
    return False, (end - today).days < config.near_expiry_days


def _event(db, order_id: int, status: str, detail: str = "") -> None:
    db.execute("INSERT INTO order_events (order_id, status, created_at, detail)"
               " VALUES (?, ?, ?, ?)", (order_id, status, iso(), detail[:500]))


def reset_verification(db, order_id: int) -> None:
    """Forget the current verification (shop or rider changed: whoever
    collects the medicine next must scan what they actually collect).
    The order's event history keeps the audit trail. No commit here."""
    db.execute("DELETE FROM order_verification_items WHERE order_id = ?",
               (order_id,))
    db.execute("DELETE FROM order_verifications WHERE order_id = ?", (order_id,))


def _parse(value):
    try:
        m = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return m if m.tzinfo else m.replace(tzinfo=timezone.utc)


def apply_verification_timeouts(db, order_id=None) -> list[int]:
    """Lazy, no cron: an awaiting_customer verification whose 3 minutes
    are over becomes timed_out (customer did not respond - NOT accepted)
    just before any API read/action, so a rider pickup after the deadline
    succeeds even if nobody polled in between."""
    from .utils import utcnow as _now
    now, done = _now(), []
    where = "AND v.order_id = ?" if order_id is not None else ""
    rows = db.execute(
        "SELECT v.* FROM order_verifications v JOIN orders o ON o.id = v.order_id"
        " WHERE v.state = 'awaiting_customer' AND o.status = 'RIDER_ASSIGNED' "
        + where, (order_id,) if order_id is not None else ()).fetchall()
    for row in rows:
        ready = _parse(row["ready_at"] or row["state_since_at"])
        if ready is None or now < ready + timedelta(
                seconds=CUSTOMER_RESPONSE_SECONDS):
            continue
        cur = db.execute(
            "UPDATE order_verifications SET state = 'timed_out',"
            " timed_out_at = ?, state_since_at = ?"
            " WHERE order_id = ? AND state = 'awaiting_customer'",
            (iso(now), iso(now), row["order_id"]))
        if cur.rowcount == 1:
            _event(db, row["order_id"], "VERIFICATION_TIMED_OUT",
                   "MediNearby Verification: the customer did not respond "
                   "within 3 minutes. This is not an acceptance; the rider "
                   "may now leave the pharmacy for delivery.")
            db.execute("UPDATE orders SET updated_at = ? WHERE id = ?",
                       (iso(now), row["order_id"]))
            done.append(row["order_id"])
    if done:
        db.commit()
    return done


def verification_state(db, order_id: int) -> str:
    apply_verification_timeouts(db, order_id)
    row = db.execute("SELECT state FROM order_verifications WHERE order_id = ?",
                     (order_id,)).fetchone()
    return row["state"] if row else "not_started"


def verification_for(db, order_id: int) -> tuple[dict, str | None]:
    """(public verification JSON, state_since_at for the delay display)."""
    apply_verification_timeouts(db, order_id)
    row = db.execute("SELECT * FROM order_verifications WHERE order_id = ?",
                     (order_id,)).fetchone()
    if row is None:
        return ({"state": "not_started", "round": 0, "rejection_reason": "",
                 "submitted_at": None, "accepted_at": None, "ready_at": None,
                 "deadline_at": None, "seconds_left": None,
                 "timed_out_at": None,
                 "response_seconds": CUSTOMER_RESPONSE_SECONDS,
                 "items": []}, None)
    items = db.execute(
        "SELECT v.*, i.name_snapshot, i.quantity, p.composition_json,"
        " p.dosage_form FROM order_verification_items v"
        " JOIN order_items i ON i.order_id = v.order_id"
        "   AND i.product_id = v.product_id"
        " JOIN products p ON p.id = v.product_id"
        " WHERE v.order_id = ? AND v.round = ? ORDER BY i.id",
        (order_id, row["round"])).fetchall()
    ready = _parse(row["ready_at"]) if row["ready_at"] else None
    deadline = (ready + timedelta(seconds=CUSTOMER_RESPONSE_SECONDS)
                if ready else None)
    from .utils import utcnow as _now
    return ({
        "state": row["state"], "round": row["round"],
        "ready_at": row["ready_at"],
        "deadline_at": iso(deadline) if deadline else None,
        "seconds_left": (max(0, int((deadline - _now()).total_seconds()))
                         if deadline and row["state"] == "awaiting_customer"
                         else 0 if deadline else None),
        "timed_out_at": row["timed_out_at"],
        "response_seconds": CUSTOMER_RESPONSE_SECONDS,
        "rejection_reason": row["rejection_reason"],
        "submitted_at": row["submitted_at"], "accepted_at": row["accepted_at"],
        "items": [{
            "product_id": i["product_id"], "name": i["name_snapshot"],
            "salt": composition_text(json.loads(i["composition_json"] or "[]")),
            "dosage_form": i["dosage_form"], "quantity": i["quantity"],
            "barcode": i["barcode"], "batch": i["batch"], "expiry": i["expiry"],
            "near_expiry": bool(i["near_expiry"]),
            "barcode_matched": bool(i["barcode_matched"]),
            "pharmacy_confirmed": bool(i["pharmacy_confirmed"]),
            "scanned_at": i["scanned_at"],
        } for i in items],
    }, row["state_since_at"])


def map_barcode(db, barcode: str, product_id: int, source: str,
                pharmacy_id: int | None = None) -> str:
    """Save one catalog barcode mapping. Returns 'mapped' or 'already';
    a barcode that belongs to a different product is never re-pointed
    silently. No commit here -- the caller owns the transaction."""
    code = normalize_barcode(barcode)
    existing = db.execute("SELECT product_id FROM product_barcodes"
                          " WHERE barcode = ?", (code,)).fetchone()
    if existing is not None:
        if existing["product_id"] == product_id:
            return "already"
        other = db.execute("SELECT name FROM products WHERE id = ?",
                           (existing["product_id"],)).fetchone()
        raise VerificationError(
            f"This barcode is already mapped to "
            f"{other['name'] if other else 'another medicine'}. It cannot "
            "also be mapped to a different medicine.", 409, "barcode_mismatch")
    db.execute("INSERT INTO product_barcodes (barcode, product_id, source,"
               " pharmacy_id, created_at) VALUES (?, ?, ?, ?, ?)",
               (code, product_id, source, pharmacy_id, iso()))
    return "mapped"


def submit_verification(db, config, order, rider_id: int, payload) -> None:
    """The rider's scan of every order item, exactly once each.

    All checks run before anything is written, so a wrong medicine or an
    expired pack leaves the order exactly as it was."""
    if order["status"] != "RIDER_ASSIGNED" or order["rider_id"] != rider_id:
        raise VerificationError(
            "MediNearby Verification is only for the assigned rider, at "
            "the pharmacy, before pickup.", 409, "conflict")
    current = db.execute("SELECT * FROM order_verifications WHERE order_id = ?",
                         (order["id"],)).fetchone()
    if current is not None and current["state"] != "rejected":
        raise VerificationError(
            {"awaiting_pharmacy": "This verification is already with the "
                                  "pharmacy for confirmation.",
             "awaiting_customer": "This verification is already with the "
                                  "customer for review.",
             "accepted": "The customer has already accepted this "
                         "verification.",
             "timed_out": "The customer did not respond within 3 minutes, "
                          "so you may pick up the medicine now."}
            [current["state"]], 409, "conflict")
    raw_items = (payload or {}).get("items") if isinstance(payload, dict) else None
    if not isinstance(raw_items, list):
        raise VerificationError("Scan every medicine in this order first.")
    ordered = db.execute(
        "SELECT product_id, name_snapshot FROM order_items"
        " WHERE order_id = ? ORDER BY id", (order["id"],)).fetchall()
    by_id = {}
    for item in raw_items:
        if not isinstance(item, dict) or not isinstance(item.get("product_id"), int) \
                or isinstance(item.get("product_id"), bool):
            raise VerificationError("Scan every medicine in this order first.")
        if item["product_id"] in by_id:
            raise VerificationError(
                "One medicine was scanned twice. Scan each medicine in "
                "this order exactly once.")
        by_id[item["product_id"]] = item
    if set(by_id) != {i["product_id"] for i in ordered}:
        raise VerificationError(
            "Scan every medicine in this order exactly once - no medicine "
            "can be missed or added.")

    today, prepared, seen = utcnow().date(), [], {}
    for item in ordered:
        sent = by_id[item["product_id"]]
        # A GS1 DataMatrix scan wins over typed values: it came off the
        # pack itself. An ordinary barcode has no batch/expiry in it, so
        # those stay exactly what the rider read and typed.
        gs1 = parse_gs1(sent.get("barcode"))
        barcode = normalize_barcode(gs1.get("barcode") or sent.get("barcode"))
        batch = str(gs1.get("batch") or sent.get("batch") or "").strip()
        if not 1 <= len(batch) <= 50:
            raise VerificationError(
                f"Enter the batch number printed on the "
                f"{item['name_snapshot']} pack.")
        expiry = _clean_expiry(gs1.get("expiry") or sent.get("expiry"),
                               item["name_snapshot"])
        if barcode in seen:
            raise VerificationError(
                f"The same barcode was scanned for {seen[barcode]} and "
                f"{item['name_snapshot']}. Scan each pack separately.",
                409, "barcode_mismatch")
        seen[barcode] = item["name_snapshot"]
        mapping = db.execute("SELECT product_id FROM product_barcodes"
                             " WHERE barcode = ?", (barcode,)).fetchone()
        if mapping is not None and mapping["product_id"] != item["product_id"]:
            other = db.execute("SELECT name FROM products WHERE id = ?",
                               (mapping["product_id"],)).fetchone()
            raise VerificationError(
                f"Wrong medicine: the barcode scanned for "
                f"{item['name_snapshot']} belongs to "
                f"{other['name'] if other else 'a different medicine'}. "
                "Please take the correct pack and scan again. Nothing "
                "was saved.", 409, "barcode_mismatch")
        expired, near = _expiry_state(expiry, config, today)
        if expired:
            raise VerificationError(
                f"Expired medicine: {item['name_snapshot']} (batch "
                f"{batch}) expired at the end of {expiry}. It cannot be "
                "delivered. Please take a fresh pack and scan again. "
                "Nothing was saved.", 400, "expired_medicine")
        prepared.append((item["product_id"], barcode, batch, expiry,
                         1 if near else 0, 1 if mapping is not None else 0))

    round_no = (current["round"] + 1) if current is not None else 1
    unknown = any(not matched for *_, matched in prepared)
    state = "awaiting_pharmacy" if unknown else "awaiting_customer"
    now = iso()
    db.execute(
        "INSERT INTO order_verifications (order_id, state, round,"
        " rejection_reason, submitted_at, accepted_at, ready_at,"
        " timed_out_at, state_since_at)"
        " VALUES (?, ?, ?, '', ?, NULL, ?, NULL, ?)"
        " ON CONFLICT(order_id) DO UPDATE SET state = excluded.state,"
        " round = excluded.round, rejection_reason = '',"
        " submitted_at = excluded.submitted_at, accepted_at = NULL,"
        " ready_at = excluded.ready_at, timed_out_at = NULL,"
        " state_since_at = excluded.state_since_at",
        # All items are submitted together, so ready-for-customer (and
        # the 3-minute clock) is now, or the pharmacy confirm below.
        (order["id"], state, round_no, now,
         now if state == "awaiting_customer" else None, now))
    db.executemany(
        "INSERT INTO order_verification_items (order_id, round, product_id,"
        " barcode, batch, expiry, near_expiry, barcode_matched,"
        " pharmacy_confirmed, scanned_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
        [(order["id"], round_no, *row, now) for row in prepared])
    db.execute("UPDATE orders SET updated_at = ? WHERE id = ?", (now, order["id"]))
    _event(db, order["id"],
           "VERIFICATION_AWAITING_PHARMACY" if unknown
           else "VERIFICATION_AWAITING_CUSTOMER",
           "MediNearby Verification: the rider scanned the medicine at "
           "the pharmacy. " + ("A barcode is not in the catalog yet, so "
                               "the pharmacy must confirm it first."
                               if unknown else
                               "Every barcode matched the catalog. The customer "
                               "has 3 minutes to review it."))
    db.commit()


def _reason(value, what: str) -> str:
    reason = str(value or "").strip()
    if len(reason) < 3:
        raise VerificationError(f"Please give a short reason for {what}.")
    return reason[:300]


def pharmacy_confirm(db, order, pharmacy_id: int, payload) -> None:
    """The accepting pharmacy confirms unknown barcodes (the mappings are
    saved for later orders) or refuses, and the rider must re-scan."""
    if order["pharmacy_id"] != pharmacy_id or order["status"] != "RIDER_ASSIGNED":
        raise VerificationError(
            "This verification is not waiting for your pharmacy.",
            409, "conflict")
    row = db.execute("SELECT * FROM order_verifications WHERE order_id = ?",
                     (order["id"],)).fetchone()
    if row is None or row["state"] != "awaiting_pharmacy":
        raise VerificationError(
            "This verification is not waiting for your pharmacy.",
            409, "conflict")
    payload = payload if isinstance(payload, dict) else {}
    if payload.get("confirm") is not True and payload.get("confirm") is not False:
        raise VerificationError("Please confirm or refuse this verification.")
    now = iso()
    if payload["confirm"] is False:
        reason = _reason(payload.get("reason"), "refusing this verification")
        db.execute("UPDATE order_verifications SET state = 'rejected',"
                   " rejection_reason = ?, state_since_at = ?"
                   " WHERE order_id = ?", (reason, now, order["id"]))
        _event(db, order["id"], "VERIFICATION_REJECTED",
               f"MediNearby Verification: the pharmacy did not confirm "
               f"the scanned medicine ({reason}). The rider will replace "
               "or re-scan it.")
        db.execute("UPDATE orders SET updated_at = ? WHERE id = ?",
                   (now, order["id"]))
        db.commit()
        return
    items = db.execute(
        "SELECT * FROM order_verification_items WHERE order_id = ? AND round = ?",
        (order["id"], row["round"])).fetchall()
    try:
        db.execute("BEGIN IMMEDIATE")
        for item in items:
            if not item["barcode_matched"]:
                map_barcode(db, item["barcode"], item["product_id"],
                            "pharmacy_confirmed", pharmacy_id)
                db.execute(
                    "UPDATE order_verification_items SET barcode_matched = 1,"
                    " pharmacy_confirmed = 1 WHERE id = ?", (item["id"],))
        db.execute("UPDATE order_verifications SET state = 'awaiting_customer',"
                   " ready_at = ?, timed_out_at = NULL, state_since_at = ?"
                   " WHERE order_id = ?", (now, now, order["id"]))
        db.execute("UPDATE orders SET updated_at = ? WHERE id = ?",
                   (now, order["id"]))
        _event(db, order["id"], "VERIFICATION_AWAITING_CUSTOMER",
               "MediNearby Verification: the pharmacy confirmed the "
               "barcode. The customer has 3 minutes to review it.")
        db.execute("COMMIT")
    except Exception:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise


def customer_decision(db, order, payload) -> None:
    """The customer accepts the verified medicine, or rejects it with a
    reason and the rider replaces or re-scans it. A late answer is still
    honoured until pickup; silence is timed_out, never an acceptance."""
    apply_verification_timeouts(db, order["id"])
    row = db.execute("SELECT * FROM order_verifications WHERE order_id = ?",
                     (order["id"],)).fetchone()
    if (order["status"] != "RIDER_ASSIGNED" or row is None
            or row["state"] not in ("awaiting_customer", "timed_out")):
        raise VerificationError(
            "There is no MediNearby Verification waiting for your review "
            "on this order.", 409, "conflict")
    payload = payload if isinstance(payload, dict) else {}
    if payload.get("accept") is not True and payload.get("accept") is not False:
        raise VerificationError("Please accept or reject this verification.")
    now = iso()
    if payload["accept"]:
        db.execute("UPDATE order_verifications SET state = 'accepted',"
                   " rejection_reason = '', accepted_at = ?, state_since_at = ?"
                   " WHERE order_id = ?", (now, now, order["id"]))
        _event(db, order["id"], "VERIFICATION_ACCEPTED",
               "MediNearby Verification accepted by the customer. The "
               "rider can now pick up the medicine.")
    else:
        reason = _reason(payload.get("reason"), "rejecting this medicine")
        db.execute("UPDATE order_verifications SET state = 'rejected',"
                   " rejection_reason = ?, accepted_at = NULL,"
                   " state_since_at = ? WHERE order_id = ?",
                   (reason, now, order["id"]))
        _event(db, order["id"], "VERIFICATION_REJECTED",
               f"MediNearby Verification: the customer did not accept "
               f"this medicine ({reason}). The rider will replace or "
               "re-scan it.")
    db.execute("UPDATE orders SET updated_at = ? WHERE id = ?", (now, order["id"]))
    db.commit()
