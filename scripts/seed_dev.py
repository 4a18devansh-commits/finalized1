from datetime import datetime, timezone
from db_layer import IS_POSTGRES, get_conn, init_db


def main():
    init_db()
    ph = "%s" if IS_POSTGRES else "?"
    now = datetime.now(timezone.utc).isoformat()
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            f"INSERT INTO accounts (name, status, validity_date) VALUES ({ph}, {ph}, {ph})",
            ("Demo Workspace", "active", "2027-12-31"),
        )
        cur.execute(
            f"""
            INSERT INTO screenshots (account_id, storage_key, size_bytes, is_blank, timezone, created_at)
            VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph})
            """,
            (1, "shots/demo.webp", 48210, False if IS_POSTGRES else 0, "Asia/Kolkata", now),
        )
        conn.commit()
    finally:
        conn.close()
    print("Seeded demo account and screenshot.")


if __name__ == "__main__":
    main()
