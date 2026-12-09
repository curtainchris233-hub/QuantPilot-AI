# QuantPilot AI 全云端部署指南

## 当前生产拓扑（Cloudflare Workers + Railway + Neon · 零 Mac mini 常驻）

QuantPilot AI 现已运行在全云端架构，脱离本地常驻依赖与 Vercel 配额限制：

1. **边缘与静态站点（Cloudflare Workers + Static Assets + KV）**：
   - 公开只读站：`https://quantpilot-web.871238480.workers.dev`（`quantpilot-web` Worker + 静态预渲染资源 + `SNAPSHOTS_KV` 脱敏快照，支持 10 年复权日线公开回测与加密 1h/4h 真实闭合 K 线；所有私有接口统一返回 `401 AUTH_REQUIRED`）。
   - 私人工作台：`https://qp.16150587.xyz`（由 Cloudflare Access Zero Trust JWT 保护，验签通过后携 `X-QuantPilot-Service-Secret` 与 `X-QuantPilot-User-Role: admin` 转发至后端）。
   - 唯一云端定时源（Cloudflare Cron Triggers）：`0 0 * * *`（每日早报）、`5 2,7,9,14,18,21 * * 1-5`（多市场交易时段巡检）、`10 */4 * * *`（4 小时加密巡检），统一调用后端 `POST /api/internal/cron/tick` 并基于 `background_job_runs` 做幂等防重。
2. **后端量化引擎（Railway 常驻容器 + GHCR 镜像）**：
   - 镜像由 `.github/workflows/backend-image.yml` 自动构建并推送至 `ghcr.io/curtainchris233-hub/quantpilot-backend:<sha>`。
   - 生产环境变量强制锁定 `RUNTIME_MODE=cloud`、`ENABLE_SCHEDULER=false`（禁止进程内重复调度）、`TRADING_LIVE_ENABLED=false`（锁定禁止实盘）及 `INTERNAL_SERVICE_SECRET`（未携带网关密钥直接访问返回 `401 GATEWAY_REQUIRED`）。
   - 健康探针：`GET /healthz?deep=true`（校验 PostgreSQL 连通性、延迟、`git_sha` 与实盘锁状态）。
3. **云端数据库（Neon PostgreSQL 17）**：
   - 持久化存储历史多周期 K 线（`historical_bars`，含 `interval`、`bar_end`、`is_closed` 与 `(symbol, interval, date)` 唯一约束，美/港股拆股标的已按 Yahoo v8 前复权校准）、虚拟模拟盘账本（`engine_virtual_orders` / `engine_formal_signals`）、加密服务连接保险箱（`service_connections`，Fernet 密文存储，前端只写不回显）、免费额度守卫（`provider_usage_counters`）与定时任务幂等流水（`background_job_runs`）。
4. **告警邮件回执验签（Q05，必配才能收状态）**：
   - 在 Resend 控制台为本应用配置 Webhook，签名密钥写入 Railway 环境变量 `RESEND_WEBHOOK_SECRET`（形如 `whsec_…`，可用 `RESEND_WEBHOOK_TOLERANCE_SECONDS` 调整 ±300 秒默认窗口）。
   - 回调地址：`https://<你的后端域名>/api/webhooks/resend`；Cloudflare 边缘会同时注入 `X-QuantPilot-Service-Secret`。
   - 未配置签名密钥时该接口返回 `503 WEBHOOK_SECRET_UNCONFIGURED`，**不会**接受仅凭共享密钥的请求；重复回执按 `svix-id` 去重，状态只前进不回退。
5. **网页端服务密钥与邮件推送**：
   - 私人工作台 `/settings` 的「服务连接与密钥」支持在线配置 Twelve Data、Finnhub、Gemini、DeepSeek、OpenAI 兼容接口与 Resend 邮件密钥，并在保存后提供真实连通测试与免费额度用量统计。
   - 未配置 Resend 密钥及已验证发信域前，每日早报仅站内生成，真实收件箱投递明确标记为未配置/阻塞。

---

### 发布真实性（Q09）

- 主分支推送若缺少 `CLOUDFLARE_API_TOKEN` / `CLOUDFLARE_ACCOUNT_ID`，`deploy-cloudflare` 作业会**失败**并在 Job Summary 写明「未发布（NOT DEPLOYED）」。检查通过不再等同于上线。
- 合并前新增 `postgres-integrity` 作业：用 PostgreSQL 17 服务容器执行额度并发与事务测试，SQLite 结果不能替它。部署作业依赖该作业通过。

## 历史参考：独立空库与本地工作站部署

先用独立的空数据库验证上线。网页服务与 Python 服务可以使用同一个 PostgreSQL 实例。网页使用 `quantpilot_web`，后端使用另外的数据库或模式，避免两套同名表互相覆盖。使用 Supabase 时，将两套表所在的模式保留在 Data API 的暴露范围之外。

1. 部署后端。在 Python 3.12 环境安装 `backend/requirements.txt`，从 `backend` 目录运行 `uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"`。设置 `ENVIRONMENT=production`、`DEBUG=false`、`DATABASE_URL` 和随机生成的 `INTERNAL_SERVICE_SECRET`。如果使用 Supabase 会话连接池，为后端数据库角色设置独立的默认 `search_path`。服务启动时初始化后端表。健康检查使用 `GET /healthz`。
2. 初始化网页数据库。从 `frontend` 运行 `npm ci` 和 `npx drizzle-kit push`。通过机密环境提供具有建表权限的 `DIRECT_DATABASE_URL`。网页运行时的 `DATABASE_URL` 可以使用权限受限的账号，仅赋予 `quantpilot_web` 内业务所需的访问权限。
3. 部署 Next.js 网页。设置 `BACKEND_URL`、`DATABASE_URL`、`BETTER_AUTH_URL`、至少 32 字符的随机 `BETTER_AUTH_SECRET`，以及与后端一致的 `INTERNAL_SERVICE_SECRET`。让浏览器通过网页域名访问，保持 `NEXT_PUBLIC_API_URL` 为空。
4. 开通管理员。从 `frontend` 运行 `node scripts/create-admin.mjs`，通过受保护的环境变量提供 `DATABASE_URL`、`ADMIN_EMAIL` 和 16 至 128 字符的 `ADMIN_PASSWORD`。同一邮箱已经存在时，脚本会保留现有账号。打开 `/login` 登录。
5. 验证访客可以查看首页和策略列表，确认访客访问券商账户或写入交易设置会被拒绝。登录后验证私有模拟账户能正常读取。若启用 GitHub 定时任务，将同一个后端数据库连接放入仓库的 `DATABASE_URL` 机密，避免定时任务把产出写在临时磁盘上。

早期试用环境若已在 `public` 建过网页表，请先备份并确认表归属，再按需迁移到 `quantpilot_web`。部署脚本不会自动搬移或覆盖原有表。

## 方案 A：Cloudflare Workers 边缘层 + 本地主力工作站（推荐 · 零配额压力）

为消除 Vercel Hobby 套餐的 Fluid Compute 与冷启动配额消耗，推荐使用方案 A：

1. **保留云端 Supabase PostgreSQL（`quantpilot_web`）**：继续承载 Better Auth 管理员会话与云端配置，无需改动表结构。
2. **本地主力工作站（`~/.quantpilot`）**：在本机运行 `./scripts/qp_local.sh start`（默认开启 `RUNTIME_MODE=local_research`、`QUANTPILOT_DATA_ENV=research`、`QUANTPILOT_DATA_PROFILE=toolkits_v2`），本地维护 SQLite WAL + `float64` Parquet/DuckDB + 通达信盘后包缓存。
3. **Cloudflare Named Tunnel 零信任穿透**：在 Cloudflare Zero Trust 创建固定域名 Named Tunnel（支持 `/api/market/stream` SSE 流，勿使用缓冲 SSE 的临时 `trycloudflare.com`）指向本机 `http://127.0.0.1:8000`，并配置 Access Service Token（`CF_ACCESS_CLIENT_ID` / `CF_ACCESS_CLIENT_SECRET`）与 `INTERNAL_SERVICE_SECRET` 构成双层鉴权。
4. **部署前端至 Cloudflare Workers**：在 GitHub Actions 配置 `CLOUDFLARE_API_TOKEN` 与 `CLOUDFLARE_ACCOUNT_ID`（可选 `CLOUDFLARE_PUBLIC_URL`），CI 自动运行 `scripts/deploy_cloudflare.sh`（基于 `frontend/wrangler.jsonc` 与 `@opennextjs/cloudflare` 构建部署，探活失败自动执行 `wrangler rollback`）。
5. **本机休眠自动降级 R2 脱敏快照**：本机定时执行 `./scripts/qp_local.sh publish-r2`（或 `backend/.venv/bin/python backend/worker.py --mode publish-r2-snapshot`）将公开脱敏快照上传至 Cloudflare R2；在 Worker 环境变量中设置 `R2_SNAPSHOT_BASE_URL` 后，当本机离线或 Tunnel 返回 `502/503/504/521-524/530` 时，公开只读 `GET` 路由自动降级返回 R2 快照并附带 `X-QuantPilot-Edge-Fallback: r2-snapshot` 响应头。

> 旧 Vercel 发布任务已在 `.github/workflows/ci.yml` 中改为仅手动勾选 `deploy_legacy_vercel=true` 时执行，`quant_worker.yml` 也已移除硬编码 Vercel URL 回退。

## GitHub 自动发布到 Vercel（历史兼容 · 默认停用）

Vercel 网页项目的根目录设为 `frontend`。PR 的预览由 Vercel 的 GitHub 集成构建，正式版由 GitHub Actions 发布。两者都使用 [网页部署配置](../frontend/vercel.json)，并由 `frontend/package.json` 中的 `engines.node = "22.x"` 锁定与 CI 一致的 Node 22 运行时。

若遇到报错 `Command "cd frontend && npm ci" exited with 1`，通常只有以下两个原因：
1. 分支尚未合入 `main`（旧分支仓库根目录仍残留历史 `vercel.json`，在已设置 Root Directory 为 `frontend` 的项目里重复执行 `cd frontend` 会直接找不到目录）——合入最新 `main` 即可恢复，仓库已通过自动测试禁止根目录重新引入 `vercel.json`。
2. Vercel 控制台 `Settings → Build & Development Settings` 中手工开启了 `Install Command` 的 Override（覆盖值仍为 `cd frontend && npm ci`）——确认 `Root Directory` 为 `frontend` 并关闭 `Install Command` / `Build Command` 的手工覆盖，让 Vercel 自动读取 `frontend/vercel.json` 即可。

本仓库只在 `main` 的三项检查全部通过后发布正式版。发布任务先构建并检查网页和后端，再切换线上入口。切换后会核对网站能读取策略列表。若检查失败，任务会尝试恢复上一版，并在 GitHub Actions 显示结果。

仓库所有者需将能管理现有两个 Vercel 项目的团队访问令牌保存为 GitHub Actions 仓库机密 `VERCEL_TOKEN`。请在网页设置直接保存。缺少机密时，测试照常运行，发布步骤会显示提示。保存后可以在 GitHub Actions 的「CI」里选择 `main` 并手动运行一次，后续合并会自动触发。后端项目需开启对较大 Python 应用包的支持，设置 `VERCEL_SUPPORT_LARGE_FUNCTIONS=1`。

## 生产安全与定时任务运维清单

1. **配置高强度 `CRON_SECRET`（必需）**：在 Vercel 前端项目环境变量中配置至少 24 字符的随机 `CRON_SECRET`（例如 `openssl rand -hex 24`）。`/api/cron/autopilot` 采用 Fail-Closed 策略：未配置或长度不足 24 字符时直接返回 `503`，校验失败返回 `401`。
2. **线上影子策略一次性去重（历史库升级必跑）**：在合入唯一索引保护后，对已存在的线上 Supabase PostgreSQL 执行一次预演与去重，清理历史并发产生的重复内置影子策略副本与早期访客测试策略：
   ```bash
   # 先预演确认待归档条目（只读）
   DATABASE_URL="<DIRECT_POSTGRES_URL>" backend/.venv/bin/python scripts/dedupe_shadow_fleet.py --dry-run
   # 确认无误后执行应用（保留每组最早活跃版本，其余软归档）
   DATABASE_URL="<DIRECT_POSTGRES_URL>" backend/.venv/bin/python scripts/dedupe_shadow_fleet.py --apply
   ```
3. **发信域与外发边界**：演示站未配置已验证的发信域名与管理员发信密钥时，默认仅站内生成每日早晚报。如需启用 Resend 邮件推送，请配置 `RESEND_API_KEY`、`ALERT_EMAIL_TO` 及已验证域名的 `ALERT_EMAIL_FROM`；管理员测试发信内置每日限额与审计记录，公开访客无法触发外发或覆盖收件箱。
4. **安全响应头与数据库备份**：`frontend/vercel.json` 与 `deploy/Caddyfile` 已配置 `Strict-Transport-Security`、`Permissions-Policy` 与 `Content-Security-Policy-Report-Only`。执行 `deploy/backup_db.sh` 时，建议设置 `BACKUP_AGE_RECIPIENT`（配合 `age`）或 `BACKUP_ENCRYPTION_KEY`（配合 OpenSSL AES-256-CBC PBKDF2）并开启 `REQUIRE_ENCRYPTED_R2_UPLOAD=true`，避免未加密备份上传至对象存储。

## 中长期架构演进：常驻后端引擎解耦

当前 Vercel Serverless 适合无状态 Next.js Web、BFF 网关与认证层，但对于多标的网格进化、长周期回测与常驻 APScheduler 定时调度存在冷启动与执行时长上限。建议中期演进为混合架构：

- **Vercel**：仅托管 `frontend/`（Next.js Web UI + BFF 代理 + Better Auth + 限流网关），通过 `BACKEND_URL` 与 `INTERNAL_SERVICE_SECRET` 指向后端。
- **常驻容器（2C4G VPS Docker Compose / Fly.io / Railway）**：部署 `backend/Dockerfile`（已启用非 root `quantpilot` 用户、`DEBUG=false` 与 `/healthz` 健康检查）及 `backend/worker.py`，连接同一 Supabase / TimescaleDB 实例与 Redis 缓存，彻底消除 Serverless 冷启动与长回测超时冲突。
