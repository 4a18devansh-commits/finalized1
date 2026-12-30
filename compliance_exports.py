import hashlib
import hmac
import json
import os
import urllib.request
from datetime import datetime, timezone
from flask import Blueprint, Response, jsonify, request
from admin_auth import require_admin_auth
from db_layer import IS_POSTGRES, get_conn, log_audit

compliance_bp = Blueprint("compliance_bp", __name__, url_prefix="/api/compliance")


@compliance_bp.get("/export.ndjson")
@require_admin_auth
def export_ndjson():
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("""
            SELECT id, account_id, storage_key, size_bytes, is_blank, timezone, created_at
            FROM screenshots
            WHERE deleted_at IS NULL
            ORDER BY id DESC
        """)
        cols = ["id", "account_id", "storage_key", "size_bytes", "is_blank", "timezone", "created_at"]
        lines = [json.dumps(dict(zip(cols, row))) for row in cur.fetchall()]
    finally:
        conn.close()

    return Response("\n".join(lines) + ("\n" if lines else ""), mimetype="application/x-ndjson")


@compliance_bp.post("/erase-account/<int:account_id>")
@require_admin_auth
def erase_account(account_id: int):
    now = datetime.now(timezone.utc).isoformat()
    ph = "%s" if IS_POSTGRES else "?"
    conn = get_conn()
    try:
        conn.execute(
            f"UPDATE screenshots SET deleted_at = {ph}, storage_key = 'ERASED' WHERE account_id = {ph}",
            (now, account_id),
        )
        conn.execute(
            f"UPDATE accounts SET deleted_at = {ph}, status = 'erased', name = 'ERASED' WHERE id = {ph}",
            (now, account_id),
        )
        conn.commit()
    finally:
        conn.close()

    actor = request.headers.get("X-Admin-User", "admin")
    log_audit(actor, "gdpr_erasure", f"account:{account_id}")
    return jsonify({"status": "erased", "account_id": account_id, "erased_at": now})


def send_signed_webhook(url: str, event: str, data: dict) -> bool:
    secret = os.environ.get("WEBHOOK_SIGNING_SECRET", "").encode("utf-8")
    body = json.dumps({"event": event, "data": data, "ts": datetime.now(timezone.utc).isoformat()}).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if secret:
        sig = hmac.new(secret, body, hashlib.sha256).hexdigest()
        headers["X-TeamPulse-Signature"] = f"sha256={sig}"

    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=10) as resp:
        return 200 <= resp.status < 300
