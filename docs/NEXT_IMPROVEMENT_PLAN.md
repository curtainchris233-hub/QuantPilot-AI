# QuantPilot AI 下一阶段完善计划完整工程规格书（全开放主站演进版）

> **文档状态**：已确认并启动执行（`2026-12-12`）  
> **基准日期**：`2026-12-12`（Asia/Shanghai，UTC+8）  
> **产品形态决策**：**单域名渐进全开放** —— 统一对外主站域名（`https://qp.16150587.xyz`），零登录门槛向所有访客开放全部研究、看盘、选股、回测、策略实验室与公开模拟盘展示；访客个人自选/规则/复盘快照先落本机浏览器并支持 JSON 导入导出；仅系统凭据、全局调度与站点管理通过 `/admin` 受保护路径留给站长；同时叠加公共限流防刷并预留下一阶段多用户云账号平滑升级路径  
> **视觉与交互唯一准绳**：后续所有页面设计与 UI 改版均以 [apple-design-skill](https://github.com/naplesblue/apple-design-skill)（`e81692d`）为准，涵盖其 `SKILL.md`、`design-system.md`、`tokens.css`、`components.md`、`patterns.md`、`icons.md`、`motion.md`、`review.md`、`checklist.md` 与 `reference.html`（量化业务涨跌色与图表色保留 AA 语义对比度，详见第 9.3 与 11.1 节）  
> **代码基线**：`origin/main` = `011ab95`（Railway 线上一致）；执行分支 `feat/p0-open-web-gateway-and-fixes`  
> **工程窗口**：按 1 个研发小组估算 **6 周工程开发**；发布授权、域名 Access 规则迁移、Resend 真实邮件条件、72 小时 + 5 个交易日观察窗口、真实前向模拟样本均独立计时  
> **安全与诚实红线**：`TRADING_LIVE_ENABLED=false` 保持锁定，真实资金交易继续关闭；API 密钥/数据库/邮件发信/内部定时接口绝不对公网开放；禁止演示数据冒充真实行情，禁止未验证策略进入正式提醒，任何验收项以实测证据为准

---

## 1. 本轮目标与全开放单域名总体架构

### 1.1 核心目标（North Star）

本轮围绕三条主线推进：

1. **终结“双站割裂”，建成单域名全开放主站并修复安全与发布缺口（Step 0 + P0）**：
   - 将本地工作区增量与 `origin/main@011ab95` 对齐；
   - 把自有主域名 `https://qp.16150587.xyz` 从“仅站长 1 人可进的封锁工作台”转为**全开放公开主站**（`quantpilot-web.871238480.workers.dev` 308 规范跳转或同源开放，彻底消除两套体验）；
   - 修复边缘网关角色头伪造隐患（`RC-07`），将后端已开放的 85+ 公开读接口与 24 条计算接口打通至公开主站并配合边缘缓存与公共限流，彻底消除“未预置标的 404 / 策略中心 503”的残缺体验；
   - 修复每日信号过期 `403` 与快照新鲜度口径，并对历史策略证据完成只读盘点与独立复算。
2. **交付“免登录即用 + 次日可复盘”的完整个人研究闭环（P1）**：
   - 任何访客打开主站无需注册即可：维护本机自选池 → 用一句话创建或编辑规则 → 确认范围与冻结版本并调用真实 Python 后端回测 → 查看全约束组合结果与公开模拟账本 → **次日回到首页直接看到自选/规则的新增、退出与数据缺失变化** → 点击直达原规则、个股触发图、研报证据与模拟账本，并支持一键导出/导入个人配置 JSON；
   - 站长在同一主域名通过 `/admin` 登录后可无缝管理全局云端策略、官方模拟盘、定时任务与系统连接，与访客隔离互不干扰。
3. **建立可核验的云端稳态运行基线并为后续多用户云账号留好接口（S6 + Phase 2 预留）**：
   - 公开主站稳定连续运行 `>=72h` 且 `>=5` 个适用交易日，验证免费额度占用、防刷限流与调度零重复；
   - 个人数据结构采用统一版本化 Schema，后续接入自助注册多用户云账号时可一键将浏览器本地数据无损迁移上云。

### 1.2 单域名全开放架构与权限分层图

```mermaid
flowchart TB
    Visitor["任意公网访客\n(零登录门槛)"] --> MainDomain["统一主站域名\nhttps://qp.16150587.xyz"]
    Owner["站长本人\n(通过 /admin 触发 CF Access OTP)"] --> MainDomain
    Legacy["旧 workers.dev 域名"] -- "308 规范跳转" --> MainDomain

    MainDomain --> Edge["Cloudflare Edge Worker\n1. 强制剥离客户端伪造的 X-QuantPilot-* 头\n2. 校验可选 CF_Authorization RS256 JWT\n3. 公共计算路由 IP 限流 (429)"]

    Edge -- "无 JWT → 强制 role=public" --> PublicTier["全开放公开层 (免登录)\n- 热门首页/市场: KV 快照 (<50ms)\n- 85+ 读接口: 实时代理 Railway + Edge Cache\n- 24 条计算接口: 实时代理 Railway + 限流\n- 个人自选/规则/本地复盘: 浏览器 localStorage + JSON 备份"]
    Edge -- "有效站长 JWT → role=admin" --> AdminTier["站长运维管理层 (同域名受保护)\n- 系统凭据/LLM/通知设置\n- 官方策略审批/云端模拟盘维护\n- 手动/审计调度与对账"]

    PublicTier --> Backend["Railway Python 后端\n(service_auth.py 严格按 role 鉴权)\nTRADING_LIVE_ENABLED=false 锁死"]
    AdminTier --> Backend
```

### 1.3 端到端交付依赖与六周排期总览

```mermaid
flowchart LR
    S0["Step 0\n工作区与 main 对齐\n(011ab95 + 3项工程修复)"]
    P01["P0-01\n单域名全开放网关/\n安全修复/限流与版本核验"]
    P02["P0-02\n快照新鲜度/信号过期\n与通知链路"]
    P03["P0-03\n历史策略证据盘点\n与正式提醒准入"]
    P14["P1-04\n访客本地工作台/跨日复盘\n与全池增量扫描"]
    P15["P1-05\n组合全约束统一\n与公开模拟账本对账"]
    P16["P1-06\n研究证据/双因子复算\n与7页+8人公开实测"]
    S6["发布后 07 (S6)\n72h + 5交易日\n开放站稳态与配额观察"]

    S0 --> P01
    S0 --> P02
    S0 --> P03
    P01 --> S6
    P02 --> S6
    P03 --> P14
    P03 --> P15
    P01 --> P14
    P14 --> P16
    P15 --> P16
    P16 --> S6
```

| 优先级 | 任务编号与名称 | 建议窗口 | 负责角色 | 前置依赖 | 核心完成判据（DoD） |
|---|---|---|---|---|---|
| **Step 0** | 工作区与远端 `main` 对齐 | 第 1 周（Day 1） | 发布维护 / 后端 | 无 | 基于 `origin/main@011ab95` 干净合入 3 处工程增量，全量门禁通过 |
| **P0** | 01 单域名全开放网关、防刷限流与版本核验 | 第 1 周 | 发布维护 / 前端 / 后端 | Step 0 + `CLOUDFLARE_API_TOKEN` | `qp.16150587.xyz` 免登录全开放、修复 `RC-07` 头伪造、打通 85+ 读与 24 计算路由、`/admin` 站长隔离与公共 429 限流生效、双端版本可核验 |
| **P0** | 02 快照新鲜度、信号过期与通知链路 | 第 1–2 周 | 云端运维 / 后端 | Step 0 | `signal_expiry` 首次与同窗口防重实跑通过；快照区分生成/行情/休市/漏跑；邮件链路分态验收 |
| **P0** | 03 历史策略证据清理与正式提醒准入 | 第 1–2 周 | 策略研究 / 后端 / 前端 | Step 0 | `rsi_reversion@v2` 与对照候选完成独立复算；6 类旧记录准确降级/标注；独立复算脚本纳入固定门禁 |
| **P1** | 04 访客本地闭环、跨日复盘与全池增量扫描 | 第 2–4 周 | 产品 / 前端 / 后端 | P0-01、P0-03 | 访客免登录即可保存自选/规则并次日在首页看新增/退出/缺失与 JSON 备份；站长云端同步一致；721 股扫描可恢复且 10% 增量耗时小于全量一半 |
| **P1** | 05 组合全约束统一与公开模拟账本对账 | 第 3–4 周 | 量化 / 后端 / 前端 | P0-03 | 现金缓冲/换手/紧急退出/整手接入回测与模拟；同输入逐日对账差额为 0；公开模拟页展示回填与前向分栏及差额原因 |
| **P1** | 06 研究解释、双因子复算与公开站体验实测 | 第 5–6 周 | 研究 / 前端 / 验收 | P1-04、P1-05 | 事实/推断/反方/失效条件逐条挂证据；2 因子独立复算进回归；遵循 `apple-design-skill` 完成 7 页×4 视口×深浅与 8 位真实访客免登录验收 |
| **发布后** | 07 持续运行观察（S6） | 发布后 `>=72h` 且 `>=5` 适用交易日 | 云端运维 / 验收 | P0-01、P0-02 | 观察期内应执行班次全留痕，重复处理 / 越权 / 账本差错 / 实盘开启均为 0，免费配额与限流实测留档 |

---

## 2. 当前现状核查矩阵（2026-12-12 实证基线）

### 2.1 线上服务、后端开放度与前端能力实测现状

| 核查域 | 2026-12-12 实测结果 | 证据来源 | 对“全开放主站”的直接含义 |
|---|---|---|---|
| **当前域名割裂状态** | `qp.16150587.xyz` 被整站 Cloudflare Access 锁死仅站长可见；`quantpilot-web.871238480.workers.dev` 处于受限演示态（未预置标的返 404、`strategy-lab/overview` 返 503、页面无 `X-QuantPilot-Build`） | [cloudflare-edge-worker.mjs](../frontend/cloudflare-edge-worker.mjs) · [wrangler.jsonc](../frontend/wrangler.jsonc) | 必须把 `qp.16150587.xyz` 升级为免登录公开主站，仅对 `/admin*` 施加 Access 保护 |
| **后端已有的公开能力** | 后端 [service_auth.py](../backend/security/service_auth.py) **已内置 85+ `PUBLIC_READ_ROUTES` 和 24 条 `PUBLIC_COMPUTE_ROUTES`**（含任意标的实时行情/K 线/财报/评分/研报/趋势/期权、策略库/版本/公开模拟账本/正式信号、DSL 编译与评估/全套回测/选股扫描/因子评估） | [service_auth.py](../backend/security/service_auth.py) | 后端天然支持全开放研究与计算，真正卡住体验的是旧边缘网关只放行了 15 条 POST 并把 GET 截留在静态预置包里 |
| **前端已有的本地持久化基础** | 前端 [byokVault.ts](../frontend/src/lib/byokVault.ts) 与 [localPriceAlerts.ts](../frontend/src/features/signals/localPriceAlerts.ts) **已实现浏览器本地自选股、沙箱策略、筛选预设、价格监控和导出清空** | [byokVault.ts](../frontend/src/lib/byokVault.ts) · [localPriceAlerts.ts](../frontend/src/features/signals/localPriceAlerts.ts) | 只需扩展为统一版本化 `VisitorWorkspaceStore`（补齐 DSL 冻结规则与次日复盘快照）即可零登录支撑个人闭环 |
| **Railway 后端** | `GET /healthz?deep=true` 返回 `HEALTHY`；版本 `4.6.0`、`git_sha=011ab95`；`TRADING_LIVE_ENABLED=false`；GHCR 镜像发布绿色通过 | [DEPLOYMENT.md](DEPLOYMENT.md) | 新增公开计算接口并发/IP 限流保护，防止全开放后免费额度被爬虫打满 |
| **GitHub CI 网页发布** | `011ab95` 的 4 项代码检查全绿；`deploy-cloudflare` 因缺 `CLOUDFLARE_API_TOKEN` 显式 `NOT DEPLOYED` | [ci.yml](../.github/workflows/ci.yml) | 补齐 `CLOUDFLARE_API_TOKEN` 与 `PUBLIC_BASE_URL` 即可恢复自动化发布与回滚 |
| **每日云端任务** | 13:48 手动触发 `Cloud Daily Pipeline`（Run `48938221132`）完成 10 份 KV 快照发布，但 `signal_expiry` 因缺 `X-QuantPilot-User-Role: admin` 返回 `403` | [cron-daily-pipeline.yml](../.github/workflows/cron-daily-pipeline.yml) | 合并修复并复验同窗口防重 |
| **策略研究与前向模拟** | `rsi_reversion@v2` 存储 OOS `+110.78%` 与当前 Wilder 独立复算冲突；10 个虚拟部署含 11-13 建仓回填，纯前向窗口不足 14 天/10 笔 | [47_V2.1_S5_baseline.md](audit/47_V2.1_S5_baseline.md) · [48_V2.1_S5_independent_audit.md](audit/48_V2.1_S5_independent_audit.md) | 全开放面向公众展示前，必须先清理旧验证标签并把回填与前向分开展示 |

### 2.2 GitHub Secrets / Variables 实时核查表

通过 `gh secret list` 与 `gh variable list` 实测（只记录键名，不涉任何值）：

| 类型 | 键名 | 实时状态 | 缺口与影响 |
|---|---|---|---|
| Secret | `CLOUDFLARE_ACCOUNT_ID` | **已配置** | 已就位 |
| Secret | `CLOUDFLARE_API_TOKEN` | **缺失（阻断）** | **唯一阻断 `deploy-cloudflare` 的凭据缺口** |
| Secret | `PUBLIC_BASE_URL` | **缺失（隐患）** | [ci.yml](../.github/workflows/ci.yml) 传入 [deploy_cloudflare.sh](../scripts/deploy_cloudflare.sh)，建议配置为统一主站 `https://qp.16150587.xyz` |
| Secret | `INTERNAL_SERVICE_SECRET` | **已配置** | 需与 Railway 后端和 Cloudflare Worker Secret 保持一致 |
| Secret | `NEON_DATABASE_URL` | **已配置** | 用于 Daily Pipeline 直连降级兜底 |
| Secret | `RESEND_API_KEY` / `ALERT_EMAIL_FROM` / `ALERT_EMAIL_TO` | **已配置** | 账号尚无已验证自有域名；Railway 侧 `RESEND_WEBHOOK_SECRET` 仍未配置 |
| Variable | `CLOUD_SIGNAL_EXPIRY_ENABLED` | **`true`** | 已开启，待合并 `cron-daily-pipeline.yml` 的 admin 身份头修复后生效 |

### 2.3 本轮盘点已定位的 8 项代码级根因

| 编号 | 精确落点 | 根因说明 | 对应任务 |
|---|---|---|---|
| **RC-01** | [wrangler.jsonc](../frontend/wrangler.jsonc) | `assets.run_worker_first` 仅列 5 个前缀，不含 `"/"`、`"/strategy*"`、`"/settings*"` 等，静态 HTML 绕过 Worker 导致缺少 `X-QuantPilot-Build` 响应头 | P0-01 |
| **RC-02** | [ci.yml](../.github/workflows/ci.yml) + [deploy_cloudflare.sh](../scripts/deploy_cloudflare.sh) | `PUBLIC_BASE_URL` 未配置，脚本 `if [[ -n "${PUBLIC_URL}" ]]` 直接跳过发布后探活与自动 `wrangler rollback` | P0-01 |
| **RC-03** | [cloudflare-edge-worker.mjs](../frontend/cloudflare-edge-worker.mjs) | 边缘网关仅向后端代理 15 条 POST 路由（比后端 `PUBLIC_COMPUTE_ROUTES` 少 9 条），且把 85+ 公开 GET 接口（含任意标的 K 线/研报、`strategy-lab/overview`、`market/macro`）截留在静态预置包导致大量 `404` / `503` / 残缺占位 | P0-01 |
| **RC-04** | [cron-daily-pipeline.yml](../.github/workflows/cron-daily-pipeline.yml) | `mark_snapshot()` 无条件将每次新生成的快照硬编码写死为 `snapshot_status="STALE_SNAPSHOT"`、`quality_status="STALE"` | P0-02 |
| **RC-05** | [check_snapshot_freshness.py](../scripts/check_snapshot_freshness.py) | 未拦截 `age_hours < 0`（未来时间戳），也未校验主体字段非空 | P0-02 |
| **RC-06** | [portfolio_backtester.py](../backend/engine/portfolio_backtester.py) & [deployment_runner.py](../backend/engine/deployments/deployment_runner.py) | 运行时硬编码 `cash_buffer=0.0`，未传入 `max_turnover`、`current_weights`、`min_notional` 与整手步长，导致与预览层 `consistency.same=false` | P1-05 |
| **RC-07（安全高危）** | [cloudflare-edge-worker.mjs](../frontend/cloudflare-edge-worker.mjs) | `handlePublicApi` 转发请求时复制了客户端全部头，且仅在缺少该头时才写 `public`——**若公网匿名请求自行伪造 `X-QuantPilot-User-Role: admin`，Worker 会连同 `INTERNAL_SERVICE_SECRET` 原样透传至后端！** 必须改为强制剥离客户端全部 `X-QuantPilot-*` 头并由网关按验签结果覆写 | P0-01 |
| **RC-08（开放防护）** | [cloudflare-edge-worker.mjs](../frontend/cloudflare-edge-worker.mjs) + 后端公开计算入口 | 全开放后公网任意 IP 可高频调用回测/全池扫描/AI 合成，尚缺统一的边缘+后端限流与并发闸门 | P0-01 |

---

## 3. Step 0 · 前置收敛：工作区与远端 `main` 对齐

- 核对本地 29 个与 `origin/main@011ab95` 完全一致的同步副本（0 字节独有差异），提取 3 个有效工程修复增量（`cron-daily-pipeline.yml`、`test_s3_closure_fixes.py`、`wrangler.jsonc`），将本地 `main` 快进至 `011ab95` 并切出干净特性分支 `feat/p0-open-web-gateway-and-fixes` 合入增量。
- 通过条件：`HEAD` 父提交为 `011ab95`；无旧副本覆盖、无个人路径、无临时产物；通过 [security_scan.py](../scripts/security_scan.py) 与 [check_openapi_sync.py](../scripts/check_openapi_sync.py)。

---

## 4. P0-01 · 单域名全开放网关、防刷限流与版本核验

> **建议窗口**：第 1 周 · **负责角色**：发布维护、前端、后端 · **关联根因**：`RC-01`、`RC-02`、`RC-03`、`RC-07`、`RC-08`

### 4.1 单域名全开放改造与站长 `/admin` 路径隔离

1. **Cloudflare Zero Trust Access 策略调整（手动配置 + 留痕）**：
   - 将自有主域名 `qp.16150587.xyz` 上的 Access 应用范围从整站 `qp.16150587.xyz/*` 收窄为**仅保护 `/admin` 与 `/admin/*`**（**必须先上线修复 `RC-07` 和限流的新版 Worker 与后端后再收窄 Access**）；
   - 所有公网访客访问 `https://qp.16150587.xyz/` 及 7 个主页面零登录墙直接可用；
   - 站长本人访问 `https://qp.16150587.xyz/admin` 完成一次 Email OTP 后，Cloudflare 在主域名下种入 `HttpOnly` 的 `CF_Authorization` RS256 JWT Cookie，随后跳转回主站自动解锁站长管理能力；
   - 旧地址 `quantpilot-web.871238480.workers.dev` 通过 `CANONICAL_PUBLIC_ORIGIN` 配置对非内部/Webhook 流量返回 `308` 规范跳转至 `https://qp.16150587.xyz`（或未配置时同源运行全开放模式）。
2. **重写 Worker 身份解析与彻底修复 `RC-07` 头伪造漏洞**（[cloudflare-edge-worker.mjs](../frontend/cloudflare-edge-worker.mjs)）：
   - **安全铁律（所有 `/api/*` 入口第一时间执行）**：构造全新 `fwdHeaders`，**无条件剥离客户端传入的任何 `X-QuantPilot-*` 内部头**，严禁透传客户端自报身份；
   - 若请求携带 `Cf-Access-Jwt-Assertion` 或 `CF_Authorization` Cookie，调用 `verifyCfAccessJwt(request, env)` 进行 RS256 JWKS 验签并核对 `CF_ACCESS_AUD`：
     - 验签通过 → 赋予 `role = "admin"`，向前端 `/api/qp/session` 返回 `admin` 会话，放行全部受保护管理接口；
     - 无 Cookie 或验签失败 → 静默回落为 `role = "public"`（不阻断普通页面浏览，仅访问 `/admin` 页面或私有管理 API 时要求登录或返回 `401 AUTH_REQUIRED`）。

### 4.2 打通全开放 85+ 读接口与 24 条计算接口（修复 `RC-03`）

1. **L1 · 热门公共快照（KV 优先 + 后端回源兜底，目标 `<50ms`）**：
   - `workbench/bootstrap`、`workbench/pulse`、`market/overview`、`market/sectors*`、`engine/autopilot/status`、`reports/daily/latest`、`engine/formal-signals`；优先读 `SNAPSHOTS_KV`，KV 缺失时自动回源 Railway。
2. **L2 · 全站 85+ 实时只读接口（实时代理 Railway + Cloudflare Edge Cache `60s–300s`）**：
   - 将 [cloudflare-edge-worker.mjs](../frontend/cloudflare-edge-worker.mjs) 的公开 GET 路由与 [service_auth.py](../backend/security/service_auth.py) 的 `PUBLIC_READ_ROUTES` 对齐，并向 `PUBLIC_READ_ROUTES` 补充 `GET /api/strategy-lab/overview`（`public` 角色脱敏返回）、`GET /api/reports/daily/latest`、`GET /api/workbench/bootstrap` 与 P1 新增的 `GET /api/engine/changes/daily-diff`；
   - 任意美/港/A/加密标的均由后端实时提供行情、评分、基本面与研报并经边缘缓存分摊流量；后端不可达时降级到离线预置包或明确 `503`。
3. **L3 · 全量 24 条公开计算 POST 接口（实时代理 Railway + 强限流 + 失败关闭）**：
   - 将 `PUBLIC_STATELESS_POST_PATHS` 扩充对齐到后端全部 **24 条 `PUBLIC_COMPUTE_ROUTES`**（补齐 `engine/compile`、`engine/dsl/evaluate`、`engine/indicators/preview`、`scoring/custom-evaluate`、`strategy-lab/factors/evaluate`、`backtest/cash-parking`、`engine/signals/optimize`、`engine/portfolio/validate-matrix`、`engine/evolution/run`、`intelligence/analyze-event`）；
   - 保持 5 种计算状态响应头契约（`ok` / `upstream-error` / `unavailable` / `unconfigured` / `invalid-config`），失败严格关闭，不静默回退旧边缘 JS 第二套公式。
4. **严格保护的站长独占路由（非 `admin` 恒返回 `401/403`）**：
   - `/api/settings/credentials`、`/api/settings/connections`、`/api/settings/llm`、`/api/settings/config`、`/api/settings/adapters`、`/api/settings/quota`、`/api/admin/*`、`/api/internal/*`、`/api/strategy-lab/approvals*` 及云端写库/实盘交易路径。

### 4.3 面向公网的防刷限流与免费额度护栏（解决 `RC-08`）

| 路由类别 | 边缘层（Cloudflare WAF / Worker） | 后端层（FastAPI 轻量限流中间件） | 触发后行为 |
|---|---|---|---|
| **重型计算 POST**（全池扫描、组合回测、演化、蒙特卡洛、参数热力图、AI 合成） | 每 IP 每分钟 `10` 次 | 全局公开计算并发闸门（`max_concurrent=4`）+ 单 IP 滑动窗口 `12 次/分钟` | 返回 `HTTP 429`、`code: "PUBLIC_RATE_LIMITED"`、`Retry-After` 头 |
| **常规计算 POST**（单标回测、DSL 编译/试算、自定义评分、因子评估） | 每 IP 每分钟 `30` 次 | 单 IP `30 次/分钟` | 同上 `429` 优雅降级 |
| **实时只读 GET**（任意标的 K 线/研报/评分/市场） | Edge Cache 命中不计后端次数；未命中每 IP 每分钟 `60` 次 | 复用 4 源退避与缓存 | 命中缓存秒回，超频限流不拖垮上游 |
| **LLM 研报与 Copilot** | 公网优先返回确定性规则证据链或缓存研报 | 公网共享 LLM 每日调用上限（超额自动降级为确定性简报，提示访客可配本机 BYOK Key） | 防止公网刷爆站长 LLM 额度 |

### 4.4 构建版本可核验改造与发布自动回滚（修复 `RC-01` & `RC-02`）

- [wrangler.jsonc](../frontend/wrangler.jsonc) 将入口 HTML 路由（`"/"`、`"/screener*"`、`"/stock/*"`、`"/strategy*"`、`"/signals*"`、`"/trading*"`、`"/settings*"`、`"/admin*"`）纳入 `assets.run_worker_first`；
- [deploy_cloudflare.sh](../scripts/deploy_cloudflare.sh) 预渲染后生成 `cf-assets/_headers` 兜底注入 `X-QuantPilot-Build: ${NEXT_PUBLIC_BUILD_SHA}`，并将部署后探活升级为强制门禁（含 `/`、`/strategy/`、`/settings/` 构建头核对、`GET /api/strategy-lab/overview`、`POST /api/backtest/run`、伪造 `X-QuantPilot-User-Role: admin` 访问 `/api/settings/connections` 必须返回 `401/403`、以及后端 `/healthz?deep=true` `live_trading_enabled=false`），任一失败自动执行 `wrangler rollback --yes`。

---

## 5. P0-02 · 快照新鲜度、信号过期与通知链路

> **建议窗口**：第 1–2 周 · **负责角色**：云端运维、后端 · **关联根因**：`RC-04`、`RC-05`

1. **修复信号过期任务（`403 ADMIN_ROLE_REQUIRED`）与同窗口防重**：合入 [cron-daily-pipeline.yml](../.github/workflows/cron-daily-pipeline.yml) 的 `"X-QuantPilot-User-Role": "admin"` 与严格返回校验，保留 [test_s3_closure_fixes.py](../backend/tests/test_s3_closure_fixes.py) 回归用例，并在工作流末尾输出分步骤状态摘要表。
2. **按来源分账的快照契约与看门狗加固**：移除无条件硬编码 `STALE_SNAPSHOT`/`STALE`，显式区分 `snapshot_generated_at`、`market_data_as_of`、`market_calendar_state`、`snapshot_freshness_state` 与 `coverage`；加固 [check_snapshot_freshness.py](../scripts/check_snapshot_freshness.py) 拦截 `EMPTY_PAYLOAD`、`NO_TIMESTAMP`、`FUTURE_TIMESTAMP`（`age_hours < -0.083`）与 `STALE`（`>36h`），并接入 Daily Pipeline 回读校验。
3. **报告调度去重与 Resend 三态验收**：核对 [scheduler_ledger.json](../scripts/scheduler_ledger.json) 与 `background_job_runs` 防重；接续 [18_通知链路真实送达验证.md](audit/18_通知链路真实送达验证.md) 分三态核对（站内公开日报、服务商受理、Webhook 回执），缺自有发信域或 Railway `RESEND_WEBHOOK_SECRET` 时保持「待前提满足」。

---

## 6. P0-03 · 历史策略证据清理与正式提醒准入

> **建议窗口**：第 1–2 周 · **负责角色**：策略研究、后端、前端 · **前置证据**：[47_V2.1_S5_baseline.md](audit/47_V2.1_S5_baseline.md) · [48_V2.1_S5_independent_audit.md](audit/48_V2.1_S5_independent_audit.md)

1. **双候选固定输入独立复算**：对争议样本 `rsi_reversion@v2`（`SPY`, `rsi_period=8, oversold=34, overbought=66`, Wilder 唯一口径, 闭合日线, 75/25 切分, `$1/笔 + 5bps`, `NEXT_OPEN`）与 1 个拥有当前 `v2` 证据的对照候选使用 [verify_backtest_independent.py](../scripts/verify_backtest_independent.py) 复核，输入一致时逐笔一致且资金差额在币种精度内。
2. **独立复算纳入 CI 固定门禁**：在 [ci.yml](../.github/workflows/ci.yml) 的 `backend` 作业接入离线确定性校验：`verify_backtest_independent.py`、`verify_indicators_independent.py`、`verify_factor_causality.py`。
3. **6 类历史记录只读盘点与四处 UI 对齐**：扩展 [reconcile_formal_signals.py](../scripts/reconcile_formal_signals.py)（默认 `--dry-run`），覆盖两套策略表并按 6 类分类；除“可复现且达标”第 6 类外全部失去正式提醒（`FORMAL`）资格，保留原记录并统一在策略中心、信号、监控、模拟交易四处标注「旧规则待重验 / 研究观察」，彻底清除误导性「已验真」标签。

---

## 7. P1-04 · 访客本地个人工作台、跨日复盘与全池增量扫描

> **建议窗口**：第 2–4 周 · **负责角色**：产品、前端、后端 · **前置依赖**：P0-01、P0-03

1. **免登录个人持久化工作台（`VisitorWorkspaceStore`）+ 站长云端同契约**：
   - 基于 [byokVault.ts](../frontend/src/lib/byokVault.ts) 与 [localPriceAlerts.ts](../frontend/src/features/signals/localPriceAlerts.ts) 升级统一版本化本地存储（`workspace_schema: "v1"`），让任意公网访客免登录即可维护多分组自选、保存/冻结个人 DSL 规则（带不可变 `rule_version_hash` 与声明范围）、运行后端真实回测、记录跨日复盘基线，并支持**一键导出/导入工作区 JSON**（诚实标明「本机浏览器保存」，绝不伪装云端后台推送）。
2. **跨日变化摘要与 4 处一键深链**：
   - 新增 `GET /api/engine/changes/daily-diff`（输出 `entrants` / `exits` / `missing_data` / `baseline_reset`），访客本地规则复用同一确定性集合差算法；
   - 首页遵循 [apple-design-skill](https://github.com/naplesblue/apple-design-skill)「统一白面 + 细线分割」原则收纳跨日变化摘要，点击任一条目一键直达原规则版本、个股触发 K 线图（覆盖同日双 1h 与 41 条干扰记录）、触发详情与公开模拟账本；
   - 补齐 36/41/46/121/200/201 跨入口边界回归与三态覆盖（真实零命中 / 缺数据 / 预热不足）。
3. **全池扫描共享缓存、任务恢复与增量提速**：
   - 官方标准全池由每日云端任务刷新共享缓存，公网访客 `<3s` 直接可读最近完成结果；
   - 自定义/受控扫描按 `(owner_scope, scope_type, scope_key, rule_fingerprint)` 去重与恢复，持久化 `(symbol, last_evaluated_bar_hash, rule_fingerprint, adjustment_mode)` 增量缓存并统一全局重排；以 21 只与 ~721 只 5 轮实测验收增量一致性与**10% 更新增量耗时 `<50%` 同环境全量**。

---

## 8. P1-05 · 组合全约束统一与公开模拟账本对账

> **建议窗口**：第 3–4 周 · **负责角色**：量化、后端、前端 · **关联根因**：`RC-06`

1. **组合约束链收口到唯一真源**：升级 [portfolio_backtester.py](../backend/engine/portfolio_backtester.py) 与 [deployment_runner.py](../backend/engine/deployments/deployment_runner.py) 接入 `cash_buffer`、`max_gross_exposure`、`max_turnover`、`min_trade_threshold`、`current_weights` 与 [execution_model.py](../backend/backtest/execution_model.py) 整手/最小名义额；风控紧急退出优先级严格高于换手限制；更新 [portfolio_target_service.py](../backend/engine/portfolio_target_service.py) 使统一参数下 `consistency.same=true`，前端并列展示目标仓位、实际成交、差额原因（`ConstraintHit`）与费用明细。
2. **逐日独立对账与回填/前向公开分栏**：扩展 [verify_ledger_independent.py](../scripts/verify_ledger_independent.py) 做到同输入逐日对账无法解释差额严格为 `0`，覆盖停牌、涨跌停/T+1、部分成交与撤单、同 K 线重复事件、风控拒单/急停、`AI 建议与风控冲突` 6 类场景；在公开模拟页 `/trading` 显式分栏展示 `BACKFILL` / `REPLAY` / `FORWARD` 起止日、闭环笔数与净值，样本不足 `>=14` 自然日且 `>=10` 笔闭环维持研究状态。

---

## 9. P1-06 · 研究解释、双因子复算与 `apple-design-skill` 全站体验验收

> **建议窗口**：第 5–6 周 · **负责角色**：研究、前端、验收 · **前置依赖**：P1-04、P1-05

### 9.1 AI 研究简报证据可追溯、单行业可比与公网降级

- 每条 `fact` 附带 `evidence_id / source / as_of`，每条 `inference / devil_advocate / falsification_condition` 逐条挂证据或标明 `RULE_INFERENCE_NO_EXTERNAL_SOURCE`；
- 试点 1 个高覆盖行业（如美股半导体核心组）同业可比对照表（同财年、可比币种、PIT 披露日与样本数，缺值留空不补 0）；
- 共享 LLM 预算触顶时自动平滑降级为确定性规则简报，并提示访客可填本机 BYOK Key。

### 9.2 双代表因子独立复算与回归固化

- 选定 2 个高覆盖现有因子，独立复算 RankIC / ICIR / HAC t 值、1/5/10/20 日衰减、分层收益（1x/2x 成本）、滚动 OOS 与行业敞口，通过 [verify_factor_causality.py](../scripts/verify_factor_causality.py) 前缀截断校验，披露幸存者偏差与多空探索性声明，持久化 `n_trials` 并输出 FDR / Bonferroni 校正；固化为 pytest 回归测试。

### 9.3 遵循 `apple-design-skill` 的全站 7 页设计收口与 8 位真实访客实测

后续全部界面设计与改版以 [apple-design-skill](https://github.com/naplesblue/apple-design-skill)（`e81692d`）为**唯一最高视觉与交互准绳**：

1. **主题令牌收口与 `review.md` 全站审计**：
   - 收口唯一颜色真源 [globals.css](../frontend/src/styles/globals.css)：对照 `tokens.css` 清理退役 `--glacier-*` 别名与散落硬编码值；保留量化必需的行情涨跌色与图表图例色（AA 对比度），页面骨架严格保持冷灰白地面 `#f5f5f7` + 纯白实底 `#ffffff` + 灰度字阶（`#1d1d1f` / `#424245` / `#6e6e73`）+ 单一强调蓝 `#0071e3`；
   - 按 `review.md` 逐页审计 7 个主页面（`/`、`/screener`、`/stock/[symbol]`、`/strategy`、`/signals`、`/trading`、`/settings`）+ `/privacy` + `/terms` + `/admin`，**清零全部 P0 与 P1 违例**：
     - 同级条目统一为「单白面板 + `rgba(0,0,0,0.07)` 细线」，消除碎片化小卡片、彩色左边框、彩色浅底洗屏、装饰性 emoji 与 data-slop；
     - `backdrop-filter`（`saturate(180%) blur(20px)`）**仅允许**用于滚动后粘性顶栏（滚动边缘细线）、弹层/抽屉/Popover、彩色 CTA 三处，普通内容区严禁毛玻璃；
     - 系统字体栈（SF Pro / PingFang SC）、大标题负字距、长文行高 `>=1.85`、数字 `tabular-nums`、中英文半角空格；图标遵循 `icons.md`（Lucide 24px 线性网格、`currentColor` 灰度）；弹层遵循 `motion.md`（pointer-down 反馈、`--ease-spring`/`--ease-out-quart`、同路径进出、完整支持三种 `prefers-reduced-*`）；交互满足寻路四问、控件就近映射、内联校验与可撤销优先。
2. **7 页×4 视口×深浅主题真机浏览器核验与基线同步**：
   - 逐页通过 `checklist.md` 并对照 `reference.html`，核验正常态 / 空态 / 限流 429 态 / 不可达 503 态，在 `1536×864`、`1366×768`、`1024×768`、`390×844` × 深浅主题下验证零横向溢出、触控区 `>=44px`、`test:design`、`test:visual` 与 axe（0 critical/serious）；经审批后同步更新基线并写入 [实施记录.md](design/approved/实施记录.md)。
3. **8 位真实访客免登录任务实测**：
   - 第 1 周基线测 + 第 6 周交付复测直接开放 `https://qp.16150587.xyz` 给 8 位目标用户独立完成：任务 A（免登录建自选+一句话规则+回测+看模拟盘）目标 `>=7/8` 完成；任务 B（次日 1 分钟内定位并解释变化）目标 `>=7/8` 达标；真实用户、内部走查、自动化测试三类证据分栏存档。

---

## 10. 发布后阶段 · 07 持续运行观察（S6 · 72 小时 + 5 交易日）

- **窗口起点**：单域名全开放主站上线、Access 收窄至 `/admin*`、P0-01 与 P0-02 核验通过之时起算；与前向模拟（`>=14` 自然日 + `>=10` 闭环笔数）分别独立计时。
- **每日 7 项核对**：计划班次完整度（美/港/A/加密至少 5 个适用交易日 + 跨 72h）、公开快照年龄与缓存命中（`<36h`）、后端 `/healthz?deep=true` 与双端版本一致、5 类公开计算与 429 防刷限流、信号过期与模拟水位推进、日报/跨周周报与通知三态、公网免费配额与成本基线（70% 预警 / 85% 降载）。
- **四项零容忍指标**：重复处理 = 0、权限越界 = 0、账本差错 = 0、实盘开启 = 0。

---

## 11. 工程红线、全量验收门禁与发布/回滚 Runbook

### 11.1 必须沿用的项目红线（对齐 [AGENTS.md](../AGENTS.md)）

1. **指标唯一真源**：后端 `backend/quant_core/indicators.py`、前端 `frontend/src/lib/indicators.ts`（`check_indicator_singletons.py` 守护）。
2. **评分与撮合唯一入口**：3D 评级 `GET /api/scoring/evaluate/{symbol}` + `frontend/src/lib/scoreBands.ts`（`check_score_bands.py` 守护）；6D 标 `research_only`；收益/胜率/夏普走 `execution_model.py`。
3. **预热期与缺失诚实**：样本不足返回 `null`/`NaN`，禁止 `0`/`50`/`1.0` 冒充；平仓 `<10` 笔隐藏胜率。
4. **已收盘 K 线原则**：评级、回测与信号默认 `filter_closed_bars`。
5. **全开放下的最小权限底线**：网关头剥离（防伪造 `admin`）、后端 `require_admin_service`、`e2e_v45` 隔离测试、公共计算限流与 `TRADING_LIVE_ENABLED=false` 五道防线严禁弱化；严禁提交密钥、`.env` 或个人绝对路径。
6. **设计唯一准绳（以 `apple-design-skill` 为准）**：所有后续界面设计与改版遵循 [apple-design-skill](https://github.com/naplesblue/apple-design-skill)，视觉回归基线仅在经审批的设计对齐后更新，禁止为让报错通过而私改基线。

### 11.2 每次合并前标准检查命令

```bash
python3 scripts/security_scan.py
python3 scripts/check_ui_copy.py
python3 scripts/check_noqa_budget.py
python3 scripts/check_indicator_singletons.py
python3 scripts/check_score_bands.py

backend/.venv/bin/python scripts/export_openapi.py --out openapi/openapi.json
backend/.venv/bin/python scripts/generate_ts_client.py --openapi openapi/openapi.json --out frontend/src/lib/generated/openapi.ts
backend/.venv/bin/python scripts/check_openapi_sync.py

(cd backend && .venv/bin/python -m pytest -v)
(cd backend && .venv/bin/python ../scripts/verify_backtest_independent.py)
(cd backend && .venv/bin/python ../scripts/verify_indicators_independent.py)
(cd backend && .venv/bin/python ../scripts/verify_ledger_independent.py)

(cd frontend && npx tsc --noEmit && npx next lint --max-warnings=0 && npm test && npm run build)
(cd frontend && npm run test:design)
(cd frontend && npm run test:visual)
```

### 11.3 生产发布顺序与回滚 Runbook

- **严格上线顺序**：先合并并部署含 `RC-07` 修复 + 限流的 Worker 与后端 → 探活验证伪造 `admin` 头返回 `401/403` 与 5 类计算路由返回 `200` → **最后一步才在 Cloudflare Zero Trust 将 `qp.16150587.xyz` 的 Access 范围收窄为 `/admin*`**。
- **应急止血**：遇公网恶意刷量或安全缺陷时，30 秒内将 Access 临时恢复为 `qp.16150587.xyz/*`；网页层执行 `wrangler rollback <LAST_VERIFIED_VERSION_ID> --yes`，后端层在 Railway 回滚至上一登记镜像。

---

## 12. 风险缓解矩阵、未来演进与总验收台账

### 12.1 风险缓解矩阵

| 风险 ID | 风险描述 | 缓解措施 | 应急兜底 |
|---|---|---|---|
| **R-01** | 提前放开整站 Access 导致 `RC-07` 未修先暴露 | 严守上线顺序：先部署代码并通过伪造头回归，最后收窄 Access 至 `/admin*` | 30 秒恢复 Access 整站拦截 |
| **R-02** | 爬虫高频打爆 Railway/Neon/行情免费额度 | Edge Cache 吸收 GET + `robots.txt` 禁爬 `/api/*` + 边缘/后端分层 429 限流 + LLM 预算封顶 | 调严 WAF 限流或开启 Bot Fight Mode |
| **R-03** | 访客误以为本机保存已云端同步 | 明确标注「本机浏览器保存」并置顶一键 JSON 导出/导入备份 | Phase 2 多用户账号一键无损上云 |
| **R-04** | `wrangler deploy` 覆盖绑定导致主站 503 | 先核对 Dashboard 绑定并隔离预演；`keep_vars: true` + 强制探活自动回滚 | `wrangler rollback` |
| **R-05** | 组合全约束改变既有回测基线数值 | 未显式传参保持向后兼容默认，全约束新增独立回归与逐日对账 | `NORMALIZATION_MODEL` 版本戳区分 |
| **R-06** | 721 股增量缓存键遗漏导致结果偏差 | 键强制绑定 `(symbol, last_bar_hash, rule_fingerprint, adjustment_mode)` 并全局重排 | `force_full=true` 一键回退全量 |

### 12.2 非本轮范围与 Phase 2 演进接口

- **Phase 2 · 自助注册多用户云账号**：接入开源认证（邮箱 OTP / Google / GitHub）+ 核心表 `owner_id` 多租户隔离 + 一键导入本轮 `VisitorWorkspaceStore (workspace_schema: "v1")` 本地数据，解锁跨设备云同步与个人每日邮件推送。
- **其余暂缓项**：6 类新候选策略扩充与两套因子目录合并、券商只读同步（长桥等）、商业付费行情源、桌面端物理真机签收、实盘交易（`TRADING_LIVE_ENABLED=false` 长期锁定）。

### 12.3 逐项总验收台账（`AC-00` – `AC-26`）

| 编号 | 所属任务 | 验收项 | 客观通过标准 | 当前状态 |
|---|---|---|---|---|
| **AC-00** | Step 0 | 本地工作区与 `origin/main@011ab95` 对齐 | 0 旧副本覆盖，3 工程增量干净合入，安全扫描与 OpenAPI 0 漂移 | ✅ 已完成（执行分支已就位） |
| **AC-01** | P0-01 | 生产配置与绑定核对及隔离演练 | 主域名路由/KV/Access(`/admin*`)/Secret/Cron 核对留痕，隔离回滚成功 | ⏳ 待执行 |
| **AC-02** | P0-01 | 修复 `RC-07` 角色头伪造与站长隔离 | 伪造 `X-QuantPilot-User-Role: admin` 被剥离覆写为 `public`，管理接口恒返 `401/403`；`/admin` 登录后可管理 | 🟡 开发中 |
| **AC-03** | P0-01 | 单域名全开放主站与 85+ 读 / 24 计算路由打通 | `qp.16150587.xyz` 免登录畅通；任意标的读接口、`strategy-lab/overview` 与 24 条计算全通；`workers.dev` 308 规范跳转 | 🟡 开发中 |
| **AC-04** | P0-01 | 面向公网的边缘/后端防刷限流与 LLM 预算护栏 | 高频计算返 `429 PUBLIC_RATE_LIMITED` + `Retry-After`；LLM 预算触顶优雅降级 | 🟡 开发中 |
| **AC-05** | P0-01 | 网页与后端构建版本机器核验与自动回滚 | 主站 `/`、`/strategy/`、`/settings/` 含 `X-QuantPilot-Build`；`healthz?deep=true` `git_sha` 一致且 `live_trading_enabled=false` | 🟡 开发中（线上部署待 `CLOUDFLARE_API_TOKEN`） |
| **AC-06** | P0-02 | `signal_expiry` 鉴权修复与防重 | 匿名/低权限 `403`；云端授权实跑 `200`；同窗口重跑 `deduplicated=true` | 🟡 已合入分支，待云端实跑 |
| **AC-07** | P0-02 | 快照新鲜度语义与看门狗加固 | 区分生成/行情截止/休市/漏跑；空包/缺时间/未来时间/超 36h 准确判 FAIL | ⏳ 待执行 |
| **AC-08** | P0-02 | 报告调度去重与 Resend 三态核对 | 日报/周报防重；公开站内日报可读；邮件按前提分态留痕 | 🟡 部分受凭据/域名约束 |
| **AC-09** | P0-03 | `rsi_reversion@v2` 与对照候选独立复算 | 固定输入逐笔一致，资金差额在币种精度内 | ⏳ 待执行 |
| **AC-10** | P0-03 | 独立复算脚本接入 CI | CI `backend` 自动跑回测/指标/因子因果校验并全绿 | ⏳ 待执行 |
| **AC-11** | P0-03 | 6 类历史策略证据盘点与四处 UI 对齐 | 非第 6 类失去正式提醒资格，旧记录标「旧规则待重验」，0 残留「已验真」 | ⏳ 待执行 |
| **AC-12** | P1-04 | 访客免登录本地工作台与 JSON 备份恢复 | 无痕访客可维护自选与冻结规则、刷新保留、一键导出导入恢复 | ⏳ 待执行 |
| **AC-13** | P1-04 | 单条规则跨入口一致性与范围边界 | 36/41/46/121/200/201 边界全通，五入口名单/排名一致，成分留档 | ⏳ 待执行 |
| **AC-14** | P1-04 | 规则编辑与版本升级隔离 | 编辑 B 不影响旧冻结版本 A；显式升级后切换 B 并留版本审计 | ⏳ 待执行 |
| **AC-15** | P1-04 | 跨日变化摘要（新增/退出/缺失）与 4 处深链 | 首页查新增/退出/缺失，点击直达规则/图表/触发/账本，同日双 1h + 41 条干扰后可定位 | ⏳ 待执行 |
| **AC-16** | P1-04 | 全池扫描共享缓存、恢复与增量提速 | 已有结果 `<3s` 可读，无重复/跨账号污染，增量与全量一致，10% 增量耗时 `<50%` | ⏳ 待执行 |
| **AC-17** | P1-05 | 组合约束链运行时收口（现金/换手/退出/整手） | 预览/回测/模拟对齐；紧急退出不被换手锁死；页面显示目标/实际/差额与费用 | ⏳ 待执行 |
| **AC-18** | P1-05 | 模拟账本独立逐日对账与 6 类故障注入 | 无法解释差额 = 0；停牌/部分成交/撤单/重复事件/风控拒单/急停/AI冲突全通过 | ⏳ 待执行 |
| **AC-19** | P1-05 | 公开模拟盘回填与前向显式分栏 | `backfill`/`replay`/`forward` 分栏呈现起止日/笔数/净值，不足 14 天/10 笔维持研究态 | ⏳ 待执行 |
| **AC-20** | P1-06 | AI 研究证据逐条可追溯、单行业可比与公网降级 | 结论逐条挂证据或标规则推断；单行业同财年/币种/披露日无补 0；LLM 预算触顶降级 | ⏳ 待执行 |
| **AC-21** | P1-06 | 双代表因子独立复算与多重检验回归 | 2 因子独立复算、前视截断、行业敞口、幸存者/借券声明与 FDR 校正入回归 | ⏳ 待执行 |
| **AC-22** | P1-06 | `apple-design-skill` 全站审计与 7 页×4 视口×深浅验收 | `review.md` P0/P1 清零、清理 `--glacier-*`、玻璃仅三处、通过 `checklist.md`/`motion.md`/`icons.md` 与 `reference.html` 对照，4 视口×深浅 0 溢出、axe 0 serious | ⏳ 待执行 |
| **AC-23** | P1-06 | 8 位真实访客免登录主任务实测 | `>=7/8` 完成建自选+规则+回测；`>=7/8` 次日 1 分钟内定位并解释变化 | ⏳ 待执行 |
| **AC-24** | 07 (S6) | 72 小时 + 5 个适用交易日开放站持续观察 | 应执行班次全留痕，重复处理 / 权限越界 / 账本差错 / 实盘开启 = 0 | ⏳ 待发布后起算 |
| **AC-25** | 07 (S6) | 跨周周报与公网免费配额/限流基线归档 | 至少 1 次周报核验，归档请求量、耗时、写入量、限流命中与免费额度占用 | ⏳ 待发布后起算 |
| **AC-26** | 全局门禁 | 最终发布记录与回滚档案闭环 | 代码合并、自动检查、生产切换、线上 7 项验证、观察期五态分栏齐备，实盘维持关闭 | ⏳ 待执行 |
