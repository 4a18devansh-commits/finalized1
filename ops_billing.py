import os
from datetime import datetime, timezone
from flask import Blueprint, Flask, jsonify, request
from db_layer import IS_POSTGRES, get_conn

ops_bp = Blueprint("ops_bp", __name__)

PLAN_LIMITS = {
    "free": {"max_seats": 3, "quota_bytes": 250 * 1024 * 1024, "retention_days": 7},
    "starter": {"max_seats": 15, "quota_bytes": 5 * 1024 * 1024 * 1024, "retention_days": 30},
    "pro": {"max_seats": 50, "quota_bytes": 25 * 1024 * 1024 * 1024, "retention_days": 90},
    "enterprise": {"max_seats": 500, "quota_bytes": 250 * 1024 * 1024 * 1024, "retention_days": 365},
}

PROBE_PATHS = {"/.env", "/wp-admin", "/wp-login.php", "/phpinfo.php", "/xmlrpc.php"}


def init_ops_middleware(app: Flask) -> None:
    app_version = os.environ.get("APP_VERSION", "v5.1.0")
    maintenance = os.environ.get("MAINTENANCE_MODE", "").lower() == "true"

    @app.before_request
    def guard_requests():
        if request.path in PROBE_PATHS:
            return jsonify({"error": "Not found", "code": 404}), 404
        if maintenance and request.path not in {"/healthz", "/readyz"}:
            return (
                jsonify({"error": "Service temporarily under maintenance", "code": 503}),
                503,
                {"Retry-After": "120"},
            )

    @app.after_request
    def attach_version(response):
        response.headers["X-App-Version"] = app_version
        return response


def evaluate_quota(used_bytes: int, plan: str = "free") -> dict:
    limits = PLAN_LIMITS.get(plan, PLAN_LIMITS["free"])
    quota = limits["quota_bytes"]
    pct = round((used_bytes / quota) * 100, 1) if quota else 100.0
    level = "exceeded" if pct >= 100 else "critical" if pct >= 95 else "warning" if pct >= 80 else "ok"
    return {"plan": plan, "used_bytes": used_bytes, "quota_bytes": quota, "percent": pct, "status": level}


@ops_bp.get("/readyz")
def readyz():
    try:
        conn = get_conn()
        try:
            cur = conn.cursor()
            cur.execute("SELECT 1")
            cur.fetchone()
        finally:
            conn.close()
        return jsonify({"status": "ready", "db": "ok", "ts": datetime.now(timezone.utc).isoformat()}), 200
    except Exception as exc:
        return jsonify({"status": "not_ready", "db": "error", "detail": str(exc)}), 503


@ops_bp.get("/api/ops/plans")
def list_plans():
    return jsonify(PLAN_LIMITS)


@ops_bp.get("/api/ops/quota/<int:account_id>")
def account_quota(account_id: int):
    plan = request.args.get("plan", "free")
    ph = "%s" if IS_POSTGRES else "?"
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            f"SELECT COALESCE(SUM(size_bytes), 0) FROM screenshots WHERE account_id = {ph} AND deleted_at IS NULL",
            (account_id,),
        )
        used = int(cur.fetchone()[0] or 0)
    finally:
        conn.close()
    return jsonify({"account_id": account_id, **evaluate_quota(used, plan)})
