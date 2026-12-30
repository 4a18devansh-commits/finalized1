import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
IS_POSTGRES = DATABASE_URL.startswith(("postgres://", "postgresql://"))


def _pg_url() -> str:
    return DATABASE_URL.replace("postgres://", "postgresql://", 1)


def get_conn():
    if IS_POSTGRES:
        import psycopg
        return psycopg.connect(_pg_url())
    db_path = Path(os.environ.get("SQLITE_PATH", "data/teampulse.db"))
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    conn = get_conn()
    try:
        cur = conn.cursor()
        if IS_POSTGRES:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id SERIAL PRIMARY KEY,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    validity_date TEXT,
                    quota_bytes BIGINT NOT NULL DEFAULT 1073741824,
                    deleted_at TEXT
                );
                CREATE TABLE IF NOT EXISTS screenshots (
                    id SERIAL PRIMARY KEY,
                    account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
                    storage_key TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    is_blank BOOLEAN NOT NULL DEFAULT FALSE,
                    timezone TEXT,
                    created_at TEXT NOT NULL,
                    deleted_at TEXT
                );
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id SERIAL PRIMARY KEY,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_shots_account_created ON screenshots(account_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_shots_deleted ON screenshots(deleted_at);
            """)
        else:
            cur.executescript("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'active',
                    validity_date TEXT,
                    quota_bytes INTEGER NOT NULL DEFAULT 1073741824,
                    deleted_at TEXT
                );
                CREATE TABLE IF NOT EXISTS screenshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    account_id INTEGER REFERENCES accounts(id) ON DELETE CASCADE,
                    storage_key TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    is_blank INTEGER NOT NULL DEFAULT 0,
                    timezone TEXT,
                    created_at TEXT NOT NULL,
                    deleted_at TEXT
                );
                CREATE TABLE IF NOT EXISTS audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    actor TEXT NOT NULL,
                    action TEXT NOT NULL,
                    target TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_shots_account_created ON screenshots(account_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_shots_deleted ON screenshots(deleted_at);
            """)
        conn.commit()
    finally:
        conn.close()


def log_audit(actor: str, action: str, target: str = "") -> None:
    now = datetime.now(timezone.utc).isoformat()
    ph = "%s" if IS_POSTGRES else "?"
    conn = get_conn()
    try:
        conn.execute(
            f"INSERT INTO audit_logs (actor, action, target, created_at) VALUES ({ph}, {ph}, {ph}, {ph})",
            (actor, action, target, now),
        )
        conn.commit()
    finally:
        conn.close()


def extend_validity_days(account_id: int, days: int = 30) -> str:
    ph = "%s" if IS_POSTGRES else "?"
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(f"SELECT validity_date FROM accounts WHERE id = {ph} AND deleted_at IS NULL", (account_id,))
        row = cur.fetchone()
        base = datetime.now(timezone.utc).date()
        if row and row[0]:
            try:
                parsed = datetime.fromisoformat(str(row[0])[:10]).date()
                if parsed > base:
                    base = parsed
            except ValueError:
                pass
        new_date = (base + timedelta(days=days)).isoformat()
        cur.execute(f"UPDATE accounts SET validity_date = {ph} WHERE id = {ph}", (new_date, account_id))
        conn.commit()
        return new_date
    finally:
        conn.close()
