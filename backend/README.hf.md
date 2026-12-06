---
title: QuantPilot AI Engine
emoji: 📈
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# QuantPilot AI Engine (Hugging Face Spaces Docker Backend)

Free-tier `2 vCPU / 16 GB RAM` Docker compute target for QuantPilot AI FastAPI backend.

Required Space Secrets (configure in Space Settings -> Variables and secrets):
- `DATABASE_URL` (Neon Serverless PostgreSQL 17 connection string with `?sslmode=require`)
- `INTERNAL_SERVICE_SECRET` (shared 32-byte hex secret matching Cloudflare Worker)
- `RUNTIME_MODE=cloud`
- `ENVIRONMENT=production`
- `TRADING_LIVE_ENABLED=false`
- `QUANTPILOT_DATA_ENV=local_research`
- `QUANTPILOT_DATA_PROFILE=toolkits_v2`
- `ALLOW_TIER_D_PROVIDERS=true`
- `ENABLE_SCHEDULER=false`
