import os
from datetime import datetime, timezone
from flask import Flask, jsonify, request, send_from_directory, session

from admin_auth import require_admin_auth, verify_admin_credentials
from admin_routes import admin_bp
from compliance_exports import compliance_bp
from db_layer import IS_POSTGRES, get_conn, init_db
from edge_resilience import edge_bp, init_edge_resilience
from middleware_resilience import idempotent_upload, init_request_ids, verify_sha256_header
from ops_billing import init_ops_middleware, ops_bp
from release_guards import init_release_guards
from reliability_suite import init_reliability, reliability_bp
from security import init_security, validate_and_name_upload
from storage import StorageBackend

app = Flask(__name__, static_folder="frontend", static_url_path="")
app.secret_key = os.environ.get("SECRET_KEY", "dev-local-secret-change-in-prod")

# Initialize database, storage, middleware, and blueprints
init_db()
storage = StorageBackend()
init_security(app)
init_request_ids(app)
init_ops_middleware(app)
init_release_guards(app)
init_reliability(app)
init_edge_resilience(app)

app.register_blueprint(admin_bp)
app.register_blueprint(compliance_bp)
app.register_blueprint(ops_bp)
app.register_blueprint(reliability_bp)
app.register_blueprint(edge_bp)


def _ensure_default_account() -> int:
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id FROM accounts WHERE deleted_at IS NULL ORDER BY id ASC LIMIT 1")
        row = cur.fetchone()
        if row:
            return int(row[0])
        ph = "%s" if IS_POSTGRES else "?"
        cur.execute(
            f"INSERT INTO accounts (name, status, validity_date) VALUES ({ph}, {ph}, {ph})",
            ("Default Workspace", "active", "2027-12-31"),
        )
        conn.commit()
        cur.execute("SELECT id FROM accounts WHERE deleted_at IS NULL ORDER BY id ASC LIMIT 1")
        return int(cur.fetchone()[0])
    finally:
        conn.close()


DEFAULT_ACCOUNT_ID = _ensure_default_account()


@app.get("/")
def index():
    return send_from_directory("frontend", "index.html")


@app.get("/healthz")
def healthz():
    return jsonify({"status": "ok", "ts": datetime.now(timezone.utc).isoformat()}), 200


@app.post("/api/admin/login")
def admin_login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", ""))
    password = str(data.get("password", ""))
    if verify_admin_credentials(username, password):
        session["is_admin"] = True
        session["admin_user"] = username
        return jsonify({"ok": True, "user": username}), 200
    return jsonify({"error": "Invalid credentials", "code": 401}), 401


@app.post("/api/admin/logout")
def admin_logout():
    session.clear()
    return jsonify({"ok": True}), 200


@app.get("/api/admin/me")
def admin_me():
    return jsonify({"is_admin": bool(session.get("is_admin")), "user": session.get("admin_user")}), 200


@app.get("/api/screenshots")
def list_screenshots():
    account_id = request.args.get("account_id")
    ph = "%s" if IS_POSTGRES else "?"
    conn = get_conn()
    try:
        cur = conn.cursor()
        if account_id:
            cur.execute(
                f"""
                SELECT id, account_id, storage_key, size_bytes, is_blank, timezone, created_at
                FROM screenshots
                WHERE deleted_at IS NULL AND account_id = {ph}
                ORDER BY id DESC
                LIMIT 200
                """,
                (int(account_id),),
            )
        else:
            cur.execute(
                """
                SELECT id, account_id, storage_key, size_bytes, is_blank, timezone, created_at
                FROM screenshots
                WHERE deleted_at IS NULL
                ORDER BY id DESC
                LIMIT 200
                """
            )
        cols = ["id", "account_id", "storage_key", "size_bytes", "is_blank", "timezone", "created_at"]
        items = []
        for row in cur.fetchall():
            item = dict(zip(cols, row))
            item["is_blank"] = bool(item["is_blank"])
            item["url"] = storage.signed_url(item["storage_key"]) or f"/api/screenshots/{item['id']}/image"
            items.append(item)
        return jsonify({"items": items}), 200
    finally:
        conn.close()


@app.post("/api/screenshots")
@idempotent_upload
def upload_screenshot():
    uploaded = request.files.get("screenshot")
    ok, name_or_err = validate_and_name_upload(uploaded)
    if not ok:
        return jsonify({"error": name_or_err, "code": 400}), 400

    raw = uploaded.read()
    if not raw:
        return jsonify({"error": "Empty upload", "code": 400}), 400

    hash_ok, hash_err = verify_sha256_header(raw)
    if not hash_ok:
        return jsonify({"error": hash_err, "code": 400}), 400

    ext = name_or_err.rsplit(".", 1)[-1]
    storage_key = storage.save_bytes(raw, ext=ext)

    account_id = int(request.form.get("account_id") or DEFAULT_ACCOUNT_ID)
    is_blank = request.form.get("blank", "false").lower() == "true"
    tz = request.form.get("timezone", "UTC")
    now = datetime.now(timezone.utc).isoformat()

    ph = "%s" if IS_POSTGRES else "?"
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            f"""
            INSERT INTO screenshots (account_id, storage_key, size_bytes, is_blank, timezone, created_at)
            VALUES ({ph}, {ph}, {ph}, {ph}, {ph}, {ph})
            """,
            (account_id, storage_key, len(raw), is_blank if IS_POSTGRES else int(is_blank), tz, now),
        )
        conn.commit()
    finally:
        conn.close()

    return jsonify({"ok": True, "storage_key": storage_key, "size_bytes": len(raw), "created_at": now}), 201


@app.get("/api/screenshots/<int:shot_id>/image")
def get_screenshot_image(shot_id: int):
    ph = "%s" if IS_POSTGRES else "?"
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            f"SELECT storage_key FROM screenshots WHERE id = {ph} AND deleted_at IS NULL",
            (shot_id,),
        )
        row = cur.fetchone()
    finally:
        conn.close()

    if not row:
        return jsonify({"error": "Not found", "code": 404}), 404

    key = row[0]
    signed = storage.signed_url(key)
    if signed:
        return jsonify({"url": signed}), 200

    data = storage.read_local(key)
    if data is None:
        return jsonify({"error": "Image file missing", "code": 404}), 404

    ext = key.rsplit(".", 1)[-1].lower()
    mime = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}.get(ext, "application/octet-stream")
    return app.response_class(data, mimetype=mime)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=True)
