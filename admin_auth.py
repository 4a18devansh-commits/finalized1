import hmac
import os
from functools import wraps
from flask import jsonify, request, session


def verify_admin_credentials(username: str, password: str) -> bool:
    expected_user = os.environ.get("ADMIN_USERNAME", "admin")
    expected_pass = os.environ.get("ADMIN_PASSWORD", "admin")
    return hmac.compare_digest(username or "", expected_user) and hmac.compare_digest(
        password or "", expected_pass
    )


def require_admin_auth(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if session.get("is_admin") is True:
            return fn(*args, **kwargs)

        auth = request.authorization
        if auth and verify_admin_credentials(auth.username, auth.password):
            return fn(*args, **kwargs)

        return jsonify({"error": "Admin authentication required", "code": 401}), 401

    return wrapper
