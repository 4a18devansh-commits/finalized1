import hashlib
import hmac
import json
import os
import threading
import time
from datetime import datetime, timezone
from flask import Blueprint, Flask, jsonify, request

edge_bp = Blueprint("edge_bp", __name__, url_prefix="/api/edge")


class PoolSaturationTracker:
    def __init__(self, max_slots: int = 16):
        self.max_slots = max(1, max_slots)
        self._active = 0
        self._peak = 0
        self._lock = threading.Lock()

    def acquire(self) -> bool:
        with self._lock:
            if self._active >= self.max_slots:
                return False
            self._active += 1
            if self._active > self._peak:
                self._peak = self._active
            return True

    def release(self) -> None:
        with self._lock:
            self._active = max(0, self._active - 1)

    def snapshot(self) -> dict:
        with self._lock:
            ratio = round(self._active / self.max_slots, 3)
            return {
                "active": self._active,
                "peak": self._peak,
                "max_slots": self.max_slots,
                "utilization": ratio,
                "saturated": ratio >= 0.85,
            }


pool_tracker = PoolSaturationTracker(max_slots=int(os.environ.get("DB_POOL_SLOTS", "16")))


def api_error(code: str, message: str, http_status: int):
    return jsonify({"error": {"code": code, "message": message}}), http_status


def verify_replay_window(timestamp_header: str, max_skew_seconds: int = 300) -> bool:
    if not timestamp_header:
        return False
    try:
        ts = float(timestamp_header)
    except ValueError:
        try:
            dt = datetime.fromisoformat(timestamp_header.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            ts = dt.timestamp()
        except ValueError:
            return False
    return abs(time.time() - ts) <= max_skew_seconds


def verify_dual_key_hmac(raw_body: bytes, signature_header: str, secrets: list[str]) -> bool:
    if not signature_header:
        return False
    provided = signature_header.removeprefix("sha256=").strip()
    for secret in secrets:
        if not secret:
            continue
        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        if hmac.compare_digest(expected, provided):
            return True
    return False


def estimate_monthly_cost_usd(bytes_stored: int, egress_bytes: int = 0) -> dict:
    gb_stored = bytes_stored / (1024**3)
    gb_egress = egress_bytes / (1024**3)
    return {
        "gb_stored": round(gb_stored, 4),
        "gb_egress": round(gb_egress, 4),
        "estimated_monthly_usd": round(gb_stored * 0.015 + gb_egress * 0.09, 4),
    }


def init_edge_resilience(app: Flask) -> None:
    @app.before_request
    def track_slot():
        if request.path.startswith("/api/") and not pool_tracker.acquire():
            return api_error("TP-5031", "Connection pool near saturation", 503)

    @app.teardown_request
    def release_slot(_exc):
        if request.path.startswith("/api/"):
            pool_tracker.release()

    @app.after_request
    def attach_api_version(response):
        response.headers.setdefault("X-API-Version", "v5")
        return response


@edge_bp.get("/pool")
def pool_status():
    return jsonify(pool_tracker.snapshot())


@edge_bp.get("/cost-estimate")
def cost_estimate():
    bytes_stored = max(0, int(request.args.get("bytes_stored", "0")))
    egress_bytes = max(0, int(request.args.get("egress_bytes", "0")))
    return jsonify(estimate_monthly_cost_usd(bytes_stored, egress_bytes))


@edge_bp.post("/verify-signed-event")
def verify_signed_event():
    ts_hdr = request.headers.get("X-Timestamp", "")
    sig_hdr = request.headers.get("X-Signature", "")
    if not verify_replay_window(ts_hdr):
        return api_error("TP-4002", "Timestamp outside replay window", 400)

    secrets = [
        os.environ.get("WEBHOOK_SIGNING_SECRET", ""),
        os.environ.get("WEBHOOK_SIGNING_SECRET_PREV", ""),
    ]
    raw = request.get_data(cache=True)
    if not verify_dual_key_hmac(raw, sig_hdr, secrets):
        return api_error("TP-4011", "Invalid webhook signature", 401)

    parsed = json.loads(raw.decode("utf-8") or "{}")
    return jsonify({"verified": True, "keys_checked": len([s for s in secrets if s]), "event": parsed.get("event")})
