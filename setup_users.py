"""Add linked pharmacies and riders (or reset their passwords).

    python setup_users.py

A small menu lets you add as many pharmacies and riders as the pilot
needs, one at a time. Every pharmacy gets its own login plus its shop
name, address and map pin -- new customer orders are then proposed to
all of them. Passwords are typed hidden, stored only as hashes, and
never written to any file. Running this again with the same username
updates that shop / resets that password; there are no default
passwords anywhere.

Customers sign themselves up in the app - they are never created here.
Until a paid SMS provider makes real OTP possible, a customer who forgets
their password is reset by the owner, from the menu or directly:

    python setup_users.py reset-customer 98XXXXXXXX
"""

from __future__ import annotations

import getpass
import sys

from app.auth import (create_or_update_pharmacy, create_or_update_user,
                      reset_customer_password)
from app.config import Config
from app.db import connect, init_db
from app.orders import ValidationError, normalize_phone, valid_coordinates


def ask_text(label: str, default: str = "") -> str:
    while True:
        value = input(f"  {label}{f' [{default}]' if default else ''}: ").strip() or default
        if value:
            return value
        print("  This is required.")


def ask_password() -> str:
    while True:
        password = getpass.getpass("  Password (at least 8 characters, hidden): ")
        if len(password) < 8:
            print("  Too short, try again.")
            continue
        if password != getpass.getpass("  Repeat password: "):
            print("  Passwords did not match, try again.")
            continue
        return password


def ask_coordinates() -> tuple[float, float]:
    print("  Shop map pin: open Google Maps, long-press (phone) or right-click")
    print("  (computer) on the shop, and copy the numbers it shows,")
    print("  for example: 28.8955, 76.6066")
    while True:
        raw = input("  Shop coordinates (lat, lng): ").strip()
        parts = [p.strip() for p in raw.replace(";", ",").split(",") if p.strip()]
        try:
            if len(parts) != 2:
                raise ValidationError("need two numbers")
            return valid_coordinates(parts[0], parts[1])
        except ValidationError:
            print("  That does not look like a map location. Example: 28.8955, 76.6066")


def add_pharmacy(conn) -> None:
    print("\nAdd a pharmacy (same username again = update shop / reset password)")
    shop_name = ask_text("Shop name")
    address = ask_text("Shop address")
    lat, lng = ask_coordinates()
    owner = ask_text("Owner name", shop_name)
    username = ask_text("Login username for this shop")
    password = ask_password()
    create_or_update_pharmacy(conn, username, password, owner,
                              shop_name, address, lat, lng)
    print(f"Saved pharmacy: {shop_name} (login: {username.strip().lower()})")


def add_rider(conn) -> None:
    print("\nAdd a rider (same username again = reset password)")
    name = ask_text("Rider name")
    username = ask_text("Login username for this rider")
    password = ask_password()
    create_or_update_user(conn, username, password, "rider", name)
    print(f"Saved rider: {name} (login: {username.strip().lower()})")


def reset_customer(conn, mobile: str = "") -> None:
    print("\nReset a customer password (their old sessions are signed out)")
    mobile = normalize_phone(mobile or ask_text("Customer mobile number"))
    password = ask_password()
    name = reset_customer_password(conn, mobile, password)
    print(f"Password reset for {name} ({mobile}). Tell them the new password"
          " yourself - MediNearby never sends it anywhere.")


def list_accounts(conn) -> None:
    shops = conn.execute(
        "SELECT p.shop_name, p.address, u.username FROM pharmacies p"
        " JOIN users u ON u.id = p.user_id ORDER BY p.shop_name").fetchall()
    riders = conn.execute(
        "SELECT display_name, username FROM users WHERE role = 'rider'"
        " ORDER BY display_name").fetchall()
    print(f"\nLinked pharmacies ({len(shops)}):")
    for s in shops:
        print(f"  - {s['shop_name']} - {s['address']} (login: {s['username']})")
    if not shops:
        print("  (none yet - customers cannot order until one is added)")
    print(f"Riders ({len(riders)}):")
    for r in riders:
        print(f"  - {r['display_name']} (login: {r['username']})")
    if not riders:
        print("  (none yet)")
    customers = conn.execute(
        "SELECT COUNT(*) AS n FROM users WHERE role = 'customer'").fetchone()["n"]
    print(f"Customers signed up in the app: {customers}")


def main() -> int:
    config = Config.from_env()
    init_db(config.database_path)
    conn = connect(config.database_path)
    try:
        if len(sys.argv) >= 2 and sys.argv[1] == "reset-customer":
            reset_customer(conn, sys.argv[2] if len(sys.argv) > 2 else "")
            return 0
        print("MediNearby setup")
        list_accounts(conn)
        while True:
            print("\n1) Add a pharmacy   2) Add a rider   3) List accounts\n"
                  "4) Reset a customer password   5) Done")
            choice = input("Choose 1-5: ").strip()
            try:
                if choice == "1":
                    add_pharmacy(conn)
                elif choice == "2":
                    add_rider(conn)
                elif choice == "3":
                    list_accounts(conn)
                elif choice == "4":
                    reset_customer(conn)
                elif choice == "5":
                    break
                else:
                    print("Please type 1, 2, 3, 4 or 5.")
            except ValueError as exc:
                print(f"Not saved: {exc}")
        list_accounts(conn)
    finally:
        conn.close()
    print("\nDone. Start the app with:  python run.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
