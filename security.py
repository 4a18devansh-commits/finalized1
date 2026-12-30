import os
import uuid
from flask import Flask, jsonify
from werkzeug.utils import secure_filename


def init_security(app: Flask) -> None:
    is_prod = os.environ.get("RENDER", "").lower() == "true" or os.environ.get("FLASK_ENV") == "production"
    secret = os.environ.get("SECRET_KEY", "")

    if is_prod and (not secret or secret in {"dev-secret", "changeme", "secret"}):
        raise RuntimeError("Set a strong SECRET_KEY environment variable before running in production.")

    app.config["MAX_CONTENT_LENGTH"] = int(os.environ.get("MAX_UPLOAD_BYTES", 5 * 1024 * 1024))
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = is_prod

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data: blob:; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline';",
        )
        return response

    @app.errorhandler(400)
    @app.errorhandler(401)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(413)
    @app.errorhandler(500)
    def handle_http_error(err):
        code = getattr(err, "code", 500)
        message = getattr(err, "description", "Internal server error")
        return jsonify({"error": message, "code": code}), code


def validate_and_name_upload(file_storage) -> tuple[bool, str]:
    if not file_storage or not file_storage.filename:
        return False, "Missing file"

    _ = secure_filename(file_storage.filename)
    header = file_storage.stream.read(16)
    file_storage.stream.seek(0)

    ext = None
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    elif header.startswith(b"\xff\xd8\xff"):
        ext = "jpg"
    elif header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        ext = "webp"

    if not ext:
        return False, "Unsupported or invalid image format"

    return True, f"{uuid.uuid4().hex}.{ext}"
