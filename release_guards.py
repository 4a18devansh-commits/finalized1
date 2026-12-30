import hashlib
import hmac
import os
import re
import time
from collections import defaultdict, deque
from functools import wraps
from flask import Flask, g, jsonify, request

_SECRET_PATTERNS = [
    re.compile(r"(?i)(authorization|cookie|set-cookie|secret|password|token)\s*[:=]\s*([^\s,;]+)"),
]


def scrub_secrets(text: str) -> str:
    cleaned = text
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub(r"\1=[REDACTED]", cleaned)
    return cleaned


def is_flag_enabled(name: str, default: bool = True) -> bool:
    raw = os.environ.get(f"FF_{name.upper()}", "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def verify_webhook_signature(raw_body: bytes, signature_header: str, secret: str) -> bool:
    if not secret or not signature_header:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    provided = signature_header.removeprefix("sha256=").strip()
    return hmac.compare_digest(expected, provided)


class TenantRateLimiter:
    def __init__(self, max_requests: int = 120, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        q = self._buckets[key]
        cutoff = now - self.window_seconds
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= self.max_requests:
            return False
        q.append(now)
        return True


tenant_limiter = TenantRateLimiter()


def tenant_rate_limit(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        tenant_key = (
            request.headers.get("X-Account-Id")
            or getattr(g, "account_id", None)
            or request.remote_addr
            or "anon"
        )
        if not tenant_limiter.allow(str(tenant_key)):
            return (
                jsonify({"error": "Rate limit exceeded", "code": 429}),
                429,
                {"Retry-After": "60"},
            )
        return fn(*args, **kwargs)

    return wrapper


def init_release_guards(app: Flask, slow_threshold_ms: float = 1500.0) -> None:
    @app.before_request
    def start_timer():
        g._req_start = time.perf_counter()

    @app.after_request
    def finalize_headers_and_timing(response):
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        start = getattr(g, "_req_start", None)
        if start is not None:
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            response.headers["X-Response-Time-Ms"] = f"{elapsed_ms:.1f}"
            if elapsed_ms >= slow_threshold_ms:
                req_id = getattr(g, "request_id", "-")
                msg = scrub_secrets(f"SLOW_REQUEST req_id={req_id} path={request.path} ms={elapsed_ms:.1f}")
                app.logger.warning(msg)
        return response
