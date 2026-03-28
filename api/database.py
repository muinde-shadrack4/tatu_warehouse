"""
api/database.py
Pure Python sqlite3 wrapper.
Creates all tables on first run — no separate migration needed.
"""
import sqlite3
import os
from api.config import DB_PATH


def get_conn():
    """Return a sqlite3 connection with row_factory set to dict-like rows."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row          # rows behave like dicts
    conn.execute('PRAGMA journal_mode=WAL') # better concurrency
    conn.execute('PRAGMA foreign_keys=ON')
    return conn


def query(sql, params=()):
    """SELECT — returns list of dicts. O(n) result rows."""
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


def query_one(sql, params=()):
    """SELECT returning first row as dict or None."""
    with get_conn() as conn:
        row = conn.execute(sql, params).fetchone()
        return dict(row) if row else None


def execute(sql, params=()):
    """INSERT / UPDATE / DELETE — returns lastrowid."""
    with get_conn() as conn:
        cur = conn.execute(sql, params)
        conn.commit()
        return cur.lastrowid


def scalar(sql, params=()):
    """Return a single value (e.g. COUNT)."""
    row = query_one(sql, params)
    return list(row.values())[0] if row else None


def init_db():
    """
    Create all tables if they don't exist.
    Safe to call on every startup — uses IF NOT EXISTS.
    """
    with get_conn() as conn:
        conn.executescript("""
        -- ── USERS (admin + employees login) ─────────────────
        CREATE TABLE IF NOT EXISTS users (
            id           TEXT PRIMARY KEY,
            username     TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            salt         TEXT NOT NULL,
            role         TEXT NOT NULL DEFAULT 'employee',
            employee_id  TEXT,
            created_at   TEXT NOT NULL DEFAULT (datetime('now'))
        );

        -- ── SESSIONS ─────────────────────────────────────────
        CREATE TABLE IF NOT EXISTS sessions (
            token        TEXT PRIMARY KEY,
            user_id      TEXT NOT NULL,
            role         TEXT NOT NULL,
            employee_id  TEXT,
            expires_at   TEXT NOT NULL,
            created_at   TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );

        -- ── INVENTORY ────────────────────────────────────────
        CREATE TABLE IF NOT EXISTS inventory (
            id                  TEXT PRIMARY KEY,
            sku                 TEXT NOT NULL UNIQUE,
            name                TEXT NOT NULL,
            category            TEXT NOT NULL DEFAULT 'General',
            bin_location        TEXT NOT NULL DEFAULT 'A-01',
            quantity            INTEGER NOT NULL DEFAULT 0,
            restock_threshold   INTEGER NOT NULL DEFAULT 10,
            unit_price          REAL NOT NULL DEFAULT 0.0,
            supplier            TEXT NOT NULL DEFAULT '',
            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
        );

        -- ── ORDERS ───────────────────────────────────────────
        CREATE TABLE IF NOT EXISTS orders (
            id                  TEXT PRIMARY KEY,
            order_id            TEXT NOT NULL UNIQUE,
            order_type          TEXT NOT NULL DEFAULT 'outbound',
            party               TEXT NOT NULL DEFAULT '',
            items_description   TEXT NOT NULL DEFAULT '',
            value               REAL NOT NULL DEFAULT 0.0,
            status              TEXT NOT NULL DEFAULT 'pending',
            auto_receipt        INTEGER NOT NULL DEFAULT 1,
            receipt_id          TEXT,
            created_at          TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at          TEXT NOT NULL DEFAULT (datetime('now'))
        );

        -- ── RECEIPTS ─────────────────────────────────────────
        CREATE TABLE IF NOT EXISTS receipts (
            id                  TEXT PRIMARY KEY,
            receipt_id          TEXT NOT NULL UNIQUE,
            order_id            TEXT NOT NULL DEFAULT '',
            party               TEXT NOT NULL DEFAULT '',
            items_description   TEXT NOT NULL DEFAULT '',
            amount              REAL NOT NULL DEFAULT 0.0,
            order_type          TEXT NOT NULL DEFAULT 'outbound',
            issued_at           TEXT NOT NULL DEFAULT (datetime('now'))
        );

        -- ── EMPLOYEES ────────────────────────────────────────
        CREATE TABLE IF NOT EXISTS employees (
            id              TEXT PRIMARY KEY,
            employee_code   TEXT NOT NULL UNIQUE,
            name            TEXT NOT NULL,
            role            TEXT NOT NULL DEFAULT 'Warehouse Worker',
            bay             TEXT NOT NULL DEFAULT '',
            hourly_rate     REAL NOT NULL DEFAULT 250.0,
            shift           TEXT NOT NULL DEFAULT 'Day (06:00-14:00)',
            phone           TEXT NOT NULL DEFAULT '',
            national_id     TEXT NOT NULL DEFAULT '',
            created_at      TEXT NOT NULL DEFAULT (datetime('now'))
        );

        -- ── ATTENDANCE ───────────────────────────────────────
        CREATE TABLE IF NOT EXISTS attendance (
            id           TEXT PRIMARY KEY,
            employee_id  TEXT NOT NULL,
            name         TEXT NOT NULL DEFAULT '',
            role         TEXT NOT NULL DEFAULT '',
            clock_in     TEXT NOT NULL,
            clock_out    TEXT,
            hours        REAL,
            date         TEXT NOT NULL,
            FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
        );

        -- ── SUPPLIERS ────────────────────────────────────────
        CREATE TABLE IF NOT EXISTS suppliers (
            id              TEXT PRIMARY KEY,
            company_name    TEXT NOT NULL,
            contact_person  TEXT NOT NULL DEFAULT '',
            email           TEXT NOT NULL DEFAULT '',
            phone           TEXT NOT NULL DEFAULT '',
            category        TEXT NOT NULL DEFAULT 'General',
            created_at      TEXT NOT NULL DEFAULT (datetime('now'))
        );

        -- ── ACTIVITY LOG (ring buffer) ────────────────────────
        CREATE TABLE IF NOT EXISTS activity_log (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            message    TEXT NOT NULL,
            color      TEXT NOT NULL DEFAULT 'accent',
            timestamp  TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """)
        conn.commit()

        # Create default admin account if none exists
        _seed_admin(conn)


def _seed_admin(conn):
    """Create default admin if no admin user exists."""
    from api.auth import hash_password
    import uuid

    row = conn.execute("SELECT id FROM users WHERE role='admin' LIMIT 1").fetchone()
    if row:
        return  # admin already exists

    uid       = str(uuid.uuid4())
    salt, pw  = hash_password('admin123')  # default password
    conn.execute(
        "INSERT INTO users (id, username, password_hash, salt, role) VALUES (?,?,?,?,?)",
        (uid, 'admin', pw, salt, 'admin')
    )
    conn.commit()
    print("✓ Default admin created — username: admin  password: admin123")
    print("  IMPORTANT: Change this password after first login!")