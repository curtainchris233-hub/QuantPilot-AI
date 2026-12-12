# QuantPilot AI 全云端部署指南

## 当前生产拓扑（Cloudflare Workers + Railway + Neon · 零 Mac mini 常驻）

QuantPilot AI 现已运行在全云端架构，脱离本地常驻依赖与 Vercel 配额限制：

1. **边缘与静态站点（Cloudflare Workers + Static Assets + KV）**：
   - 公开站 [quantpilot-web.curtainchris233.workers.dev](https://quantpilot-web.curtainchris233.workers.dev/) 使用预渲染页面和由 GitHub Actions 刷新的脱敏快照。公开回测由 Railway 执行。
   - 私人工作台从同一域名的 [管理入口](https://quantpilot-web.curtainchris233.workers.dev/admin) 登录。Cloudflare Access 验证邮箱后，Worker 校验登录凭证，再将已获准的管理请求转发到 Railway。
   - 公开行情快照继续由 GitHub Actions 定时刷新。新 Worker 发布时不安装第二组计划，以免同时触发同一后端任务。
2. **后端量化引擎（Railway 容器 + GHCR 镜像）**：
   - 镜像由 `.github/workflows/publish-backend-image.yml` 自动构建并推送至 `ghcr.io/curtainchris233-hub/quantpilot-backend:<sha>`。
   - 部署时应配置 `RUNTIME_MODE=cloud`、`ENABLE_SCHEDULER=false`（禁止进程内重复调度）、`TRADING_LIVE_ENABLED=false`（锁定禁止实盘）及 `INTERNAL_SERVICE_SECRET`（未携带网关密钥直接访问返回 `401 GATEWAY_REQUIRED`）。
   - 健康探针：`GET /healthz?deep=true`（校验 PostgreSQL 连通性、延迟、`git_sha` 与服务报告的交易标记）。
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

## 从 GitHub 到线上

```mermaid
flowchart LR
    User[浏览器] --> CF[Cloudflare 网页和网关]
    User --> Access[Access 邮箱验证] --> CF
    CF --> KV[公开快照 KV]
    CF --> API[Railway 研究和回测]
    API --> DB[(Neon PostgreSQL)]
    Daily[GitHub 定时任务] --> KV
    Main[main 更新] --> Tests[安全、后端、数据库、前端检查]
    Tests --> Image[生产镜像] --> API
    API --> Check{运行版本一致且数据库正常}
    Check -->|通过| Web[发布网页] --> CF
    Web --> Verify[公网验收]
```

[CI 发布记录](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/workflows/ci.yml)中，拉取请求和手动生成截图只检查。主分支推送或手动运行普通 CI 时，四组检查全部通过才构建后端。每次发布使用同一次提交的网页和后端，包括仅修改文档的提交。

1. GitHub Actions 在独立的 PostgreSQL 17 容器验证并发与事务。后端测试、前端构建、浏览器和截图检查通过后，调用 [镜像构建任务](../.github/workflows/publish-backend-image.yml)。它仅发布带完整提交号的镜像。
2. [发布任务](../.github/workflows/ci.yml)串行执行，核对主分支最新提交及所需凭据，再把本次构建返回的镜像摘要标为 `ghcr.io/curtainchris233-hub/quantpilot-backend:production`。仓库机密为 `CLOUDFLARE_API_TOKEN`、`CLOUDFLARE_ACCOUNT_ID` 和与后端一致的 `INTERNAL_SERVICE_SECRET`。GitHub 内置令牌仅在构建和发布作业有包写权限。
3. Railway 服务的 Source Image 应指向上面的 `production` 标签，在 Configure auto updates 选择自动更新及 As soon as ready。无需把 Railway 账号令牌交给仓库。[Railway 会缓存检查结果](https://docs.railway.com/deployments/image-auto-updates)，可能延迟数小时。工作流最多等待约三小时，期间核对主分支是否已有新提交。超时或版本过期会失败，网页保持原版。已推送的镜像仍可能稍后生效。
4. 确认 Railway 的完整提交号匹配、深度检查正常且 PostgreSQL 有可读取的表，才构建网页。发布前再次核对版本，发布后核对首页版本、两项实时读取、私人接口拒绝未登录请求、管理入口跳转和一年 NVDA 回测净值序列。`/healthz` 的交易标记目前固定为 false，不能单独证明券商权限或实盘设置。

### 核验与恢复

在仓库根目录运行下列命令，核对线上是否已运行当前提交。验收会发起一次公开研究回测，无需管理员凭据。

```bash
python3 scripts/verify_release.py "$(git rev-parse HEAD)" --site
```

- 若主分支已有新提交，查看最新运行。若超时，先对照 [后端版本](https://quantpilot-backend-production.up.railway.app/healthz?deep=true) 与镜像标签，再重跑最新提交失败的作业。
- 公网验收持续失败时，脚本仅在确认首页还是本次版本时尝试回退 Cloudflare。若无法确认归属，先查看 Cloudflare 部署记录。后端与数据库不会随网页一起回退。
- 若新后端不兼容，先在 Railway 固定上一个已验收的完整提交标签，并核对数据库兼容性。在 GitHub 撤销问题改动，待新的生产镜像生成后恢复 `production` 标签与自动更新，再验收。数据库变更应先兼容旧网页，待新版本稳定后再清理旧字段。

## 历史参考：独立空库与本地工作站部署

先用独立的空数据库验证上线。网页服务与 Python 服务可以使用同一个 PostgreSQL 实例。网页使用 `quantpilot_web`，后端使用另外的数据库或模式，避免两套同名表互相覆盖。使用 Supabase 时，将两套表所在的模式保留在 Data API 的暴露范围之外。

1. 部署后端。在 Python 3.12 环境安装 `backend/requirements.txt`，从 `backend` 目录运行 `uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"`。设置 `ENVIRONMENT=production`、`DEBUG=false`、`DATABASE_URL` 和随机生成的 `INTERNAL_SERVICE_SECRET`。如果使用 Supabase 会话连接池，为后端数据库角色设置独立的默认 `search_path`。服务启动时初始化后端表。健康检查使用 `GET /healthz`。
2. 初始化网页数据库。从 `frontend` 运行 `npm ci` 和 `npx drizzle-kit push`。通过机密环境提供具有建表权限的 `DIRECT_DATABASE_URL`。网页运行时的 `DATABASE_URL` 可以使用权限受限的账号，仅赋予 `quantpilot_web` 内业务所需的访问权限。
3. 部署 Next.js 网页。设置 `BACKEND_URL`、`DATABASE_URL`、`BETTER_AUTH_URL`、至少 32 字符的随机 `BETTER_AUTH_SECRET`，以及与后端一致的 `INTERNAL_SERVICE_SECRET`。让浏览器通过网页域名访问，保持 `NEXT_PUBLIC_API_URL` 为空。
4. 开通管理员。从 `frontend` 运行 `node scripts/create-admin.mjs`，通过受保护的环境变量提供 `DATABASE_URL`、`ADMIN_EMAIL` 和 16 至 128 字符的 `ADMIN_PASSWORD`。同一邮箱已经存在时，脚本会保留现有账号。打开 `/login` 登录。
5. 验证访客可以查看首页和策略列表，确认访客访问券商账户或写入交易设置会被拒绝。登录后验证私有模拟账户能正常读取。若启用 GitHub 定时任务，将同一个后端数据库连接放入仓库的 `DATABASE_URL` 机密，避免定时任务把产出写在临时磁盘上。

早期试用环境若已在 `public` 建过网页表，请先备份并确认表归属，再按需迁移到 `quantpilot_web`。部署脚本不会自动搬移或覆盖原有表。

### 历史方案 A（本地工作站）

下列旧方案仅供了解历史本地部署依赖。当前生产站使用上方的全云端流程。

1. **保留云端 Supabase PostgreSQL（`quantpilot_web`）**：继续承载 Better Auth 管理员会话与云端配置，无需改动表结构。
2. **本地主力工作站（`~/.quantpilot`）**：在本机运行 `./scripts/qp_local.sh start`（默认开启 `RUNTIME_MODE=local_research`、`QUANTPILOT_DATA_ENV=research`、`QUANTPILOT_DATA_PROFILE=toolkits_v2`），本地维护 SQLite WAL + `float64` Parquet/DuckDB + 通达信盘后包缓存。
3. **Cloudflare Named Tunnel 零信任穿透**：在 Cloudflare Zero Trust 创建固定域名 Named Tunnel（支持 `/api/market/stream` SSE 流，勿使用缓冲 SSE 的临时 `trycloudflare.com`）指向本机 `http://127.0.0.1:8000`，并配置 Access Service Token（`CF_ACCESS_CLIENT_ID` / `CF_ACCESS_CLIENT_SECRET`）与 `INTERNAL_SERVICE_SECRET` 构成双层鉴权。
4. **本机休眠自动降级 R2 脱敏快照**：本机定时执行 `./scripts/qp_local.sh publish-r2`（或 `backend/.venv/bin/python backend/worker.py --mode publish-r2-snapshot`）将公开脱敏快照上传至 Cloudflare R2；在 Worker 环境变量中设置 `R2_SNAPSHOT_BASE_URL` 后，当本机离线或 Tunnel 返回 `502/503/504/521-524/530` 时，公开只读 `GET` 路由自动降级返回 R2 快照并附带 `X-QuantPilot-Edge-Fallback: r2-snapshot` 响应头。

### 历史 Vercel 部署

当前 CI 不发布 Vercel。以下是旧环境的故障排查记录。

若遇到报错 `Command "cd frontend && npm ci" exited with 1`，通常只有以下两个原因：
1. 分支尚未合入 `main`（旧分支仓库根目录仍残留历史 `vercel.json`，在已设置 Root Directory 为 `frontend` 的项目里重复执行 `cd frontend` 会直接找不到目录）——合入最新 `main` 即可恢复，仓库已通过自动测试禁止根目录重新引入 `vercel.json`。
2. Vercel 控制台 `Settings → Build & Development Settings` 中手工开启了 `Install Command` 的 Override（覆盖值仍为 `cd frontend && npm ci`）——确认 `Root Directory` 为 `frontend` 并关闭 `Install Command` / `Build Command` 的手工覆盖，让 Vercel 自动读取 `frontend/vercel.json` 即可。

### 历史环境运维清单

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
