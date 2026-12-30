import hashlib
import time
import uuid
from functools import wraps
from flask import Flask, g, jsonify, request


class InMemoryIdempotencyStore:
    def __init__(self, ttl_seconds: int = 86400):
        self.ttl_seconds = ttl_seconds
        self._records: dict[str, tuple[float, dict]] = {}

    def get(self, key: str):
        entry = self._records.get(key)
        if not entry:
            return None
        expires_at, payload = entry
        if time.time() > expires_at:
            self._records.pop(key, None)
            return None
        return payload

    def set(self, key: str, payload: dict) -> None:
        self._records[key] = (time.time() + self.ttl_seconds, payload)


idempotency_store = InMemoryIdempotencyStore()


def init_request_ids(app: Flask) -> None:
    @app.before_request
    def attach_request_id():
        incoming = request.headers.get("X-Request-ID", "").strip()
        g.request_id = incoming[:64] if incoming else uuid.uuid4().hex

    @app.after_request
    def echo_request_id(response):
        req_id = getattr(g, "request_id", None)
        if req_id:
            response.headers["X-Request-ID"] = req_id
        return response


def verify_sha256_header(raw_bytes: bytes) -> tuple[bool, str]:
    expected = request.headers.get("X-Content-SHA256", "").strip().lower()
    if not expected:
        return True, ""
    actual = hashlib.sha256(raw_bytes).hexdigest()
    if actual != expected:
        return False, "Checksum mismatch (X-Content-SHA256)"
    return True, actual


def require_tenant_scope(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        account_id = (
            request.headers.get("X-Account-Id")
            or (request.get_json(silent=True) or {}).get("account_id")
            or request.args.get("account_id")
        )
        if not account_id:
            return jsonify({"error": "Missing tenant account_id", "code": 400}), 400
        g.account_id = str(account_id)
        return fn(*args, **kwargs)

    return wrapper


def idempotent_upload(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        key = request.headers.get("Idempotency-Key", "").strip()
        if key:
            cached = idempotency_store.get(key)
            if cached is not None:
                return jsonify({**cached, "idempotent_replay": True}), 200
        resp = fn(*args, **kwargs)
        if key and isinstance(resp, tuple) and resp[1] in (200, 201):
            payload = resp[0].get_json(silent=True)
            if isinstance(payload, dict):
                idempotency_store.set(key, payload)
        return resp

    return wrapper
