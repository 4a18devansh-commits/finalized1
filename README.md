# TeamPulse v5 (proto2 Bundle)

Default admin credentials in `.env.example` / `admin_auth.py`: `admin` / `admin`.

## Included Modules
- `security.py` — Security headers, cookie flags, magic-byte validation, error JSON
- `storage.py` — S3/R2 adapter with local disk fallback
- `db_layer.py` — PostgreSQL + SQLite schema, audit log, validity extension
- `admin_auth.py` — Constant-time `ADMIN_USERNAME` / `ADMIN_PASSWORD` auth
- `admin_routes.py` — KPIs, extend validity, CSV export
- `compliance_exports.py` — NDJSON export, GDPR erasure, signed webhooks
- `middleware_resilience.py` — Request IDs, SHA-256 checksums, tenant scoping, idempotency
- `ops_billing.py` — Plan quotas, `/readyz`, maintenance mode, probe blocking
- `release_guards.py` — Feature flags, secret scrubbing, per-tenant rate limit, slow-request logs
- `reliability_suite.py` — Latency p50/p95/p99, storage key guards, retention dry-run, config doctor
- `edge_resilience.py` — Replay window, dual-key HMAC, pool saturation, cost estimate
