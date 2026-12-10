import hashlib
import random
import re
import secrets
from datetime import datetime, timedelta

OTP_VALID_MINUTES = 5
OTP_MAX_ATTEMPTS = 5
RESEND_WAIT_SECONDS = 60

PHONE_RE = re.compile(r"^[6-9]\d{9}$")


def normalise_phone(raw):
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


def is_valid_phone(phone):
    return bool(PHONE_RE.match(phone or ""))


def _hash(code):
    return hashlib.sha256(code.encode()).hexdigest()


def send_otp(conn, phone, role="customer"):
    phone = normalise_phone(phone)
    if not is_valid_phone(phone):
        return False, {"error": "Enter a valid 10-digit Indian mobile number starting with 6, 7, 8 or 9."}
    if role not in ("customer", "pharmacy", "rider"):
        role = "customer"

    last = conn.execute(
        "SELECT created_at FROM otps WHERE phone = ? ORDER BY id DESC LIMIT 1",
        (phone,),
    ).fetchone()
    if last:
        sent_at = datetime.fromisoformat(last["created_at"])
        wait = RESEND_WAIT_SECONDS - (datetime.now() - sent_at).total_seconds()
        if wait > 0:
            return False, {"error": f"Please wait {int(wait)} seconds before resending the OTP."}

    code = f"{random.randint(100000, 999999)}"
    now = datetime.now()
    conn.execute(
        "INSERT INTO otps (phone, role, otp_hash, expires_at) VALUES (?, ?, ?, ?)",
        (phone, role, _hash(code), (now + timedelta(minutes=OTP_VALID_MINUTES)).isoformat()),
    )
    conn.commit()

    return True, {"phone": f"+91 {phone}", "role": role,
                  "demo_otp": code, "expires_in": OTP_VALID_MINUTES * 60}


def verify_otp(conn, phone, otp, name=None):
    phone = normalise_phone(phone)
    code = re.sub(r"\D", "", str(otp or ""))
    if not is_valid_phone(phone) or len(code) != 6:
        return False, {"error": "Enter the 6-digit OTP sent to your phone."}

    row = conn.execute(
        "SELECT * FROM otps WHERE phone = ? AND used = 0 ORDER BY id DESC LIMIT 1",
        (phone,),
    ).fetchone()
    if row is None:
        return False, {"error": "No OTP was sent to this number. Tap 'Send OTP' first."}
    if datetime.now() > datetime.fromisoformat(row["expires_at"]):
        return False, {"error": "OTP expired. Tap 'Resend OTP' for a new code."}
    if row["attempts"] >= OTP_MAX_ATTEMPTS:
        return False, {"error": "Too many wrong attempts. Tap 'Resend OTP' for a new code."}

    if _hash(code) != row["otp_hash"]:
        conn.execute("UPDATE otps SET attempts = attempts + 1 WHERE id = ?", (row["id"],))
        conn.commit()
        left = OTP_MAX_ATTEMPTS - (row["attempts"] + 1)
        return False, {"error": f"Incorrect OTP. {left} attempt(s) left."}


    conn.execute("UPDATE otps SET used = 1 WHERE id = ?", (row["id"],))
    conn.execute("INSERT OR IGNORE INTO users (phone, role) VALUES (?, ?)",
                 (phone, row["role"]))
    if name:
        conn.execute("UPDATE users SET name = ? WHERE phone = ?", (name, phone))
    if row["role"] == "rider":
        # A rider who just signed in is online and can be assigned orders.
        conn.execute(
            "UPDATE riders SET is_online = 1, last_seen = ? WHERE phone = ?",
            (datetime.now().isoformat(), phone))
    token = secrets.token_urlsafe(32)
    conn.execute("INSERT INTO sessions (token, phone, role) VALUES (?, ?, ?)",
                 (token, phone, row["role"]))
    conn.commit()
    return True, {"phone": f"+91 {phone}", "role": row["role"], "token": token}
