"""TEST-ONLY demo helper - server shell only, never a web page.

    python demo_order.py list
    python demo_order.py countdown MN-ABC123 60
    python demo_order.py backdate  MN-ABC123 50

A live pharmacy demo cannot wait 40 minutes, so the owner - who already
has shell access to the server - can move ONE of his own test orders'
stored timestamps backwards and then watch the real screens react:

- ``countdown CODE 60``: 60 seconds stay on the delivery countdown, so
  everyone watching sees it tick to 00:00 and turn into "Delayed by".
  The order must already be accepted (a still-searching order that old
  would honestly time out instead, and this script refuses it).
- ``backdate CODE 50``: move an order 50 minutes into the past, e.g. an
  accepted order shows "Delayed by 10 min", or a still-searching order
  backdated past the search window closes as "No pharmacy accepted in
  time" on the next screen refresh.

Nothing here is reachable from the website: no route, no button, no
public fake data. It only edits timestamps of an order code typed in the
shell, after a confirmation, and prints what it did. Never use it on a
real customer's order - the delay shown would stop being the truth.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

from app.config import Config
from app.db import connect, init_db
from app.orders import ACTIVE_STATUSES
from app.utils import iso, utcnow


def _parse(value):
    moment = datetime.fromisoformat(str(value))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _shift(conn, order, delta: timedelta) -> None:
    """Move every stored timestamp of this one order by the same delta,
    so the order's own history stays in the right order."""
    for column in ("created_at", "updated_at", "rider_location_at",
                   "cancelled_at", "delivery_failed_at", "rebroadcast_at"):
        if order[column]:
            conn.execute(
                f"UPDATE orders SET {column} = ? WHERE id = ?",
                (iso(_parse(order[column]) + delta), order["id"]))
    for event in conn.execute(
            "SELECT id, created_at FROM order_events WHERE order_id = ?",
            (order["id"],)).fetchall():
        conn.execute("UPDATE order_events SET created_at = ? WHERE id = ?",
                     (iso(_parse(event["created_at"]) + delta), event["id"]))
    for table, columns in (("order_verifications",
                            ("submitted_at", "accepted_at", "state_since_at")),
                           ("order_verification_items", ("scanned_at",))):
        for row in conn.execute(f"SELECT * FROM {table} WHERE order_id = ?",
                                (order["id"],)).fetchall():
            for column in columns:
                if row[column]:
                    conn.execute(
                        f"UPDATE {table} SET {column} = ? WHERE order_id = ?"
                        + (" AND id = ?" if table.endswith("items") else ""),
                        (iso(_parse(row[column]) + delta), order["id"])
                        + ((row["id"],) if table.endswith("items") else ()))
    conn.commit()


def main() -> int:
    config = Config.from_env()
    init_db(config.database_path)
    conn = connect(config.database_path)
    args = sys.argv[1:]
    try:
        if not args or args[0] == "list":
            rows = conn.execute(
                "SELECT public_code, status, created_at, customer_name"
                " FROM orders ORDER BY id DESC LIMIT 15").fetchall()
            print("Latest orders (use the code of YOUR OWN test order):")
            for row in rows or []:
                print(f"  {row['public_code']}  {row['status']:<24}"
                      f" {row['created_at']}  {row['customer_name']}")
            if not rows:
                print("  (none yet - place a test order first)")
            return 0
        if len(args) != 3 or args[0] not in ("countdown", "backdate"):
            print(__doc__)
            return 2
        command, code = args[0], args[1].strip().upper()
        try:
            amount = int(args[2])
            if amount <= 0:
                raise ValueError
        except ValueError:
            print("The last number must be positive (seconds for countdown,"
                  " minutes for backdate).")
            return 2
        order = conn.execute("SELECT * FROM orders WHERE public_code = ?",
                             (code,)).fetchone()
        if order is None:
            print(f"No order {code}. Run:  python demo_order.py list")
            return 2
        if order["status"] not in ACTIVE_STATUSES:
            print(f"{code} is {order['status']} - only an active test order"
                  " can be moved.")
            return 2
        if command == "countdown":
            wanted_created = utcnow() - timedelta(
                minutes=config.delivery_estimate_minutes,
                seconds=-amount)
            delta = wanted_created - _parse(order["created_at"])
            age_minutes = (utcnow() - wanted_created).total_seconds() / 60
            if (order["status"] == "SEARCHING"
                    and age_minutes >= config.search_timeout_minutes):
                print("This order is still SEARCHING: that old, it would"
                      " close as 'No pharmacy accepted in time' instead of"
                      " showing the countdown. Accept it in the pharmacy"
                      " console first, then run this again.")
                return 2
            what = (f"leave {amount} seconds on the countdown of {code}"
                    f" ({order['status']})")
        else:
            delta = -timedelta(minutes=amount)
            what = f"move {code} ({order['status']}) {amount} minutes into the past"
        print(f"TEST ONLY. This will {what}.")
        if input("Is this your own test order? Type yes: ").strip().lower() != "yes":
            print("Nothing changed.")
            return 1
        _shift(conn, order, delta)
        print("Done. Refresh / watch the customer tracking screen - it"
              " updates by itself every few seconds.")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
