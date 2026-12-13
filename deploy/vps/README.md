# QuantPilot AI 2.0 — Optional 2c / 2.5 GB VPS Deployment Templates

> **100% Optional Plugin**: QuantPilot AI 2.0 runs completely offline on your local desktop workstation by default (`state = UNCONFIGURED`, zero cloud dependencies, `$0`/month). Only deploy these templates if you explicitly want an always-on 2c / 2.5 GB sentinel node for lightweight watchlist sync, scheduled signal scanning, or shadow-book stepping while your laptop is asleep.

## Forbidden Stack (Strictly Disallowed on 2c / 2.5 GB)

Do **NOT** install or run any of the following on this 2 vCPU / 2.5 GB RAM node:
- **Next.js** (desktop UI is a local Vite 6 SPA; no web frontend server runs on the VPS)
- **PostgreSQL** (use isolated local SQLite WAL only)
- **Redis** (use SQLite WAL single-concurrency queue only)
- **Celery** (single-concurrency Python worker only)
- **DuckDB** (retired in QuantPilot AI 2.0 to eliminate the ~708 MB dual-pool OOM hazard; use Polars + PyArrow only)

## Exact Memory Budget (2.5 GB = 2,560 MB Physical RAM + 2 GB Swap Cushion)

| Component | Target Budget | Hard Guardrails |
| :--- | :---: | :--- |
| Ubuntu minimal OS + systemd + SSH + Caddy v2 | `260–280 MB` | TLS 1.3 on port `443` only; reverse proxy strictly to `127.0.0.1:18421` |
| `quantpilot-vps-api.service` (1 Uvicorn worker) | `160–180 MB` | `MemoryHigh=260M`, `MemoryMax=320M`, `TasksMax=64`, `POLARS_MAX_THREADS=1` |
| `quantpilot-vps-worker.service` (`concurrency=1`) | `350–950 MB` | `MemoryHigh=1150M`, `MemoryMax=1400M`, `Nice=10`, `POLARS_MAX_THREADS=2`, `OMP_NUM_THREADS=1` |
| Linux Page Cache + safety buffer | `1,150–1,750 MB` | Plus `2 GB` NVMe swap (`vm.swappiness=10`); `available_ram_mb < 350` pauses dispatch (`DEGRADED_MEMORY_PRESSURE`) |

## Hard Admission Quotas (`HTTP 422 WORKLOAD_EXCEEDS_VPS_QUOTA`)

Workloads exceeding any of the following limits are rejected before dispatch and guided back to your local 16 GB+ workstation:
- `symbol_count > 100`
- `trial_count > 100`
- `job_type in {"ml_retrain", "large_evolution", "full_universe_factor_ml"}`
- `estimated_peak_rss_mb > 1350`
- `available_ram_mb < 350` (`DEGRADED_MEMORY_PRESSURE`)

## Non-Negotiable Sync & Safety Boundaries

1. **Zero Bidirectional SQLite Sync**: Desktop SQLite WAL and VPS SQLite WAL are physically independent. Never run Litestream two-way sync, `rsync`, Syncthing, or cloud drive mounts on `.db` files.
2. **One-Way Push + Idempotent Pull**: Desktop pushes immutable SHA-256 `FrozenWorkerBundle` artifacts (zero secrets, zero SQLite files) and pulls results idempotently by `(idempotency_key, bundle_sha256)` tagged `source = REMOTE_VPS`.
3. **Live Trading Permanently Locked Off**: Both services enforce `TRADING_LIVE_ENABLED=false` and `live_execution_locked_off = 1`. Private ledgers (`MANUAL_IMPORTED`, `BROKER_READONLY`, `LOCAL_PAPER`) never leave the desktop.

## Minimal Setup Steps (Ubuntu 22.04 / 24.04 Minimal)

1. Provision a `2 GB` swap file with `vm.swappiness=10` and open only SSH + `443/tcp` in UFW.
2. Create an unprivileged `quantpilot` user, install Python 3.12+ into `/opt/quantpilot-vps/.venv`, and place runtime config in `/etc/quantpilot-vps/env` (`chmod 600`, never committed to git).
3. Install Caddy v2 and copy `deploy/vps/Caddyfile` to `/etc/caddy/Caddyfile` (set `VPS_DOMAIN=vps.example.com` in Caddy's environment).
4. Copy `deploy/vps/quantpilot-vps-api.service` and `deploy/vps/quantpilot-vps-worker.service` to `/etc/systemd/system/`, then run:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now caddy quantpilot-vps-api.service quantpilot-vps-worker.service
   ```
