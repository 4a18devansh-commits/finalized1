import csv
import io
from flask import Blueprint, Response, jsonify, request
from admin_auth import require_admin_auth
from db_layer import extend_validity_days, get_conn, log_audit

admin_bp = Blueprint("admin_bp", __name__, url_prefix="/api/admin")


@admin_bp.get("/kpis")
@require_admin_auth
def kpis():
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM accounts WHERE deleted_at IS NULL AND status = 'active'")
        active_accounts = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM accounts WHERE deleted_at IS NULL AND status != 'active'")
        suspended_accounts = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*), COALESCE(SUM(size_bytes), 0) FROM screenshots WHERE deleted_at IS NULL")
        shot_count, total_bytes = cur.fetchone()
        return jsonify({
            "active_accounts": active_accounts,
            "suspended_accounts": suspended_accounts,
            "total_screenshots": shot_count,
            "storage_bytes": total_bytes,
        })
    finally:
        conn.close()


@admin_bp.post("/accounts/<int:account_id>/extend")
@require_admin_auth
def extend_account(account_id: int):
    days = int((request.get_json(silent=True) or {}).get("days", 30))
    new_date = extend_validity_days(account_id, days=days)
    actor = request.headers.get("X-Admin-User", "admin")
    log_audit(actor, f"extend_{days}d", f"account:{account_id}->{new_date}")
    return jsonify({"account_id": account_id, "validity_date": new_date})


@admin_bp.get("/export.csv")
@require_admin_auth
def export_csv():
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT id, account_id, storage_key, size_bytes, is_blank, timezone, created_at
            FROM screenshots
            WHERE deleted_at IS NULL
            ORDER BY id DESC
        """)
        rows = cur.fetchall()
    finally:
        conn.close()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "account_id", "storage_key", "size_bytes", "is_blank", "timezone", "created_at"])
    for r in rows:
        writer.writerow(list(r))

    return Response(
        buf.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=teampulse_screenshots.csv"},
    )
