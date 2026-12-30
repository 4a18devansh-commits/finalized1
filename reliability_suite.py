import hashlib
import json
import os
import sys
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from flask import Blueprint, Flask, g, jsonify, request

reliability_bp = Blueprint("reliability_bp", __name__, url_prefix="/api/reliability")


class LatencyTracker:
    def __init__(self, maxlen: int = 512):
        self._samples = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def record(self, ms: float) -> None:
        with self._lock:
            self._samples.append(float(ms))

    def summary(self) -> dict:
        with self._lock:
            vals = sorted(self._samples)
        if not vals:
            return {"count": 0, "p50_ms": 0.0, "p95_ms": 0.0, "p99_ms": 0.0}

        def pct(p: float) -> float:
            idx = min(len(vals) - 1, int(round((p / 100.0) * (len(vals) - 1))))
            return round(vals[idx], 2)

        return {"count": len(vals), "p50_ms": pct(50), "p95_ms": pct(95), "p99_ms": pct(99)}


latency_tracker = LatencyTracker()


def safe_storage_key(key: str) -> str:
    if not key or "\x00" in key or "\\" in key:
        raise ValueError("Invalid storage key")
    normalized = Path(key).as_posix().lstrip("/")
    parts = [p for p in normalized.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise ValueError("Path traversal detected in storage key")
    return "/".join(parts)


def content_addressed_key(data: bytes, ext: str, prefix: str = "shots") -> str:
    safe_prefix = safe_storage_key(prefix)
    digest = hashlib.sha256(data).hexdigest()
    clean_ext = ext.lower().lstrip(".")
    return f"{safe_prefix}/{digest[:2]}/{digest}.{clean_ext}"


def hash_audit_entry(prev_hash: str, actor: str, action: str, target: str, created_at: str) -> str:
    payload = json.dumps(
        {
            "prev_hash": prev_hash,
            "actor": actor,
            "action": action,
            "target": target,
            "created_at": created_at,
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def retention_dry_run(rows: list[dict], retention_days: int, now: datetime | None = None) -> dict:
    ref = now or datetime.now(timezone.utc)
    cutoff_ts = ref.timestamp() - (retention_days * 86400)
    expired = []
    reclaimable_bytes = 0
    for row in rows:
        if row.get("legal_hold"):
            continue
        created_raw = row.get("created_at", "")
        try:
            created_dt = datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
            if created_dt.tzinfo is None:
                created_dt = created_dt.replace(tzinfo=timezone.utc)
            if created_dt.timestamp() < cutoff_ts:
                expired.append(row.get("id"))
                reclaimable_bytes += int(row.get("size_bytes") or 0)
        except ValueError:
            continue
    return {
        "dry_run": True,
        "retention_days": retention_days,
        "expired_count": len(expired),
        "reclaimable_bytes": reclaimable_bytes,
        "sample_ids": expired[:25],
    }


def init_reliability(app: Flask) -> None:
    @app.after_request
    def capture_latency(response):
        start = getattr(g, "_req_start", None)
        if start is not None:
            latency_tracker.record((time.perf_counter() - start) * 1000.0)
        return response


@reliability_bp.get("/latency")
def get_latency():
    return jsonify(latency_tracker.summary())


@reliability_bp.post("/retention-dry-run")
def post_retention_dry_run():
    body = request.get_json(silent=True) or {}
    days = max(1, int(body.get("retention_days", 30)))
    rows = body.get("rows") if isinstance(body.get("rows"), list) else []
    return jsonify(retention_dry_run(rows, retention_days=days))


def run_config_doctor() -> int:
    required_prod = ["SECRET_KEY", "ADMIN_USERNAME", "ADMIN_PASSWORD"]
    optional_infra = ["DATABASE_URL", "S3_BUCKET", "S3_ENDPOINT_URL", "WEBHOOK_SIGNING_SECRET"]
    missing_req = [k for k in required_prod if not os.environ.get(k, "").strip()]
    present_opt = [k for k in optional_infra if os.environ.get(k, "").strip()]
    print("Missing required env vars:", missing_req or "none")
    print("Configured optional persistence/ops vars:", present_opt or "none (SQLite/local fallback)")
    return 1 if missing_req else 0


if __name__ == "__main__":
    if "doctor" in sys.argv[1:]:
        raise SystemExit(run_config_doctor())
    print("Usage: python -m reliability_suite doctor")
