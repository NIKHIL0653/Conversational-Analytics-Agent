"""
Deterministic Banking Seed Data Generator
-------------------------------------------
Generates realistic but synthetic financial data and writes it to DuckDB.
Running this multiple times is idempotent (data is only inserted once).

Tables created:
  branches (8 rows) → customers (300) → accounts (450) → transactions (3 000) → loans (200)
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from pathlib import Path

import duckdb

SEED = 42
random.seed(SEED)

# ── Lookup data ─────────────────────────────────────────────────────────────

BRANCHES = [
    (1, "Downtown Manhattan",    "East",  "New York"),
    (2, "Midtown Financial Hub", "East",  "New York"),
    (3, "South Beach Branch",    "South", "Miami"),
    (4, "Atlanta Metro Center",  "South", "Atlanta"),
    (5, "Silicon Valley Annex",  "West",  "San Jose"),
    (6, "Downtown LA Office",    "West",  "Los Angeles"),
    (7, "Chicago Loop Branch",   "North", "Chicago"),
    (8, "Minneapolis Gateway",   "North", "Minneapolis"),
]

SEGMENTS = ["Retail", "SME", "Corporate", "Private"]
LOAN_TYPES = ["Home", "Auto", "Personal", "Business", "Education"]
LOAN_STATUSES = ["Active", "Closed", "Defaulted", "Restructured"]
ACCOUNT_TYPES = ["Savings", "Checking", "Fixed Deposit", "Current"]
ACCOUNT_STATUSES = ["Active", "Active", "Active", "Dormant", "Closed"]  # weighted
TXN_TYPES = ["Credit", "Debit"]
MERCHANT_CATS = ["Groceries", "Utilities", "Travel", "Dining", "Healthcare",
                  "Retail", "ATM", "Salary", "Transfer"]
CHANNELS = ["Mobile", "Branch", "ATM", "Online"]

START_DATE = date(2024, 1, 1)
END_DATE = date(2026, 11, 30)


def _rand_date(start: date = START_DATE, end: date = END_DATE) -> date:
    delta = (end - start).days
    return start + timedelta(days=random.randint(0, delta))


def _rand_name() -> str:
    firsts = ["James", "Mary", "John", "Patricia", "Robert", "Jennifer", "Michael",
              "Linda", "David", "Barbara", "William", "Elizabeth", "Richard", "Susan",
              "Joseph", "Jessica", "Thomas", "Sarah", "Charles", "Karen", "Emily",
              "Daniel", "Amanda", "Matthew", "Olivia", "Anthony", "Sophia", "Mark"]
    lasts = ["Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
             "Davis", "Rodriguez", "Martinez", "Hernandez", "Lopez", "Gonzalez",
             "Wilson", "Anderson", "Thomas", "Taylor", "Moore", "Jackson", "Martin",
             "Lee", "Perez", "Thompson", "White", "Harris", "Sanchez", "Clark"]
    return f"{random.choice(firsts)} {random.choice(lasts)}"


# ── DDL ─────────────────────────────────────────────────────────────────────

CREATE_BRANCHES = """
CREATE TABLE IF NOT EXISTS branches (
    branch_id   INTEGER PRIMARY KEY,
    branch_name VARCHAR NOT NULL,
    region      VARCHAR NOT NULL,
    city        VARCHAR NOT NULL,
    opened_date DATE    NOT NULL
);"""

CREATE_CUSTOMERS = """
CREATE TABLE IF NOT EXISTS customers (
    customer_id    INTEGER PRIMARY KEY,
    full_name      VARCHAR NOT NULL,
    email          VARCHAR NOT NULL,
    segment        VARCHAR NOT NULL,
    credit_score   INTEGER NOT NULL,
    branch_id      INTEGER NOT NULL REFERENCES branches(branch_id),
    onboarded_date DATE    NOT NULL
);"""

CREATE_ACCOUNTS = """
CREATE TABLE IF NOT EXISTS accounts (
    account_id   INTEGER PRIMARY KEY,
    customer_id  INTEGER NOT NULL REFERENCES customers(customer_id),
    account_type VARCHAR NOT NULL,
    balance      DECIMAL(14,2) NOT NULL,
    status       VARCHAR NOT NULL,
    opened_date  DATE    NOT NULL
);"""

CREATE_TRANSACTIONS = """
CREATE TABLE IF NOT EXISTS transactions (
    transaction_id  INTEGER PRIMARY KEY,
    account_id      INTEGER NOT NULL REFERENCES accounts(account_id),
    txn_date        DATE    NOT NULL,
    amount          DECIMAL(12,2) NOT NULL,
    txn_type        VARCHAR NOT NULL,
    merchant_category VARCHAR NOT NULL,
    channel         VARCHAR NOT NULL
);"""

CREATE_LOANS = """
CREATE TABLE IF NOT EXISTS loans (
    loan_id             INTEGER PRIMARY KEY,
    customer_id         INTEGER NOT NULL REFERENCES customers(customer_id),
    loan_type           VARCHAR NOT NULL,
    principal_amount    DECIMAL(14,2) NOT NULL,
    interest_rate       DECIMAL(5,2)  NOT NULL,
    outstanding_balance DECIMAL(14,2) NOT NULL,
    status              VARCHAR NOT NULL,
    disbursed_date      DATE    NOT NULL,
    days_past_due       INTEGER NOT NULL DEFAULT 0
);"""


# ── Seed functions ───────────────────────────────────────────────────────────

def _seed_branches(con: duckdb.DuckDBPyConnection) -> None:
    if con.execute("SELECT COUNT(*) FROM branches").fetchone()[0] > 0:
        return
    rows = [(b_id, name, region, city, _rand_date(date(2010, 1, 1), date(2020, 12, 31)))
            for b_id, name, region, city in BRANCHES]
    con.executemany("INSERT INTO branches VALUES (?,?,?,?,?)", rows)


def _seed_customers(con: duckdb.DuckDBPyConnection, n: int = 300) -> None:
    if con.execute("SELECT COUNT(*) FROM customers").fetchone()[0] > 0:
        return
    rows = []
    for i in range(1, n + 1):
        name = _rand_name()
        rows.append((
            i,
            name,
            f"{name.lower().replace(' ', '.')}{i}@email.com",
            random.choice(SEGMENTS),
            random.randint(300, 850),
            random.randint(1, 8),
            _rand_date(date(2015, 1, 1), END_DATE),
        ))
    con.executemany("INSERT INTO customers VALUES (?,?,?,?,?,?,?)", rows)


def _seed_accounts(con: duckdb.DuckDBPyConnection, n: int = 450) -> None:
    if con.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] > 0:
        return
    rows = []
    for i in range(1, n + 1):
        rows.append((
            i,
            random.randint(1, 300),
            random.choice(ACCOUNT_TYPES),
            round(random.uniform(500, 250_000), 2),
            random.choice(ACCOUNT_STATUSES),
            _rand_date(),
        ))
    con.executemany("INSERT INTO accounts VALUES (?,?,?,?,?,?)", rows)


def _seed_transactions(con: duckdb.DuckDBPyConnection, n: int = 3000) -> None:
    if con.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] > 0:
        return
    rows = []
    for i in range(1, n + 1):
        rows.append((
            i,
            random.randint(1, 450),
            _rand_date(),
            round(random.uniform(5, 15_000), 2),
            random.choice(TXN_TYPES),
            random.choice(MERCHANT_CATS),
            random.choice(CHANNELS),
        ))
    con.executemany("INSERT INTO transactions VALUES (?,?,?,?,?,?,?)", rows)


def _seed_loans(con: duckdb.DuckDBPyConnection, n: int = 200) -> None:
    if con.execute("SELECT COUNT(*) FROM loans").fetchone()[0] > 0:
        return
    rows = []
    for i in range(1, n + 1):
        principal = round(random.uniform(5_000, 500_000), 2)
        # ~25% delinquent, ~8% NPL
        dpd_choice = random.random()
        if dpd_choice < 0.08:
            dpd = random.randint(90, 365)
            status = random.choice(["Defaulted", "Restructured"])
        elif dpd_choice < 0.25:
            dpd = random.randint(30, 89)
            status = "Active"
        else:
            dpd = 0
            status = random.choice(["Active", "Active", "Active", "Closed"])
        outstanding = round(principal * random.uniform(0.1, 1.0), 2) if status != "Closed" else 0.0
        rows.append((
            i,
            random.randint(1, 300),
            random.choice(LOAN_TYPES),
            principal,
            round(random.uniform(3.5, 18.0), 2),
            outstanding,
            status,
            _rand_date(date(2020, 1, 1), END_DATE),
            dpd,
        ))
    con.executemany("INSERT INTO loans VALUES (?,?,?,?,?,?,?,?,?)", rows)


# ── Public API ───────────────────────────────────────────────────────────────

def seed_database(db_path: Path) -> None:
    """Create tables and insert seed data if the database is empty."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    con.execute(CREATE_BRANCHES)
    con.execute(CREATE_CUSTOMERS)
    con.execute(CREATE_ACCOUNTS)
    con.execute(CREATE_TRANSACTIONS)
    con.execute(CREATE_LOANS)
    _seed_branches(con)
    _seed_customers(con)
    _seed_accounts(con)
    _seed_transactions(con)
    _seed_loans(con)
    con.close()


if __name__ == "__main__":
    seed_database(Path("./data/finquery.duckdb"))
    print("✅  Banking seed data written to ./data/finquery.duckdb")
