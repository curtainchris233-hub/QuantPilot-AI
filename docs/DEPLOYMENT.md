# QuantPilot AI 可选服务端部署

个人使用和开发以本机为默认入口，见[本地启动与数据维护](LOCAL_OPERATION.md)。本机网页、回测、数据库和本机研究调度独立运行。下文适用于需要多人访问或维护原托管环境的情况，自行管理的 PostgreSQL 也适用。

## 可选远程访问

远程访问不是本地系统的运行前提。完整系统（Python 计算、持久数据库、回测和常驻任务）应继续运行在 Mac mini 或自行管理的服务器上；CDN 或静态网页托管不能替代这些服务。

- 只用 Cloudflare Workers 托管网页时，需要另行提供受保护的后端入口，并核验 Node 兼容性、依赖审计、登录边界和线上数据合同。静态页面能打开不等于业务闭环可用。
- 需要从手机或外部网络访问完整系统时，优先使用带身份策略的私有 Tunnel（例如 Cloudflare Tunnel + Access）连接到本机或单一 VPS。不得把 Python、数据库、任务调度或真实交易管理端口直接暴露到公网。
- Cloudflare Containers 等付费资源不属于默认部署条件，也不得因本地运行就自动启用。当前免费账号不具备该能力；未获明确授权时不升级套餐、不产生费用。
- 2026-12-06 的本地审计只验证了临时目录中的 Workers 静态构建与页面路由；没有完成可用的远程后端、身份策略、真实远程复验或正式切换，因此不把远程访问标为已通过。相关状态继续保留在 [54 项台账](qp54/54项开发与验收跟踪表.csv)。

同日的临时账户预览已实际部署成功，九个页面可打开；健康接口与真实报价因没有远程 Python 后端返回 `502 BACKEND_UNREACHABLE`，账户接口返回 `503 AUTH_UNCONFIGURED`。临时地址不作为正式入口，也不接入本机数据库。详见 [S0 审计证据](qp54/evidence/S0-基线审计-20261206.md)。

先用独立的空数据库验证上线。网页服务与 Python 服务可以使用同一个 PostgreSQL 实例。网页使用 `quantpilot_web`，后端使用另外的数据库或模式，避免两套同名表互相覆盖。使用 Supabase 时，将两套表所在的模式保留在 Data API 的暴露范围之外。

1. 部署后端。在 Python 3.12 环境安装 `backend/requirements.txt`，从 `backend` 目录运行 `uvicorn main:app --host 0.0.0.0 --port "${PORT:-8000}"`。设置 `ENVIRONMENT=production`、`DEBUG=false`、`DATABASE_URL` 和随机生成的 `INTERNAL_SERVICE_SECRET`。如果使用 Supabase 会话连接池，为后端数据库角色设置独立的默认 `search_path`。服务启动时初始化后端表。健康检查使用 `GET /healthz`。
2. 初始化网页数据库。从 `frontend` 运行 `npm ci` 和 `npx drizzle-kit push`。通过机密环境提供具有建表权限的 `DIRECT_DATABASE_URL`。网页运行时的 `DATABASE_URL` 可以使用权限受限的账号，仅赋予 `quantpilot_web` 内业务所需的访问权限。
3. 部署 Next.js 网页。设置 `BACKEND_URL`、`DATABASE_URL`、`BETTER_AUTH_URL`、至少 32 字符的随机 `BETTER_AUTH_SECRET`，以及与后端一致的 `INTERNAL_SERVICE_SECRET`。让浏览器通过网页域名访问，保持 `NEXT_PUBLIC_API_URL` 为空。
4. 开通管理员。从 `frontend` 运行 `node scripts/create-admin.mjs`，通过受保护的环境变量提供 `DATABASE_URL`、`ADMIN_EMAIL` 和 16 至 128 字符的 `ADMIN_PASSWORD`。同一邮箱已经存在时，脚本会保留现有账号。打开 `/login` 登录。
5. 验证访客可以查看首页和策略列表，确认访客访问券商账户或写入交易设置会被拒绝。登录后验证私有模拟账户能正常读取。若启用 GitHub 定时任务，将同一个后端数据库连接放入仓库的 `DATABASE_URL` 机密，避免定时任务把产出写在临时磁盘上。

早期试用环境若已在 `public` 建过网页表，请先备份并确认表归属，再按需迁移到 `quantpilot_web`。部署脚本不会自动搬移或覆盖原有表。

## 按需发布到原 Vercel 项目

现有 Vercel 项目因套餐用量暂停，不能把其地址当作当前可访问入口。恢复前必须先处理套餐、凭据、数据合同和回退条件；本地启动与代码检查不依赖该步骤。

Vercel 网页项目的根目录设为 `frontend`。PR 的预览由 Vercel 的 GitHub 集成构建，正式版由 GitHub Actions 发布。两者都使用 [网页部署配置](../frontend/vercel.json)，并由 `frontend/package.json` 中的 `engines.node = "22.x"` 锁定与 CI 一致的 Node 22 运行时。

若遇到报错 `Command "cd frontend && npm ci" exited with 1`，通常只有以下两个原因：
1. 分支尚未合入 `main`（旧分支仓库根目录仍残留历史 `vercel.json`，在已设置 Root Directory 为 `frontend` 的项目里重复执行 `cd frontend` 会直接找不到目录）——合入最新 `main` 即可恢复，仓库已通过自动测试禁止根目录重新引入 `vercel.json`。
2. Vercel 控制台 `Settings → Build & Development Settings` 中手工开启了 `Install Command` 的 Override（覆盖值仍为 `cd frontend && npm ci`）——确认 `Root Directory` 为 `frontend` 并关闭 `Install Command` / `Build Command` 的手工覆盖，让 Vercel 自动读取 `frontend/vercel.json` 即可。

如需恢复原托管站点，从 GitHub Actions 手动运行 `main` 上的 CI 并勾选 `publish_legacy_cloud`。普通提交、PR、普通手动检查和视觉候选截图都只运行检查。显式发布仍要求三项检查通过、数据授权与完整快照满足发布合同。可选的 GitHub 计划任务还需仓库变量 `QP_ENABLE_HOSTED_WORKER=true`，仅在明确选择托管调度时设置。

仅在显式发布时，仓库所有者需为原 Vercel 团队配置 GitHub Actions 机密 `VERCEL_TOKEN`。缺少机密时，该发布任务以非零状态退出。原后端项目还需设置 `VERCEL_SUPPORT_LARGE_FUNCTIONS=1`。

若要执行生产发布，还必须提供已验证的管理员 Better Auth 会话 Cookie，保存为 Actions 机密 `QP030_ADMIN_SESSION_COOKIE`（完整 `Cookie` 请求头值）。这个 Cookie 会作为真实网页会话发送给 Next.js 网关；不得用后端服务密钥或伪造的角色请求头代替。缺失、过期或权限不足时，发布合同保持不可发布并退回非零状态。

## 发布数据合同（QP-030）

正式发布脚本 `scripts/deploy_vercel.sh` 在切换前抓取一份只读快照，切换后按同一合同复读并比较；比较逻辑在 `scripts/qp030_release_contract.py`。合同失败会回退上一版，而不是用本地构建结果代替线上验收。

发布还必须先通过 QP-034 行情质量门禁。脚本直接读取 `docs/qp38/证据/QP-034-行情成交量复权4H-20261205/audit-summary.json`，只有同时满足以下条件才进入 Vercel 暂存：

- 证据必须带有机器可读的源码绑定；绑定 commit 必须是当前发布 commit 或其祖先，源码摘要必须等于当前 commit 的 QP-034 源码摘要，审计源文件必须干净；
- 至少 600 个已授权标的日，且授权行覆盖全部证据行；
- 没有 `PROHIBITED` 或 `NOT_VERIFIED` 来源行；
- OHLCV 形状矩阵与成交量单位矩阵全部通过；
- 未独立核验成交量为 0、隔离成交量为 0；
- 日线正式验收与四市场 4H 正式验收均为 `PASS`。

QP-034 证据应在 `scripts/qp034_evidence.py` 所列源码已经干净提交后生成。之后加入证据文件本身不会改变这组源码的摘要，因此发布 commit 可以是审计 commit 的后继；门禁会用源码摘要证明两者包含完全相同的 QP-034 源码，而不是只相信证据中手写的 commit。

当前 QP-034 证据仍为 `FAIL`，所以生产发布会被明确阻断，不会先切换再补证据。

### 合同字段

| 类别 | 匿名读取来源 | 必须不下降的字段 |
| --- | --- | --- |
| 自选 | `GET /api/engine/universes` | 总自选数、分组数、每个分组数量 |
| 行情覆盖 | `GET /api/securities/coverage?include_items=false` | 目录总数、来源身份数、A–D 各层分子与分母、各市场目录及层级计数 |
| 发布日报 | `GET /api/engine/autopilot/daily-brief` | 是否可用、生成标记、共振标的数、影子盘运行数与虚拟成交数 |
| 历史记录 | `GET /api/engine/formal-signals?...`、`GET /api/engine/deployments` | 正式信号总数、策略部署数、运行数与虚拟成交汇总 |
| 模拟账本 | `GET /api/engine/autopilot/status`、`GET /api/engine/deployments/{id}/virtual-account` | 策略数、运行数、虚拟成交/成交单/账本订单/净值曲线/信号记录数 |
| 子系统 | `GET /api/settings/health` | 每个 `subsystems_v2` 的坏状态不得从 0 变 1，坏状态总数与阻断数不得增加 |

模拟账本固定使用发布前快照中“虚拟成交数最多”的策略，发布后复读同一个策略 ID；ID 变化按失败处理。合同同时要求覆盖接口返回 `coverage.items_included=false` 与 `quote_requests_issued=0`；接口若返回逐条标的本身或非零行情请求数，快照直接判失败。核心目录、自选总数和覆盖层级字段发布后消失也按失败处理，不能把字段缺失当成合法的 0；只有获批隐私重置中明确被移除的自选分组可按移除处理。

### 管理员数据

以下接口需要管理员登录，必须由 `QP030_ADMIN_SESSION_COOKIE` 对应的真实会话来核验；脚本会逐个读取并把结果绑定到前后快照，不会以 0、样例数据或本地值补齐：

- `GET /api/workbench/watchlist`
- `GET /api/workbench/watchlist/groups`
- `GET /api/workbench/watchlist/import/runs`
- `GET /api/trading/portfolio/overview`
- `GET /api/reports/daily`
- `GET /api/signals/daily-brief`

任何管理员接口被匿名读取到 HTTP 200 都属于严重失败，发布会立即阻断，不会降级为“未验证”。未提供管理员会话时，HTTP 401/403 只能证明匿名边界存在，管理员字段仍记为 `unverified`；只要 `unverified` 非空，预发布门禁便拒绝。管理员 Cookie 已配置但被接口拒绝时属于硬失败，不会伪装成“未验证”。`PARTIAL` 只是诊断状态，不能放行生产。

每份快照还必须带有本次发布的 commit、新旧网页部署 ID、新旧引擎部署 ID、随机 nonce、源码摘要和抓取时间。比较时会拒绝不同 URL、不同 commit、不同部署 ID、不同源码摘要、重复或倒序时间，以及旧快照复用。

### 一次性隐私目录重置例外

默认要求目录、来源身份数、自选与分组不下降。经批准的隐私目录重置可以在一次发布中把公开目录从 721 条降为 32 条；只有同时满足以下条件才启用：

```text
QP_PRIVACY_CATALOG_RESET_APPROVED=1
pre_catalog_count >= 721
post_catalog_count == 32
```

例外只放宽覆盖接口中与内置目录直接相关的计数（目录总数、来源身份数、A–D 各层、各市场目录/层级及逐条排除原因）。排除原因会随目录成分改变而出现或消失，不能拿旧目录的原始排除数直接约束新公开样例。公开自选样例总数与分组数、个人自选总数与分组数、日报、历史、模拟账本、子系统故障和其他字段都不在例外范围，仍按非回归处理。实际使用时日志和 JSON 报告会明确写入：

重置后仍要求公开目录不少于 32 条，A–D 四层均不得归零；A 层至少 32 条，B/C/D 至少 1 条，各层分母必须等于公开目录总数且分子不得超过分母。分组比较按稳定分组 ID 逐个比较数量，某一个分组下降不能用另一个分组增加来抵消。

```text
privacy reset exception used: 721→32
```

下一次发布若目录仍为 32，`pre_catalog_count < 721`，例外不会再启用。

GitHub Actions 从仓库变量 `QP_PRIVACY_CATALOG_RESET_APPROVED` 读取这个开关。只在获批的那一次发布设为 `1`，发布完成后立即删除该变量，避免后续发布误用。

### 本地复跑

`--source-digest`、`--expected-source-digest` 和 `--qp034-source-digest` 必须是 64 位 SHA-256 十六进制摘要，不能使用 `example` 之类的占位值。先根据当前提交生成实际摘要；下面注释中的值仅展示合法格式。

`capture` 必须同时传入本次发布与上一版的网页、引擎部署 ID；示例中的四个 `dpl_...` 值需要替换为真实部署 ID。`--ledger-deployment-id` 仅在复读已选定的模拟账本时使用。

```bash
RELEASE_COMMIT="$(git rev-parse HEAD)"
SOURCE_DIGEST="$(
  git ls-tree -r --full-tree "$RELEASE_COMMIT" |
    python3 -c 'import hashlib, sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())'
)"
QP034_SOURCE_DIGEST="$(
  python3 scripts/qp030_release_contract.py qp034-source-digest \
    --commit "$RELEASE_COMMIT"
)"
# 64 位摘要格式示例：0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef

# 只读抓取当前线上快照
python3 scripts/qp030_release_contract.py capture \
  --base-url https://quantpilot-ai-rust.vercel.app \
  --label local-preflight \
  --release-commit "$RELEASE_COMMIT" \
  --deployment-id dpl_exampleweb \
  --engine-deployment-id dpl_exampleengine \
  --previous-deployment-id dpl_examplepreviousweb \
  --previous-engine-deployment-id dpl_examplepreviousengine \
  --nonce 0123456789abcdef0123456789abcdef \
  --source-digest "$SOURCE_DIGEST" \
  --output /tmp/qp030-before.json

# 比较两份快照
python3 scripts/qp030_release_contract.py compare \
  --before /tmp/qp030-before.json \
  --after /tmp/qp030-after.json \
  --require-identity \
  --expected-commit "$RELEASE_COMMIT" \
  --expected-source-digest "$SOURCE_DIGEST" \
  --expected-base-url https://quantpilot-ai-rust.vercel.app \
  --qp034-source-digest "$QP034_SOURCE_DIGEST" \
  --report /tmp/qp030-report.json

# 单独检查 QP-034 发布门禁
python3 scripts/qp030_release_contract.py qp034-gate \
  --release-commit "$RELEASE_COMMIT" \
  --source-digest "$QP034_SOURCE_DIGEST"
```

退出码：`0` 为全部合同项已验证且无回归；`1` 为下降、新违规、管理员项未验证、QP-034 未通过或快照身份不完整。发布脚本只接受 `0`，不接受 `2` 或其他条件放行。合成样本与反例测试位于 `backend/tests/test_qp030_release_contract.py`。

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
