# QuantPilot AI 重构与迁移实施总方案（方案 A：本地主力 + Cloudflare `$0` 边缘层 + 双全栈数据源）

> **定稿日期**：`2026-12-06`  
> **基准提交**：`main @ a119ab9`（PR #61–#63 已合入，全站九页视觉合同 `36/36`、像素回归 `19/19`、OpenAPI 零漂移）  
> **锁定策略**：**方案 A（`$0/月` 本地全功能主力引擎 + Cloudflare Workers 边缘壳 + Named Tunnel 实时穿透 + R2 离线快照降级）** · **保留云端 Supabase PostgreSQL（`quantpilot_web` 登录认证与配置表）** · **双全栈数据源第一批核心能力优先打通**。

---

## 一、背景与痛点根因

1. **Vercel Hobby 配额超量根因**：
   - 双端 Serverless 部署：不仅 `frontend/` 在 Vercel，连包含 `polars` / `duckdb` / `pyarrow` / `scipy` / `lightgbm` / `skfolio` 的 Python FastAPI 后端也被部署为 Vercel 大函数，冷启动耗时长且持续消耗 Fluid Compute GB-Hours；
   - 单页请求双倍放大：首页与模拟交易页并发发出 10–23 个 `/api/qp/*` 请求，同时计费 Next.js BFF 与 Python 后端；
   - CI 每次 `main` 合并双端暂存部署并轮询冷启动；
   - `quant_worker.yml` 每日 20+ 次远程唤醒 Vercel `/api/cron/autopilot`。
2. **原有新数据源接入处于离线死锁**：
   - `backend/data_gateway/access_policy.py` 与 `upstream_adapters.py` 虽已登记 `global-stock-data`（`v2.3.0`）与 `a-stock-data`（`v3.10.5`），但此前仅实现了 4 个离线解析函数且无 HTTP 执行器，未接入 `gateway.py`；生产仍依赖旧 `yahoo_v8`/`yfinance` 主链，且 `providers.py` 存在科创板成交量乘以 100 倍、美/港股 `PB` 下标错位、未提取成交额与换手率、未识别僵尸停牌报价等历史口径问题。
3. **存储瓶颈实测结论（`QP-028`）**：
   - 本地 SQLite WAL 实测 68 张表、78,017 行、仅 `20.65 MiB`，索引查询 P95 `0.063 ms`。盲目将后端 68 张 SQLAlchemy 表改写至 Cloudflare D1 不仅工程量大，还会撞上 D1 免费版每日读写行数硬封顶。因此后端维持 **本地 SQLite WAL + 本地 Parquet/DuckDB**，云端继续保留既有 **Supabase PostgreSQL（`quantpilot_web`）** 承载 Better Auth 管理员会话与云端配置。

---

## 二、方案 A 目标架构

```mermaid
flowchart TB
    subgraph Edge["Cloudflare 边缘层（替代 Vercel · $0 出站费）"]
        CFW["Cloudflare Workers\n(Next.js 15 OpenNext + Workers Static Assets)"]
        R2["Cloudflare R2 (10GB 免费)\n脱敏公开快照 snapshots/edge/*.json"]
        ZTT["Cloudflare Named Tunnel (cloudflared)\n+ Access Service Token + INTERNAL_SERVICE_SECRET"]
    end

    subgraph CloudAuth["既有云端认证层（保留）"]
        SUPA["Supabase PostgreSQL (quantpilot_web)\nBetter Auth 管理员会话与配置"]
    end

    subgraph Local["本地主力研究与算力引擎 (~/.quantpilot)"]
        API["FastAPI (:8000) + Worker\nRUNTIME_MODE=local_research / QUANTPILOT_DATA_PROFILE=toolkits_v2"]
        DB["SQLite WAL + 本地 float64 Parquet / DuckDB\n通达信盘后包按交易日单次归档"]
        GW["Data Gateway V2 (transport.py + global_sources.py + cn_sources.py)\n按源滑动窗口限流 + 东财串行抖动锁 + 9 类故障分级"]
    end

    CFW --> SUPA
    CFW -->|"本机在线实时穿透（支持 SSE）"| ZTT
    CFW -->|"本机离线/Tunnel 530 自动降级"| R2
    ZTT --> API
    API --> DB
    API -->|"publish-r2-snapshot"| R2
    API --> GW
```

### 关键设计约束

- **本地目录隔离**：`scripts/qp_local.sh` 默认将 `QUANTPILOT_USER_DATA_DIR` 设为 `~/.quantpilot`，独立保存 SQLite 库、Parquet 湖、通达信盘后包缓存、日志与 `0600` 权限的 `LOCAL_SESSION_TOKEN`，确保个人 724 自选清单永不进入 Git 仓库。
- **Cloudflare Named Tunnel 零信任双重鉴权**：
  - 使用固定域名 Named Tunnel（不用临时 `trycloudflare.com`，因其缓冲不支持 `/api/market/stream` SSE）；
  - 前端 BFF 在配置 `CF_ACCESS_CLIENT_ID` 与 `CF_ACCESS_CLIENT_SECRET` 时自动附加 Cloudflare Access Service Token 请求头，配合 `INTERNAL_SERVICE_SECRET` 构成双层鉴权；
  - `getClientIp()` 优先采信 Cloudflare 边缘可信头 `cf-connecting-ip`。
- **本机休眠/关机自动降级 R2 快照**：
  - 本机定时执行 `python backend/worker.py --mode publish-r2-snapshot`（或 `./scripts/qp_local.sh publish-r2`），将公开脱敏后的 `workbench_bootstrap.json`、`workbench_pulse.json`、`market_overview.json`、`autopilot_status.json`、`daily_brief_latest.json`、`formal_signals.json` 写入 R2；
  - 当云端 BFF 检测到本机 Tunnel 不可达（超时或 HTTP `502/503/504/521-524/530`）且请求为公开只读 `GET` 时，自动从 R2 返回脱敏快照并附带 `X-QuantPilot-Edge-Fallback: r2-snapshot` 响应头，保持真实快照时间戳与降级态，绝不伪造实时行情。

---

## 三、双全栈数据源合规分层与第一批接入清单

### 1. 环境 × 合规四级（S / B / C / D）调度原则

- **S 级（官方公共域/开放接口）**：SEC EDGAR（限速 `<=8 req/s`，强制真实 `SEC_EDGAR_USER_AGENT`）、美国劳工部 BLS/ETA（每日 `<=25` 次 + 1 小时缓存 + 强制署名与取数日期）、美联储 / 纽约联储 / 美国财政部、深交所官方交易日历——全环境合规，按规范署名与限流。
- **B 级（主动公开非商用）**：FINRA Reg SHO 每日空头成交量与做空余额——本地研究与个人私有部署启用，公网商用禁止再分发。
- **C 级（站点前端接口，仅个人研究）**：腾讯、新浪、东财、通达信官网盘后包、CBOE 期权与波动率——在 `local_research` / `QUANTPILOT_DATA_ENV=research`（本机主力引擎）下作为第一优先级主源；公网多用户生产直连继续保持默认拒绝（`DENY`），仅通过本机脱敏聚合快照间接服务。
- **D 级（Yahoo / Nasdaq）**：在 `QUANTPILOT_DATA_PROFILE=toolkits_v2` 模式下默认退出主链，仅在显式开启 `ALLOW_TIER_D_PROVIDERS=true` 时作为末位兜底。

### 2. 第一批核心打通能力（本轮落地）

| 市场 / 域 | 上游仓库与固定版本 | 第一批已落地能力与关键排坑点 |
| :--- | :--- | :--- |
| **美股 / 港股报价与 K 线** | `global-stock-data` (`v2.3.0 @ b7f2202`) | 腾讯美/港（修正美股 `PB=51`、港股 `PB=58`）、新浪美/港报价、东财 `push2` 美/港报价（补齐 `amount` 成交额与 `turnover_rate` 换手率）；新浪美股日 K（回溯至 1984）、腾讯港股前复权日/60m K 线 |
| **美/港财报、期权、空头与美国宏观** | `global-stock-data` (`v2.3.0 @ b7f2202`) | SEC EDGAR（XBRL + Form 4 `10b5-1`）、东财 `GMAININDICATOR`（美股 49 字段 / 港股 75 字段，带 `REPORT_DATE` PIT）、CBOE 全链希腊字母与 VIX 期限结构（`VIX9D~VIX1Y` contango/倒挂）、FINRA Reg SHO 每日空头成交（`BRK.B -> BRKB`）、BLS 23 指标与官方 iCalendar 发布日程 |
| **A 股报价、K 线、盘后包与精确复权** | `a-stock-data` (`v3.10.5 @ 0121f1e`) | 腾讯实时行情（`37` 成交额万元、`38` 换手率、`44/45` 流通/总市值、`46` PB、停牌/老码僵尸报价标 `STALE`）；腾讯三入口轮换 K 线（落实 `v3.10.1 #57` 科创板 `688/689` 成交量为「股」其余为「手」）；通达信官网每日盘后包（单交易日单次下载缓存、补齐北交所与真实成交额 `amount`）；新浪复权因子（落实 `v3.10.4 #64` 基金/ETF 份额折算 `s` 与累计分红 `u` 公式 `raw/s - u`） |
| **A 股真实逐笔订单流、公告与快讯** | `a-stock-data` (`v3.10.5 @ 0121f1e`) | 腾讯 `getMingxiV2` 当日逐笔（落实 `v3.10.5 #66` 整秒分界 `>=5` 笔接头去重 + 收盘成交额 `min(笔数+1, 0.1%+1000)` 容差对账），A 股订单流升级为 `TRUE` 档位；深交所官方交易日历；新浪 A 股财报三表；巨潮沪深北公告；财联社电报（本地 `md5(sha1)` 零 Key 签名）与华尔街见闻 7×24 快讯及宏观日历（兼容 `importance=0`） |

### 3. 二期扩展能力（已完成落地）

- `a-stock-data`（`backend/data_gateway/cn_phase2_sources.py`）：东财涨停/炸板/跌停/昨涨停打板四池与情绪温度计（`/api/market/cn/limit-board`）、全市场与个股龙虎榜 TOP5 席位及机构净额（`/api/market/cn/dragon-tiger`）、可转债条款与实时转股溢价率（`/api/market/cn/convertible-bonds`）、国内六大期货交易所实时行情/主力日 K/A50 期指/上金所黄金现货（`/api/market/cn/futures`）、深市互动易与沪市上证 e 互动问答（`/api/market/cn/investor-qa/{symbol}` 并接入公司情报）；
- `global-stock-data`（`backend/data_gateway/global_phase2_sources.py`）：SEC EDGAR Form 4 内部人逐笔交易（含 `10b5-1` 计划识别，`/api/market/sec/insider-trades/{symbol}` 并接入公司情报）与 13F 机构季度持仓明细（`/api/market/sec/holdings-13f/{cik}`）、台湾证交所/柜买中心官方 OpenAPI（`/api/market/tw/quote/{code}`）、美国能源信息署 EIA 周度石油/天然气库存与参考现货价（`/api/market/macro/eia-energy`）、BIS 全球央行政策利率与 ECB 利率/汇率（`/api/market/macro/global-rates`）。

---

## 四、里程碑与验证门禁

- **M0（止血与本地底座）**：停用 CI 自动双发 Vercel、切断 `quant_worker.yml` 默认唤醒 Vercel、落地 `scripts/qp_local.sh`、`GET /api/workbench/bootstrap` 与 `worker.py --mode publish-r2-snapshot`。
- **M1–M3（数据网关 V2 与第一批接线）**：修复 `providers.py` 三处口径缺陷、扩展 `StockQuote`/`HistoricalBar` 可空 `amount` 与 `turnover_rate`、落地 `transport.py`/`global_sources.py`/`cn_sources.py` 并以 `QUANTPILOT_DATA_PROFILE=toolkits_v2` 无破坏接入全链路。
- **M4–M5（Cloudflare 边缘迁移与全门禁验收）**：新增 `frontend/wrangler.jsonc`、`scripts/deploy_cloudflare.sh`、`frontend/src/lib/edgeSnapshots.ts`、升级 BFF 支持 `cf-connecting-ip` / `CF-Access` / R2 离线降级，前端个股与趋势页接入真实 `amount`/`turnover_rate`（缺失严格保留「不可用」，视觉像素基线零变更）。

所有变更须通过仓库 6 项硬门禁：`security_scan.py`、`check_data_egress.py`、`check_ui_copy.py`、`check_noqa_budget.py`、`check_openapi_sync.py`、全量后端 `pytest`、前端 `tsc / lint / vitest / build`、布局合同 `test:design` 与视觉回归 `test:visual`。
