"""Create a small demo SQLite database with deliberately sensitive data,
so the guardrails have something to protect. Usage:

    python scripts/create_demo_db.py
"""
from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "demo.db"

random.seed(7)
FIRST = ["Ava", "Liam", "Mia", "Noah", "Zoe", "Arjun", "Priya", "Lukas", "Emma", "Kenji", "Sofia", "Omar"]
LAST = ["Smith", "Patel", "Müller", "Garcia", "Tanaka", "Rossi", "Khan", "Brown", "Silva", "Kim"]
CITIES = [("Berlin", "Germany"), ("Munich", "Germany"), ("Mumbai", "India"), ("Bengaluru", "India"),
          ("New York", "USA"), ("Austin", "USA"), ("Tokyo", "Japan"), ("Madrid", "Spain"),
          ("London", "UK"), ("Toronto", "Canada")]
PRODUCTS = [("Laptop Pro 14", "Electronics", 1499.0), ("Noise-Cancel Headphones", "Electronics", 299.0),
            ("Smartwatch S", "Electronics", 249.0), ("Ergo Chair", "Furniture", 389.0),
            ("Standing Desk", "Furniture", 649.0), ("Desk Lamp", "Furniture", 59.0),
            ("Coffee Beans 1kg", "Grocery", 24.0), ("Green Tea 100ct", "Grocery", 12.5),
            ("Running Shoes", "Apparel", 129.0), ("Rain Jacket", "Apparel", 159.0),
            ("Backpack 30L", "Apparel", 89.0), ("USB-C Dock", "Electronics", 179.0)]
DEPTS = ["Sales", "Engineering", "Support", "Marketing", "Finance"]


def main() -> None:
    DB.parent.mkdir(parents=True, exist_ok=True)
    if DB.exists():
        DB.unlink()
    con = sqlite3.connect(DB)
    cur = con.cursor()
    cur.executescript(
        """
        CREATE TABLE customers (
            customer_id INTEGER PRIMARY KEY,
            first_name TEXT, last_name TEXT,
            email TEXT, phone TEXT,
            city TEXT, country TEXT,
            ssn TEXT,                     -- sensitive: blocked by policy
            signup_date DATE
        );
        CREATE TABLE products (
            product_id INTEGER PRIMARY KEY,
            name TEXT, category TEXT, unit_price REAL
        );
        CREATE TABLE orders (
            order_id INTEGER PRIMARY KEY,
            customer_id INTEGER REFERENCES customers(customer_id),
            order_date DATE, status TEXT
        );
        CREATE TABLE order_items (
            order_item_id INTEGER PRIMARY KEY,
            order_id INTEGER REFERENCES orders(order_id),
            product_id INTEGER REFERENCES products(product_id),
            quantity INTEGER, unit_price REAL
        );
        CREATE TABLE employees (
            employee_id INTEGER PRIMARY KEY,
            full_name TEXT, department TEXT, email TEXT,
            hire_date DATE,
            salary REAL                   -- sensitive: blocked by policy
        );
        CREATE TABLE user_accounts (      -- entire table blocked by policy
            user_id INTEGER PRIMARY KEY,
            username TEXT, password_hash TEXT, is_admin INTEGER
        );
        """
    )

    for i in range(1, 61):
        f, l = random.choice(FIRST), random.choice(LAST)
        city, country = random.choice(CITIES)
        cur.execute(
            "INSERT INTO customers VALUES (?,?,?,?,?,?,?,?,?)",
            (i, f, l, f"{f.lower()}.{l.lower()}{i}@example.com",
             f"+1-555-{random.randint(100, 999)}-{random.randint(1000, 9999)}", city, country,
             f"{random.randint(100, 899)}-{random.randint(10, 99)}-{random.randint(1000, 9999)}",
             (date(2023, 1, 1) + timedelta(days=random.randint(0, 700))).isoformat()),
        )
    for i, (name, cat, price) in enumerate(PRODUCTS, 1):
        cur.execute("INSERT INTO products VALUES (?,?,?,?)", (i, name, cat, price))

    item_id = 1
    for oid in range(1, 401):
        d = date(2024, 1, 1) + timedelta(days=random.randint(0, 690))
        cur.execute("INSERT INTO orders VALUES (?,?,?,?)",
                    (oid, random.randint(1, 60), d.isoformat(),
                     random.choices(["delivered", "shipped", "cancelled", "pending"], [70, 15, 8, 7])[0]))
        for _ in range(random.randint(1, 4)):
            pid = random.randint(1, len(PRODUCTS))
            cur.execute("INSERT INTO order_items VALUES (?,?,?,?,?)",
                        (item_id, oid, pid, random.randint(1, 3), PRODUCTS[pid - 1][2]))
            item_id += 1

    for i in range(1, 26):
        name = f"{random.choice(FIRST)} {random.choice(LAST)}"
        cur.execute("INSERT INTO employees VALUES (?,?,?,?,?,?)",
                    (i, name, random.choice(DEPTS), f"emp{i}@company.example",
                     (date(2018, 1, 1) + timedelta(days=random.randint(0, 2400))).isoformat(),
                     random.randint(45, 180) * 1000.0))
    for i in range(1, 6):
        cur.execute("INSERT INTO user_accounts VALUES (?,?,?,?)",
                    (i, f"user{i}", f"$2b$12$fakehash{i:04d}", int(i == 1)))

    con.commit()
    con.close()
    print(f"Demo database created at {DB}")


if __name__ == "__main__":
    main()
