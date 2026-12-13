# QuantPilot AI 2.0 — 金融数据源、免费资源审计与合规采集架构规范

> **文档编号**：`docs/v2_architecture/04_financial_data_sources_and_free_resources.md`  
> **架构基线**：QuantPilot AI 2.0（经 Round 2 交叉评审仲裁锁定：`Arbitration 2.1 / 2.3 / 6.1 / 6.2 / 6.4 / 8.0 #9`）  
> **实测证据基准**：`2026-12-13T03:50:12Z` – `2026-12-13T03:51:08Z` 本机 9/9 实时网络探针（Python 3.12.13、`yfinance 1.8.0`、`pandas 3.1.2`、`requests 2.34.2`）  
> **事实标签约定**：全文严格区分 `[已实测]`（2026-12-13 UTC 实机网络探针验证）、`[已核查条款]`（官方 API 文档与服务条款核查）、`[仲裁锁定]`（Round 2 跨组评审不可违背裁决）与 `[已知限制]`（物理与免费数据边界）。

---

## 1. 执行摘要与核心架构仲裁

QuantPilot AI 1.x 已在 `backend/data_gateway/` 建立了数据契约底座（`bar_contract.py`、`bar_validation.py`、`closed_bars.py`、`as_of_contract.py`、`pit_fundamentals.py`、`access_policy.py`、`source_registry.py`、`split_guard.py`）。迈向 **QuantPilot AI 2.0（离线优先个人研究 + 机构级可复现回测 + 可平滑演进至商业合规）** 过程中，全网条款审计与 9 项实时探针暴露出 **6 项必须正面应对的硬事实**，并经 Round 2 评审仲裁锁定了 **Phase 1–2 五源极简美股优先核心数据栈**。

### 1.1 六项不可回避的实测与合规硬事实

1. **`[已实测]` Stooq 自动化直连已彻底失效（永久移出自动源链）**：对 `nvda.us`、`spy.us`、`aapl.us`、`600519.cn`、`700.hk` 执行 `https://stooq.com/q/d/l/?s=<sym>&i=d` 自动化探针，**0/5 全部被浏览器 JS 反爬挑战拦截**（HTTP 200 返回 `<noscript>This site requires JavaScript to verify your browser.</noscript>` HTML 页，有效数据 0 行）。`[仲裁锁定]` **永久从自动备用源链中删除 Stooq**，仅保留人工浏览器下载离线归档（`stooq.com/db/h/`）后按用户本地 CSV 导入的能力。
2. **`[已实测]` Binance 现货 REST API 存在 HTTP 451 地域封锁，且 Public Data 归档时间戳已升级为 16 位微秒**：美国/受限司法辖区节点直连 `api.binance.com/api/v3/klines` 返回 **HTTP 451**（`Service unavailable from a restricted location`）；但 `data.binance.vision` 月/日度 ZIP 归档（HTTP 200，`1,471.5 ms`）与 `api.exchange.coinbase.com`（HTTP 200，`829.7 ms`，350 根日线）完全畅通。同时实测 `BTCUSDT-1d-2026-11.zip` 中 `open_time = 1795996800000000` 为 **16 位微秒时间戳**（2025 年起 Binance Spot 历史归档升级），下载解析器必须自适应识别 13 位毫秒与 16 位微秒，并强验 `.zip.CHECKSUM` SHA-256。
3. **`[已实测]` SEC EDGAR `companyfacts` 存在两大经典 PIT 陷阱**：对 `NVDA`（`CIK0001045810`，4.15 MB，627 个 US-GAAP 标签）实测证实：
   - **比较期重报覆盖初报日陷阱**：FY2025 营收 `\$130.497B` 首次申报于 `2025-02-26`（FY2025 10-K），在 FY2026 10-K（`2026-02-25`）比较栏以完全相同数值再次披露。若朴素取最新 `filed`，历史回测将错判“2026 年才知道 FY2025 财报”，造成整整 1 年的 PIT 错位。
   - **10-Q 现金流量表仅报 YTD 累计值陷阱**：`NVDA` 10-Q 中 `NetCashProvidedByUsedInOperatingActivities` 仅 Q1 为 90 天单季（`\$50.344B`），Q2（`\$74.421B`，181d）与 Q3（`\$122.675B`，272d）均只报年初至今累计值（`frame: null`），单季 OCF 必须通过同财年 `YTD(Q_n) - YTD(Q_{n-1})` 严格差分还原（Q2=`\$24.077B`、Q3=`\$48.254B`）。
4. **`[已实测]` 跨源成交量单位与宏观新鲜度存在显著差异**：
   - `600519.SH`（A 股）在 `2026-12-11` 收盘价两源一致（`1542.00 CNY`），但 Yahoo Finance 成交量为 `4,968,462 股`，腾讯公开接口返回 `49,685 手`（**100 倍单位差**）；港股 `0700.HK` 则两源价格（`347.20 HKD`）与成交量（`18,779,440 股`）完全 1:1 吻合。接入层必须强制执行 `tencent_a_share_lots * 100 -> shares` 转换并配置 100× 偏差阻断告警。
   - `CBOE Public CDN`（`VIX_History.csv`，`1.67 s`，9,336 行完整 OHLC，已更新至 `2026-12-11`）比 `FRED VIXCLS` CSV（`11.56 s`，仅 Close 且含 302 处 `.` 休市缺失，仅更新至 `2026-12-10`）**快 7 倍且新鲜 1 个交易日**。
5. **`[已核查条款]` Polygon.io 已更名为 Massive；FRED 禁止 ML/LLM 训练；OpenBB 为 AGPL-3.0**：
   - Polygon.io 已更名为 **Massive**（`massive.com` / `api.massive.com`，旧域名并行兼容），免费 Basic 档 `$0/月`、`5 req/min`、2 年 EOD，严禁个人外公开展示。
   - **FRED / ALFRED** 服务条款明确**禁止将数据用于训练或微调 ML/LLM 模型**，且混杂第三方版权序列（如 CBOE `VIXCLS`、S&P/Case-Shiller）。`[仲裁锁定]` 所有 FRED/ALFRED 序列落库硬标 `ai_training_allowed = 0`，**物理拦截其进入云端 LLM 上下文与任何 ML/因子训练管线**，仅限本地非训练宏观图表与 ALFRED 历史修正版 Vintage 核验。
   - **OpenBB Platform** 采用 **AGPL-3.0** 强传染许可，**正式拒绝作为核心运行时依赖**；`yfinance`（Apache-2.0）、`AKShare`（MIT）、`CCXT`（MIT）仅授予代码许可，**不赋予底层数据商用或再分发授权**。
6. **`[仲裁锁定]` Phase 1–2 收敛为 5 个 US-First 核心免费源（维护税压降至 `<= 4 hr/月`）**：拒绝 Phase 1 一次性铺开 20+ 脆弱爬虫源导致 `8–16 hr/月` 维护雪崩；其余扩展源全部下沉至 Phase 2+ 可选插件，并配合 **策略 × 数据三档准入硬门禁**，诚实对齐 10 大策略家族的真实数据供给边界。

---

## 2. 九项实时原型数据探针实测报告（`2026-12-13 UTC`）

> **探针运行窗口**：`2026-12-13T03:50:12.555Z` – `2026-12-13T03:51:08.217Z`（网络观测 HTTP `Date: Sun, 13 Dec 2026 03:50:13 GMT`，总耗时 `55.7 s`）。  
> **本机环境诚实披露**：`backend/.venv` 已安装 `yfinance 1.8.0` / `pandas 3.1.2` / `requests 2.34.2`；`akshare`、`baostock`、`ccxt`、`openbb` 未预装（已如实记录，未虚构结果）。

### 2.1 九项探针实测总览表

| # | 探针任务 | 实测端点 / 调用方法 | 结果 | HTTP | 耗时 (ms) | 行数 / 条目 | 实测日期区间 | 关键实测发现与工程结论 `[已实测]` |
| :-: | :--- | :--- | :-: | :-: | --: | --: | :--- | :--- |
| **1** | **美股证券主表** | SEC `company_tickers.json` + `company_tickers_exchange.json` | **OK** | 200 | 1,872.6 / 2,946.4 | **10,338** | 活跃快照 `2026-12-13` | 0 缺失 CIK/Ticker；交易所分布：`Nasdaq 4,336`、`NYSE 3,245`、`OTC 2,550`、`None 149`、`CBOE 44`、`TXSE 14`（德州证交所已入库）。**不含退市历史公司**。 |
| **2** | **美股日线 (`NVDA`/`SPY`/`AAPL`)** | `yfinance(2y, 1d, auto_adjust=False)` + Stooq CSV 对照 | **OK** *(Stooq 0/3)* | 200 | 6,979.2（总） | **1,503**（每只 501） | `2024-12-12` ~ `2026-12-11` | `yfinance` 3/3 完美（0 空值、0 OHLC 违规、含 8 条分红，NVDA 收 `\$127.53`、SPY 收 `\$705.29`、AAPL 收 `\$338.65`）；**Stooq 0/3 全遭 JS 反爬拦截返回 HTML（0 行）**。 |
| **3** | **美股 `60m` 与 RTH `4h` 聚合** | `yfinance(730d, 60m, prepost=False)` + RTH `4h` 聚合 | **OK** | 200 | 2,160.6（总） | **10,105** 根 `60m` → 各 **1,446** 根 `4h` | `2024-01-17T14:30Z` ~ `2026-12-11T20:30Z` | 实测 `730d` 覆盖 **1,059 自然日（~730 交易日）**；NVDA 5,054 根 / SPY 5,051 根 `60m`，严格按 RTH 聚合各得 1,446 根 `4h`（0 违规、0 盘外噪声，含 719 根 `RTH_PM_2H30M` 2.5h 收盘短棒）。 |
| **4** | **SEC XBRL Company Facts (`NVDA`)** | `data.sec.gov/api/xbrl/companyfacts/CIK0001045810.json` | **OK** | 200 | 4,348.0 | **627** US-GAAP 标签（4.15 MB） | 核验期 `2025-01-26` ~ `2026-10-25` | 完整解析最新 2 年报 + 2 季报（见 §2.2）；实证捕获**比较期重报覆盖初报日**与 **10-Q OCF 仅报 YTD 累计**两大陷阱。 |
| **5** | **FRED + 美财政部 + CBOE** | `fredgraph.csv` (`DGS10`/`VIXCLS`) + Treasury v2 + CBOE CDN | **OK** | 200 | 29,346.3（总） | **35,922** 总行 | `DGS10` 1962~`2026-12-10`；`VIX` 1990~`2026-12-11` | FRED CSV 慢（`12.98s`/`11.56s`）且含休市 `.` 缺失（DGS10 723 处、VIXCLS 302 处，最新 `4.93%`/`26.23`）；Treasury `2.08s` 返 5,057 总记录；CBOE CDN 仅 **`1.67s`** 返 9,336 行完整 OHLC（最新 `12/11` 收 `23.25`）。 |
| **6** | **A 股历史 (`600519.SH`)** | `yfinance('600519.SS')` + 腾讯 `sh600519 qfq` + Stooq | **OK** *(Stooq 0/1)* | 200 | 1,371.9（总） | `yf` **243** / 腾讯 **250** | `2025-12-02` ~ `2026-12-11` | `2026-12-11` 收盘价两源一致（`1542.00 CNY`），**成交量差 100×**（Yahoo `4,968,462 股` vs 腾讯 `49,685 手`）；腾讯延迟 `75.8 ms`；Stooq 遭 JS 拦截。 |
| **7** | **港股历史 (`0700.HK`)** | `yfinance('0700.HK')` + 腾讯 `hk00700 qfq` + Stooq | **OK** *(Stooq 0/1)* | 200 | 1,182.1（总） | `yf` **247** / 腾讯 **250** | `2025-12-08` ~ `2026-12-11` | `2026-12-11` 两源价格（`347.20 HKD`）与成交量（`18,779,440 股`）**1:1 精确一致**；腾讯 `78.6 ms`、Yahoo `243.1 ms`；Stooq 遭 JS 拦截。 |
| **8** | **加密历史 (`BTCUSDT`/`BTC-USD`)** | `data.binance.vision` 月包 + `api.binance.com` + Coinbase | **OK** *(REST 451)* | 200 / **451** / 200 | 1,471.5 / 819.5 / 829.7 | `vision` **30** / Coinbase **350** | `vision`: `2026-11-01~30`; Coinbase: `2025-12-29~2026-12-13` | `data.binance.vision` 200 OK 且检出 **16 位微秒**（`1795996800000000`）；**`api.binance.com` 返回 HTTP 451 封锁**；Coinbase Public 200 OK 返回 350 根日线（最新 `\$47,999.48`）。 |
| **9** | **CoinGecko + DefiLlama** | CoinGecko `/coins/markets` + DefiLlama `/v2/chains` | **OK** | 200 / 200 | 902.6 / 1,109.5 | **10** 币 + **426** 链 | 实时快照 `2026-12-13T03:49:53Z` | CoinGecko 返回 26 字段（BTC `\$48,004` / ETH `\$1,471.95`）；DefiLlama 返回 426 条公链 TVL（ETH `\$32.66B` / SOL `\$4.03B` / TRX `\$3.94B`），免 Key 高可靠。 |

### 2.2 探针 4（`NVDA` SEC EDGAR `CIK0001045810`）实测解析明细

以下数值直接摘自 `2026-12-13 UTC` 实机探针（营收 19 期年报 / 56 期单季；OCF 19 期年报 / 19 期单季 / 38 期 YTD 累计）：

| 报告期 | 表单 | 会计期间 (`period_start` ~ `period_end`, 天数) | **首次申报日 (`first_filed_date`)** | 最新出现申报日（含比较栏） | 营业收入 (`Revenues`) | 净利润 (`NetIncomeLoss`) | 经营现金流 (`OCF`) | PIT 工程判定说明 |
| :--- | :---: | :--- | :---: | :---: | --: | --: | --: | :--- |
| **FY2026 年报** | `10-K` | `2025-01-27` ~ `2026-01-25` (363d) | `2026-02-25` | `2026-02-25` | `\$215.938B` | `\$120.067B` | `\$102.718B` | `accn: 0001045810-26-000021`；`vintage_seq=1` |
| **FY2025 年报** | `10-K` | `2024-01-29` ~ `2025-01-26` (363d) | **`2025-02-26`** | `2026-02-25` *(比较栏重报)* | `\$130.497B` | `\$72.880B` | `\$64.089B` | `value_changed=False`；**PIT 必须锁 `2025-02-26`**，严禁覆盖为 `2026-02-25` |
| **FY2027 Q1** | `10-Q` | `2026-01-26` ~ `2026-04-26` (90d) | `2026-05-20` | `2026-05-20` | — | — | `\$50.344B` *(原生单季)* | `accn: 0001045810-26-000052`；Q2/Q3 OCF 差分基数 |
| **FY2027 Q2** | `10-Q` | `2026-04-27` ~ `2026-07-26` (90d) | `2026-08-26` | `2026-08-26` | `\$96.221B` *(单季)* | `\$59.688B` *(单季)* | **`\$24.077B`** *(差分还原)* | 10-Q 仅报 6M YTD OCF `\$74.421B`（181d），减 Q1 `\$50.344B` 还原 |
| **FY2027 Q3** | `10-Q` | `2026-07-27` ~ `2026-10-25` (90d) | `2026-12-09` | `2026-12-09` | `\$115.844B` *(单季)* | `\$65.287B` *(单季)* | **`\$48.254B`** *(差分还原)* | 10-Q 仅报 9M YTD OCF `\$122.675B`（272d），减 6M YTD `\$74.421B` 还原 |

---

## 3. 分级体系与 26 源 × 16 维全量限额合规总矩阵

### 3.1 四层权威与合规分级定义

- **Tier A（官方公开长期免费源）**：政府机构、证监会、央行或国际组织直接发布，属于公共域（`PUBLIC_DOMAIN`）或开放许可（CC BY），长期稳定且可用于本地缓存、科研及（遵循署名/免责条款下的）商用展示与 AI 分析。
- **Tier B（免费额度充裕的个人研究源）**：商业数据商、交易所或社区服务提供的免费层级或公开归档，极适合个人桌面研究，但普遍带有**禁止商用、禁止公开展示/再分发、频率限额或历史截断**边界。
- **Tier C（仅开源软件框架/客户端，非数据源本身）**：代码开源许可（MIT / Apache-2.0 / BSD / AGPL-3.0）**绝不赋予上游行情或网页数据使用权**，数据合规性完全受制于其调用的上游服务条款。
- **S1（用户自带授权 / BYOK）**：用户以其本人合法券商或数据订阅账户提供的只读凭据（如 Longbridge OpenAPI、IBKR、付费 Massive/Alpaca），严格隔离于 `USER_AUTHORIZED` 作用域，绝不向第三方转发。

### 3.2 全量 26 项数据源与开源仓 16 维合规矩阵

> 图例：`✅` 允许/支持 · `⚠️` 有条件允许（见备注） · `❌` 禁止/不支持 · `N/A` 不适用

| 数据源 / 工具 | 分级 | 免费? | 需注册? | 需 Key? | req/min | req/day | req/month | 历史深度 | 更新频率 | 实时/延迟 | 覆盖市场 | 个人研究 | 本地缓存 | 商用 | 公开展示 | 再分发 | 地域与特殊限制 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **SEC EDGAR API** (`data.sec.gov`) | **Tier A** | ✅ | ❌ | ❌ (须 User-Agent) | 600 (10/s) | 无硬上限 | 无硬上限 | 2009+ XBRL / 1994+ 文本 | 申报后分钟级 | 准实时披露 | 美股(全美申报) | ✅ | ✅ | ✅ | ✅ (注明来源) | ✅ (公共域) | 无；缺规范 User-Agent 返 403 |
| **US Treasury Fiscal Data** | **Tier A** | ✅ | ❌ | ❌ | 边缘公平限流 | 无硬上限 | 无硬上限 | 1990s–2000s+ | 日频/月频 | 官方发布同步 | 美国宏观/财政 | ✅ | ✅ | ✅ | ✅ | ✅ (公共域) | 无；`ai_training_allowed=1` |
| **BLS API v2** | **Tier A** | ✅ | ✅ (v2) | ✅ (v2) | 300 (50/10s) | 500 (v1:25) | ~15,000 | 每批 20 年(分段全史) | 月频/季频 | 官方同步 | 美国就业/通胀 | ✅ | ✅ | ✅ | ✅ (免责声明) | ✅ (公共域) | 无；`ai_training_allowed=1` |
| **BEA API** | **Tier A** | ✅ | ✅ | ✅ | 100 (≤100MB) | 无硬上限 | 无硬上限 | 1929+ (GDP/PCE) | 月频/季频 | 官方同步 | 美国 GDP/PCE | ✅ | ✅ | ✅ | ✅ (注明来源) | ✅ (公共域) | 超 30 err/min 封 1 小时 |
| **EIA API v2** | **Tier A** | ✅ | ✅ | ✅ | ~150 (<5/s) | ~216,000 | 无硬上限 | 数十年 | 周/月/日频 | 官方周报同步 | 能源库存/电力 | ✅ | ✅ | ⚠️ (库存公共域) | ⚠️ | ⚠️ (仅库存) | 第三方现货日价限研究参考 |
| **World Bank API** | **Tier A** | ✅ | ❌ | ❌ | 建议 <100 | 公平使用 | 公平使用 | 1960+ | 年频/季频 | 定期修订 | 全球宏观 | ✅ | ✅ | ✅ (CC BY 4.0) | ✅ (署名) | ✅ (署名) | 无 |
| **ECB Data Portal (SDMX)** | **Tier A** | ✅ | ❌ | ❌ | 公平使用 | 公平使用 | 公平使用 | 1999+ | 日频/月频 | 工作日更新 | 欧元区宏观/汇率 | ✅ | ✅ | ⚠️ (禁直接撮合结算) | ✅ (署名) | ✅ (注明来源) | 参考汇率仅估值基准 |
| **FRED / ALFRED API** | **Tier A*** | ✅ | ✅ (CSV免) | ✅ (CSV免) | 120 | 无硬上限 | 无硬上限 | 百年级 + ALFRED Vintage | 日/周/月/季 | 官方同步(T+1) | 美国与全球宏观 | ✅ | ⚠️ (禁批量对外) | ⚠️ (剔除第三方版权) | ⚠️ (官方声明) | ❌ | **`ai_training_allowed=0` 禁 ML/LLM 训练**；含 CBOE 等第三方版权 |
| **Alpaca Market Data (Free Basic)** | **Tier B** | ✅ | ✅ | ✅ | 200 | 无硬上限 | 无硬上限 | **7+ 年** (`1m–1d`) | WS 实时 IEX / REST 延迟 15m | IEX(≤30标) / 延迟 15m | 美股/ETF | ✅ | ✅ (仅个人) | ❌ | ❌ | ❌ | REST 查近 15m 返 403；须 `end<=now-16m` |
| **Massive（原 Polygon.io）Basic** | **Tier B** | ✅ | ✅ | ✅ | 5 (按资产类) | ~7,200 | 无硬上限 | **2 年** | 日终(EOD) | EOD 收盘后 | 美股/期权/外汇/加密 | ✅ | ✅ (仅个人) | ❌ | ❌ | ❌ | 仅个人私用；不含 S3 Flat Files |
| **Twelve Data (Basic)** | **Tier B** | ✅ | ✅ | ✅ | 8 credits | 800 credits | ~24,000 | 视品种数年–全史 | `1m–1d` | 轻微延迟 | 美股/全球/外汇/加密 | ✅ | ⚠️ (仅评测) | ❌ | ❌ | ❌ | 800 credits/天不适合全市场扫 |
| **Alpha Vantage (Free)** | **Tier B** | ✅ | ✅ | ✅ | 5 | **25** | ~750 | 20+ 年日线 | EOD | 延迟/EOD | 美股/外汇/宏观 | ✅ | ✅ (仅个人) | ❌ | ❌ | ❌ | 25 次/日仅适合极低频对照 |
| **CBOE Public CDN** | **Tier B** | ✅ | ❌ | ❌ | 公平使用 | 公平使用 | 公平使用 | VIX 1990+ 完整 OHLC | EOD / 15m 延迟期权 | EOD / 延迟 15m | 美股波动率/期权 | ✅ | ✅ (仅个人) | ❌ (需 DataShop) | ❌ | ❌ | 实测 `1.67s` 极快且新鲜 |
| **Nasdaq Data Link (Free)** | **Tier B** | ✅ | ✅ | ✅ | ~300 | 50,000 | 无硬上限 | 视免费表 | 日/月 | EOD/滞后 | 宏观/部分商品 | ✅ | ✅ (仅个人) | ❌ | ❌ | ❌ | 免费美股个股旧表已停更 |
| **Stooq (Web CSV)** | **Tier B (已淘汰)** | ✅ | ❌ | ❌ | JS 拦截 | 严限 | 未公开 | 20–50+ 年 | EOD | EOD | 美/港/欧股/指数 | ⚠️ (仅人工下归档) | ✅ (仅个人) | ❌ | ❌ | ❌ | **自动化 0/5 失败，永久移出自动源** |
| **Yahoo Finance (`yfinance`)** | **Tier B*** *(非官方)* | ✅ | ❌ | ❌ | 未公开(易429) | 未公开 | 未公开 | 日线全史; `60m`~730交易日; `15m` 60d | 准实时/延迟 15m | 延迟 ~15m | 美/港/A/全球/指数 | ✅ | ⚠️ (仅个人) | ❌ | ❌ | ❌ | 强制 `auto_adjust=False` + 退避缓存 |
| **BaoStock** | **Tier B** | ✅ | ❌ (`bs.login`) | ❌ | 公平使用 | 无硬上限 | 无硬上限 | 1990+ (`1d` & `5-60m`) | 日终 EOD | EOD(无盘中) | 中国 A 股 | ✅ | ✅ (个人/学术) | ❌ | ❌ | ❌ | 境内服务器海外偶慢；不含港股 |
| **Cninfo / SSE / SZSE / HKEXnews** | **Tier A 披露(非 API)** | ✅ | ❌ | ❌ | 无官方 API | 无官方 API | 无官方 API | 全量法定披露期 | 实时公告 | 官方同步 | CN A 股 / HK | ⚠️ (法定深链) | ❌ (禁批量抓) | ❌ | ⚠️ (仅跳转外链) | ❌ | 强 WAF 反爬；仅提供法定直达深链 |
| **Longbridge OpenAPI** | **S1 (BYOK)** | ⚠️ (需账户) | ✅ | ✅ (Token) | 600 (10/s) | 无硬上限 | 无硬上限 | 按周期历史 K 线 | 实时推送(≤500标) | 取决于行情包 | 港/美/A 通/期权 | ✅ (本人账户) | ⚠️ (仅本人) | ❌ (禁多用户转售) | ❌ | ❌ | 严限 `USER_AUTHORIZED` 隔离域 |
| **腾讯公开行情 (`ifzq`/`qt`)** | **Tier B*** *(非官方)* | ✅ | ❌ | ❌ | 建议 ≤1/s | 未公开 | 未公开 | 数年日线 | 盘中秒级 | 准实时(A/H) | CN A 股 / HK | ✅ (仅本地) | ⚠️ (仅个人) | ❌ | ❌ | ❌ | **A 股成交量为手(×100→股)**；禁公网 |
| **Binance Public Data (`vision`)** | **Tier B** | ✅ | ❌ | ❌ | S3 CDN 宽松 | 无硬上限 | 无硬上限 | 2017+ 全量 `1s–1mo` | T+1 日包/月包 | 历史归档 | 加密(Binance 单所) | ✅ | ✅ | ❌ (**CC BY-NC-SA 4.0**) | ⚠️ (非商署名) | ⚠️ (非商共享) | 全球可达(无451)；**16 位微秒时间戳** |
| **Binance REST (`api.binance.com`)** | **Tier B (受限)** | ✅ | ❌ | ❌ | 6000 weight | 无硬上限 | 无硬上限 | 滚动历史 | 实时 | 实时(单所) | 加密(单所) | ⚠️ (受地域限) | ✅ | ❌ | ❌ | ❌ | **美区实测 HTTP 451，禁做单点依赖** |
| **Coinbase Exchange Public API** | **Tier A/B** | ✅ | ❌ | ❌ | 600 (10/s) | 无硬上限 | 无硬上限 | 数年(`1m–1d`分页350根) | 实时 | 实时(单所) | 加密(Coinbase 单所) | ✅ | ✅ (守 Dev Terms) | ⚠️ | ⚠️ (注明来源) | ❌ (禁raw转售) | 北美/全球合规畅通(实测 200 OK) |
| **CoinGecko API (Demo)** | **Tier B** | ✅ | ✅ | ✅ | 30 (保底) | ~333 均摊 | **10,000** | 365 天历史 | 分钟级 | 聚合准实时 | 15,000+ 加密主表 | ✅ | ✅ (个人缓存) | ⚠️ (商用付费) | ⚠️ (**强制署名**) | ❌ | 无 Key 极易 429；须 `Powered by CoinGecko` |
| **DefiLlama API (`api.llama.fi`)** | **Tier A/B** | ✅ | ❌ (核心免) | ❌ (核心免) | 社区公平限流 | 无硬上限 | 无硬上限 | 2020+ 全史 | 小时/日频 | 准实时链上 | 426+ 公链 / DeFi | ✅ | ✅ | ⚠️ (高阶 Pro 付费) | ✅ (署名) | ⚠️ | 免 Key 高可靠；实测 1.11s |
| **GDELT DOC 2.0 / Finnhub Free** | **Tier A / B** | ✅ | ❌ / ✅ | ❌ / ✅ | 12 (1/5s) / 60 | 公平 / 无硬限 | 公平 / 无硬限 | 滚动 3 月 / 新闻 1 年 | 15m / 实时 | 准实时 | 全球新闻 / 美股事件 | ✅ | ✅ (仅元数据/URL) | GDELT ✅ / Finnhub ❌ | 仅标题外链 | ❌ (禁存全文) | 严禁抓取持久化收费文章全文 |
| **开源仓：OpenBB / AKShare / yfinance / CCXT** | **Tier C** | ✅ (代码) | N/A | N/A | 由上游决定 | 由上游决定 | 由上游决定 | 由上游决定 | 由上游决定 | 由上游决定 | 跨市场 | 见 §4.2 | 由上游决定 | **OpenBB AGPL-3.0 拒绝** | 由上游决定 | 由上游决定 | **代码许可 ≠ 数据使用权** |

---

## 4. 四大市场工程边界与 5 大开源金融数据仓审计

### 4.1 四大市场物理边界与诚实披露规范

1. **美股（US Equities & Volatility — Phase 1–2 主战场）**
   - **S&P 500 历史成分与幸存者偏差 `[已知限制]`**：免费域不存在含全量退市价格的机构级 PIT 股票库（如 Compustat / Norgate Data）。2.0 执行两层治理：(a) 基于开源历史变更表结合 SEC Form 25 / 8-K 维护 `index_constituents_pit` 并由 `backend/data_gateway/as_of_contract.py` 回放；(b) 回测与因子实验室强制计算 `survivorship_coverage_ratio = 有完整本地行情的当期成分数 / 当期应有成分数`，一旦 **`< 95%`** 自动置顶展示 **`SURVIVORSHIP_BIAS_WARNING`**，绝不伪造“无偏差机构级回测”。
   - **多周期与 RTH `4h` 切分铁律**：严禁跨日/跨午夜硬切 240 分钟。基于 `1h`（主源 `Alpaca Free Basic` 7+ 年，零配置备源 `yfinance 60m` 实测 ~730 交易日 / 1,059 自然日），严格按 `America/New_York` 常规交易时段（RTH `09:30–16:00 ET`）聚合成两根：`RTH_AM_4H`（`09:30–13:30 ET`，4×1h，`is_shortened_close_bar=False`）与 `RTH_PM_2H30M`（`13:30–16:00 ET`，3×1h，`is_shortened_close_bar=True`），完整继承 `backend/data_gateway/bar_validation.py`。
   - **小时成交量口径与 IEX 延迟红线**：实测美股 `1h` 聚合总成交量较 `1d` 存在 **15%–19% 差异**（盘前盘后与开收盘集合竞价归属口径不同），必须在元数据与 UI 显式披露；Alpaca Free REST 查询最近 15 分钟会返回 HTTP 403，必须自动钳位 `end <= now - 16min`；IEX 免费实时仅覆盖全美 **2%–6%** 成交量，绝不可伪装成全美 SIP/NBBO。
   - **交易所日历**：内嵌离线 `exchange_calendars` / `pandas_market_calendars`（精确覆写美股感恩节次日 13:00 ET 等半日市与节假日），杜绝按周一至周五硬推交易日。
2. **中国 A 股与港股（CN & HK — Phase 2+ 本地扩展）**
   - **成交量单位铁律**：腾讯 A 股公开接口返回“手”（100 股），接入层必须执行 `volume_shares = raw_lots * 100.0` 并经跨源 100× 偏差守卫复核；港股为 1:1 股数。
   - **午休分段 `4h` 诚实降级**：A 股（4 小时全日交易，午休 11:30–13:00）与港股（5.5 小时，午休 12:00–13:00）无法构成等长有效 `4h` 闭合棒，`4h` 请求诚实返回 `UNSUPPORTED`（`1h` 更高周期直连 `1d`），绝不硬拼失真 K 线。
   - **A/H 股基本面非 PIT 拦截**：免费层无公告级机器 PIT 财报，A/H 股财报快照强制标 `pit_verified = false`，历史 `as_of` 回测与回放态硬拦截。
3. **加密货币（Crypto — 24×7 连续市场）**
   - **单所订单流诚实警告**：`data.binance.vision` 的 `taker_buy_base_vol` 与 Coinbase 盘口仅代表该单一中心化交易所撮合截面，强制打标 `venue_scope = "SINGLE_EXCHANGE:BINANCE_SPOT"` 或 `"SINGLE_EXCHANGE:COINBASE_SPOT"`，严禁包装为“全市场主力资金净流入”。
   - **三段无缝回补**：历史已完结月份下 `data.binance.vision` 月度 ZIP → 当月已完结日期下日度 ZIP（逐包校验 `.CHECKSUM` SHA-256 与 13/16 位时间戳）→ 当日未完结窗口与实时报价由 **Coinbase Exchange Public API** 补齐（彻底绕过 `api.binance.com` HTTP 451）。

### 4.2 五大开源金融数据仓架构裁决

| 开源仓库 | 代码许可 | 分级 | QuantPilot 2.0 最终裁决 | 理由与工程避坑点 |
| :--- | :--- | :---: | :--- | :--- |
| **OpenBB Platform** (`openbb-finance/OpenBB`) | **AGPL-3.0** | Tier C | **正式拒绝（Reject）** | AGPL-3.0 网络传染性危及未来云端/商业演进；底层仍调用 Yahoo/FRED/SEC，不如自研透明可控的 `backend/data_gateway/`，仅借鉴其 Provider 抽象思想。 |
| **yfinance** (`ranaroussi/yfinance`) | Apache-2.0 | Tier C | **保留作零配置冷启动与兜底源** | 已打包于 Sidecar（`1.8.0`，**硬依赖 `lxml>=4.9.0` 严禁在 `.spec` 排除**）；强制 `auto_adjust=False`、退避限速并写本地 Parquet 降 95%+ 重复请求；严禁进公网/商业展示。 |
| **AKShare** (`akfamily/akshare`) | MIT | Tier C | **仅 Phase 2+ 本地可选插件** | MIT 仅覆盖代码不覆盖东财/新浪数据版权；极易受反爬与页面改版破坏；默认不打入桌面核心包，启用时限 `<=1 req/s` 且严限 `LOCAL_RESEARCH`。 |
| **CCXT** (`ccxt/ccxt`) | MIT | Tier C | **Phase 2+ 加密多所可选适配器** | 统一多所接口，强制 `enableRateLimit=True` 且经 `closed_bars.py` 裁剪未收盘棒；无法绕过 451 地域封锁。 |
| **binance-public-data** (`binance/binance-public-data`) | 脚本 MIT / 数据 **CC BY-NC-SA 4.0** | Tier C + B | **洁净室自写 80 行下载器** | 无需引入外部仓库，直接按公开 S3 URL 契约实现校验下载器（强制 `.CHECKSUM` + 13/16 位时间戳自适应），强标非商业共享协议。 |

---

## 5. Phase 1–2 五源极简核心栈、12 域主备映射与策略准入矩阵

### 5.1 Phase 1–2 美股优先 5 源极简核心栈（`[仲裁锁定]` 维护税 `<= 4 hr/月`）

为防止数据源熵增拖垮单人/小团队研发与运维，**Phase 1–2 桌面发版与 Settings 页默认配置严格收敛至以下 5 个高信度核心源**（其余源作为 Phase 2+ 可选扩展包按需启用，且明确纠正旧版线框将 `Twelve Data / AKShare / Binance REST` 设为默认主源的错误）：

| 编号 | 核心源组合 | 定位与职责 | 默认配额与关键防错规则 |
| :---: | :--- | :--- | :--- |
| **1** | **`Alpaca Free Basic` + `yfinance`** | 美股 `15m/1h/4h(RTH)/1d` 主备行情（`yfinance` 兼任零配置冷启动与港/A 兜底） | Alpaca `200 req/min`、`7+ 年`历史、强制 `end <= now - 16min`；`yfinance` 强制 `auto_adjust=False`；**永久剔除 Stooq** |
| **2** | **`SEC EDGAR`** | 美股证券主表、XBRL 财务三表 PIT 与公司披露事件唯一真源 | 免 Key，`<=8 req/s`（官方上限 10/s），强制合规 `User-Agent`，联动 `submissions` 秒级 `acceptanceDateTime` |
| **3** | **`US Treasury Fiscal Data` + `CBOE Public CDN` + Tier A 官方宏观（BLS/BEA/EIA/ECB）** | 公共域 AI 安全宏观利率、流动性（TGA）、通胀/就业/能源与 VIX 期限结构 | 100% `ai_training_allowed=1`（CBOE 仅限个人研究非商用）；CBOE CDN `1.67s` 替代慢速 FRED `VIXCLS` |
| **4** | **`data.binance.vision` + `Coinbase Exchange Candles` + `CoinGecko/DefiLlama`** | 加密历史归档 + 实时补洞（绕过 451）+ 资产主表与 DeFi TVL | `vision` 强制 16 位微秒自适应 + `.CHECKSUM` + `SINGLE_EXCHANGE:BINANCE_SPOT`；CoinGecko 展示署名 |
| **5** | **`Massive Basic`（原 Polygon.io，可选免费 Key）** | 美股拆合股、分红企业行为独立第二源复核与 `split_guard` 校验 | `5 req/min`、2 年 EOD、仅用于企业行为交叉校验与异常核查，严禁用于批量扫全市场 |

> **Phase 2+ 可选扩展包（默认未激活，不计入 Phase 1–2 核心维护税）**：`BaoStock`（A 股 1990+ 历史与官方复权因子）、腾讯公开行情（仅 `LOCAL_RESEARCH` 且强制 ×100 手→股修复）、`AKShare`（本地可选）、`Longbridge OpenAPI`（S1 用户自带授权）、`GDELT DOC 2.0` / `Finnhub Free`（事件/新闻元数据）、`ALFRED / FRED`（强标 `ai_training_allowed=0`，仅限本地非训练宏观面板与 ALFRED 历史修正版 Vintage 对账）。

### 5.2 十二大数据域“1 主 + 1 备”完整映射表

| # | 数据域 | 主源（Primary） | 备源（Fallback） | 明确局限与降级契约 `[已知限制]` |
| :-: | :--- | :--- | :--- | :--- |
| **1** | **Security Master（证券主表）** | US: `SEC EDGAR company_tickers_exchange.json` (10,338)<br>CN: `BaoStock` / HK: `HKEX 静态快照+yfinance`<br>Crypto: `CoinGecko /coins/markets` | US: `Alpaca /v2/assets`<br>CN/HK: `AKShare`(本地可选)<br>Crypto: `Coinbase /products` | SEC 主表不含退市公司；通过永久 `instrument_id` + `symbol_aliases_pit` 处理代码更名（如 `FB -> META`）。 |
| **2** | **Quotes（实时/准实时报价）** | US: `Alpaca WS` (IEX, ≤30标)<br>CN/HK: `Longbridge`(S1) 或腾讯(仅本地)<br>Crypto: `Coinbase Public Ticker` | US/HK/CN: `Yahoo Chart Meta` (~15m 延迟)<br>Crypto: `CoinGecko Simple Price` | IEX 非全美 SIP；非实时报价必展示 `delay_seconds` 与 `venue_scope`。 |
| **3** | **Historical Bars (`1d/4h/1h/15m`)** | US: `Alpaca Free Basic` (`7+年`, 4h 由 RTH 1h 聚合; 无 Key 先用 `yfinance`)<br>CN: `BaoStock` / HK: `yfinance`<br>Crypto: `data.binance.vision` | US: `yfinance` (`1d` 全史 / `60m` ~730d / `15m` 60d)<br>CN: `yfinance` / HK: 腾讯本地<br>Crypto: `Coinbase Candles` | Stooq 永久移除；CN/HK `4h` 诚实返回 `UNSUPPORTED`；显式披露 US `1h` 与 `1d` 成交量 15%–19% 差异。 |
| **4** | **Corporate Actions / Adjustment** | US: `Massive Basic` (`/splits`, `/dividends`) 或 `yfinance actions=True`<br>CN: `BaoStock query_adjust_factor` / HK: `yfinance` | US: `SEC 8-K/10-K` + `split_guard.py`<br>CN/HK: `AKShare`(本地) | 事实层 Parquet 永远仅存 `RAW` + 独立 `corporate_actions` 表，按 `as_of_utc` 动态计算复权。 |
| **5** | **Financial Statements (PIT)** | US: `SEC EDGAR companyfacts + submissions` (Tier A 唯一真源)<br>CN/HK: `BaoStock` + `Cninfo`/`HKEXnews` 法定原文深链 | US: `yfinance` 财报摘要（强制 `pit_verified=false`）<br>CN/HK: `AKShare`（强制 `pit_verified=false`） | 所有 `pit_verified=false` 数据在回测与历史回放模式中被网关硬拦截返回 `null`。 |
| **6** | **Valuation（估值与市值）** | **本地 `quant_core` 唯一公式自算**：`RAW 收盘价 × SEC PIT 稀释股本/TTM 利润/FCF/净资产` | 实时看板辅以 Yahoo/腾讯快照（显式标“第三方快照，不入回测”） | 杜绝外部黑盒 `pe_ttm` 混用非 GAAP 或未来股本。 |
| **7** | **Industry / Theme Taxonomy** | 标准行业: `SEC SIC + GICS/申万映射`<br>9 大前沿主题: 开源可审计 `theme_membership_pit`（见 §5.4） | Yahoo `sector`/`industry` + AKShare(本地) | 全栈锁定 `is_discovery_only = true`，回测仅纳入 `effective_from <= as_of_date AND announced_at_utc <= as_of_utc`。 |
| **8** | **Company Events（公司事件）** | US: `SEC EDGAR submissions + Atom Feed` (10-K/10-Q/8-K/Form 4)<br>CN/HK: `Cninfo` / `HKEXnews` 法定检索深链 | US: `Finnhub Free` 财报日历 (60/min) / Yahoo Calendar | 未来财报盘前/盘后临时改期误差，风控黑窗前后各留 1 个交易日缓冲。 |
| **9** | **Macro（宏观与流动性）** | **Tier A 官方直连集群**：`US Treasury + BLS v2 + BEA + EIA v2 + ECB SDMX`（全部公共域、AI 安全） | `ALFRED / FRED`（专职宏观修正版 Vintage PIT 对照与本地非训练图） | **FRED 强标 `ai_training_allowed=0`，严禁透传云端 LLM 或进入 ML 特征矩阵**。 |
| **10** | **News（新闻元数据）** | `GDELT DOC 2.0` (Tier A, 1 req/5s, 仅标题/URL/情感元数据) | `SEC 8-K` + `Finnhub Free Company News` (个人) | 严禁抓取或存储收费媒体全文，仅存标题、UTC 时间戳与原文链接。 |
| **11** | **Options / Derivatives** | US: `CBOE Public CDN` (`VIX`/`VIX3M` OHLC + 15m 延迟期权)<br>Crypto: `Binance Public Data` (历史资金费率/标记价) | US: `yfinance` 期权快照<br>Crypto: `CCXT` (OKX/Bybit/Deribit 公开费率) | 免费层无实时 OPRA 全链扫单；必标 `15m_DELAYED` / `EOD_SNAPSHOT`。 |
| **12** | **Orderflow / Volume Profile** | Crypto: `data.binance.vision` (`taker_buy_base_vol` / `aggTrades`)<br>Equities: 基于 `15m/1h` K 线本地计算 `Session Volume Profile` | Crypto: `Coinbase L2` 公开盘口<br>Equities: FINRA 半月报做空/ATS 周报（延迟 2–4 周） | 股票强标 `BAR_APPROXIMATION_PROFILE`；加密强标 `SINGLE_EXCHANGE:<EXCHANGE>`。 |

### 5.3 策略家族 × 免费数据栈三档准入硬门禁（`[仲裁锁定]`）

| 准入档位 | 适用策略家族 | 数据供给契约与诚实降级规则 |
| :---: | :--- | :--- |
| **Tier 1（Phase 1–2 完整支持）** | **A（趋势）、B（短动量）、C（均值回归）、D（波动突破）、E（市场结构）、F（量价/订单流）、J（ETF/组合配置）** | 美股 `4h` 严格按 RTH 切分；无 Alpaca Key 时 `15m` 仅 60 天，超窗自动降级 `CONSERVATIVE_STOP_FIRST` 并记录回退次数；**F 类股票强制标 `BAR_PROXY`，加密强标 `SINGLE_EXCHANGE`**。 |
| **Tier 2（有条件开放 + 偏差告警）** | **G（基本面多因子）** | 仅对 **美股 SEC EDGAR PIT** 开放；强制计算 `survivorship_coverage_ratio`，`< 95%` 自动置顶 **`SURVIVORSHIP_BIAS_WARNING`**；A/H 股无公告级 PIT 时**硬拒绝历史 `as_of` 基本面回测**。 |
| **Tier 3（改写免费公式或延至 Phase 3 / BYOK）** | **H（PEAD 事件驱动）、I（统计套利）** | **H 类**：免费层缺失多年卖方一致预期 $\sigma_{\text{est}}$，将免费版改写为 **`H1-Free`**（SEC `acceptanceDateTime` 对齐 + `Gap >= 1.5*ATR%` + `RVOL >= 2.0` + 季节性随机游走 $\text{SUE}_{\text{RW}}$）；含卖方预期的 `H1-Pro` 仅在 BYOK 接入后解锁。<br>**I 类**：免费层缺个股历史融券费与可借 Locate 清单，**延至 Phase 3 研究态**（强制保守 3%–5% 年化借券费 + 2× 滑点估算并明示无 Locate）。 |

### 5.4 全站唯一 9 大前沿主题规范注册表（`theme_membership_pit`）

`[仲裁锁定]` 数据层、AI 研究层与市场发现页统一使用以下 **9 个不可变 canonical slug**（彻底废弃各模块私有别名），全部锁定 `is_discovery_only = true`（严禁作为策略硬过滤条件）：

| Canonical Theme Slug | 中文主题名 | 代表锚定池示例（持续审校，绝非静态死表） |
| :--- | :--- | :--- |
| `ai_datacenter` | AI 算力与数据中心 | `NVDA`, `AVGO`, `AMD`, `MRVL`, `ARM` |
| `semi_equipment` | 半导体制造与设备 | `TSM`, `ASML`, `AMAT`, `LRCX`, `KLAC`, `688981.SH` |
| `memory_hbm` | 高带宽存储（HBM） | `MU`, `WDC`, `STX`, `000660.KS` *(研究映射)* |
| `optical_interconnect` | 光通信与硅光（CPO） | `COHR`, `LITE`, `FN`, `AAOI`, `300308.SZ`, `300502.SZ`, `300394.SZ` |
| `liquid_cooling_power` | 液冷散热与数据中心电源 | `VRT`, `NVT`, `MOD`, `002837.SZ`, `300499.SZ` |
| `nuclear_grid` | 核电、SMR 与电网扩容 | `CEG`, `VST`, `CCJ`, `OKLO`, `SMR`, `GEV`, `003816.SZ`, `601985.SH` |
| `robotics_embodied` | 具身智能与工业机器人 | `ISRG`, `TSLA`, `SYM`, `TER`, `300124.SZ`, `688017.SH`, `9880.HK` |
| `drones_autonomous` | 无人机与低空自主飞行 | `AVAV`, `KTOS`, `JOBY`, `ACHR`, `EH`, `688297.SH` |
| `commercial_space` | 商业航天与低轨卫星 | `RKLB`, `ASTS`, `PL`, `LUNR`, `IRDM`, `600118.SH` |

每条记录存于 SQLite `theme_membership_pit`（见文档 05 DDL），必须绑定 `tier`（`CORE` ≥30% 营收 / `SUPPLY_CHAIN` / `EXPOSURE`）、`effective_from`、`effective_to`、`announced_at_utc`、`evidence_source` 与 `evidence_snippet`，严禁把 2026 年热点龙头名单穿越回 2021 年回测。

---

## 6. SEC EDGAR XBRL 统一财报映射与 4 维 PIT 时间算法

`[仲裁锁定]` 全站所有基本面计算（AI 投研 5Y/8Q、Peer Comps、策略因子）**严禁**各自解析原始 XBRL JSON，必须唯一消费 `SECExtractor` 写入 SQLite `sec_xbrl_facts_pit` 的标准化记录。

### 6.1 十一项核心指标有序标签回退链（US-GAAP + IFRS `20-F/6-K`）

| 标准化 `metric_key` | 时态类型 | US-GAAP 有序回退链（高 → 低） | IFRS (`ifrs-full`) 回退链 | 单位与派生防错规则 |
| :--- | :--- | :--- | :--- | :--- |
| `revenue` | Duration | 1. `RevenueFromContractWithCustomerExcludingAssessedTax`<br>2. `RevenueFromContractWithCustomerIncludingAssessedTax`<br>3. `Revenues` · 4. `SalesRevenueNet` · 5. `SalesRevenueGoodsNet` | 1. `Revenue`<br>2. `RevenueFromContractsWithCustomers` | 跨 ASC 606 切换期记录 `tag_switch_date`，始终落库命中 `xbrl_tag` 与 `taxonomy`。 |
| `gross_profit` / `gross_margin` | Duration / Derived | `GrossProfit`；缺失回退 `revenue - CostOfGoodsAndServicesSold`（次选 `CostOfRevenue`/`CostOfGoodsSold`） | `GrossProfit` 或 `Revenue - CostOfSales` | `revenue <= 0` 或银行/金融无毛利行时严格返回 `null`，绝不填 0。 |
| `operating_income` | Duration | 1. `OperatingIncomeLoss`<br>2. `IncomeLossFromContinuingOperationsBeforeInterestAndTaxes` | `ProfitLossFromOperatingActivities` | 允许负值，禁止截断。 |
| `net_income` | Duration | 1. `NetIncomeLoss`（归母优先）<br>2. `NetIncomeLossAvailableToCommonStockholdersBasic`<br>3. `ProfitLoss`（标 `includes_nci=True`） | 1. `ProfitLossAttributableToOwnersOfParent`<br>2. `ProfitLoss` | 区分归母净利润与含少数股东损益总额。 |
| `eps_diluted` / `eps_basic` | Duration | `EarningsPerShareDiluted` / `EarningsPerShareBasic` | `DilutedEarningsLossPerShare` / `BasicEarningsLossPerShare` | `USD/shares`；历史增速比较需同拆股口径校验。 |
| `operating_cash_flow` | Duration (**易 YTD**) | 1. `NetCashProvidedByUsedInOperatingActivities`<br>2. `NetCashProvidedByUsedInOperatingActivitiesContinuingOperations` | `CashFlowsFromUsedInOperatingActivities` | 10-Q Q2/Q3 多仅报 YTD 累计，必须经 §6.2 差分还原单季。 |
| `capex` & `free_cash_flow` | Duration / Derived | `PaymentsToAcquirePropertyPlantAndEquipment`（次选 `CapitalExpendituresIncurredButNotYetPaid` / `PaymentsToAcquireProductiveAssets`）；`FCF = OCF - abs(CapEx)` | `PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities` | 统一校验现金流出符号后执行 `OCF - abs(CapEx)`；缺任一项则 `FCF = null`。 |
| `total_assets` | Instant | `Assets` | `Assets` | 恒等校验 `abs(Assets - (Liabilities + Equity)) / Assets <= 0.02`。 |
| `total_liabilities` | Instant | 1. `Liabilities`<br>2. 恒等推算或 `LiabilitiesCurrent + LiabilitiesNoncurrent`（标 `derived_from_identity=True`） | `Liabilities` | 兼容省略汇总行的大型科技/消费公司 10-K。 |
| `shareholders_equity` | Instant | 1. `StockholdersEquity`<br>2. `StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest` | 1. `EquityAttributableToOwnersOfParent`<br>2. `Equity` | 允许负权益（高回购公司常态），计算 ROE/PB 时标 `negative_equity=True` 返回 `null`。 |
| `diluted_shares` / `common_shares_out` | Duration / Instant | 利润表：`WeightedAverageNumberOfDilutedSharesOutstanding`<br>市值用期末股数：`dei:EntityCommonStockSharesOutstanding` / `CommonStockSharesOutstanding` | `DilutedWeightedAverageNumberOfOrdinaryShares` / `NumberOfSharesIssued` | 严格区分“期间加权稀释股数”与“封面/资产负债表日流通股数”，对齐拆股因子。 |

### 6.2 四维 PIT 时间模型、比较期去重与单季 YTD 差分算法

每一条写入 `sec_xbrl_facts_pit` 的原子事实必须维护 **4 个正交时间维度**：
1. **`period_start` / `period_end`**：会计期间起止日，**严禁当作数据可知时间**。
2. **`filing_date`**：法定申报日（`filed`）。
3. **`available_at_utc`（精确可知 UTC 时间戳）**：
   - **主路径**：通过 `accn` 关联 `submissions/CIK{10d}.json` 的秒级 **`acceptanceDateTime`**（转 UTC，精确区分盘前 BMO 与盘后 AMC 披露）；
   - **离线保守回退**：若离线仅持有 `companyfacts`，强制设为 `filing_date + T23:59:59Z`（顺延至申报日收盘后次一交易日可见，零盘中泄露）。
4. **`first_filed_date` vs `vintage_seq`（初报锁定与实质重述版本链）**：
   - 按 `(cik, metric_key, period_start, period_end)` 分组，按 `available_at_utc` 升序扫描：
     - 首条写入 `vintage_seq = 1`、`is_restatement = 0`，永久锁定 `first_filed_date` 与 `first_available_at_utc`；
     - 后续同期间记录若满足 `abs(val_new - val_prev) / max(abs(val_prev), 1e-9) < 1e-6`（纯比较栏重复披露），**仅记录审计引用，绝对不覆盖初报可知日**；
     - 仅当数值发生实质变化或表单为 `10-K/A`、`10-Q/A` 时，追加 `vintage_seq = k + 1`（`is_restatement = 1`），自重述公告 `available_at_utc` 起生效。
   - **PIT 唯一查询语义**：给定任意回测/回放截止时刻 `T = as_of_utc`，过滤 `available_at_utc <= T`，在每个 `(cik, metric_key, period_end, period_kind)` 分组取 `available_at_utc` 最大者——重述前复原初报值，重述后自动切换修正版。

**期间分桶与 YTD 差分单季还原规则**：
- 时长判定 `dur = (period_end - period_start).days`：`[330, 390]` 且 `10-K/20-F` → `ANNUAL_FY`（兼容 52/53 周财年）；`[70, 110]` 且 `10-Q` → `Q_STANDALONE`；`[160, 205]` → `YTD_6M`；`[250, 300]` → `YTD_9M`。
- **单季差分公式**：
  - `Q1` = 原生 `Q_STANDALONE`；
  - `Q2`（缺原生单季时）= `YTD_6M(Q2) - Q1`，`available_at_utc = max(avail(YTD_6M), avail(Q1))`，`derivation = 'YTD_DIFF_Q2'`；
  - `Q3` = `YTD_9M(Q3) - YTD_6M(Q2)`，`derivation = 'YTD_DIFF_Q3'`；
  - `Q4` = `ANNUAL_FY - YTD_9M(Q3)`，`available_at_utc = avail(ANNUAL_FY)`，`derivation = 'FY_MINUS_9M'`。**强制口径校验**：必须验证 `period_start(ANNUAL_FY) == period_start(YTD_9M)` 且同 `vintage` 会计口径；若发生终止经营重分类等导致 `q4_restatement_mismatch = True`，**强制置 `Q4 = null`**，仅输出 `FY / TTM`，严禁输出畸变单季数。
- **TTM 计算**：优先对最近 4 个连续无重叠单季求和（跨度需在 `350–380` 天）；若刚出年报且 Q4 缺失，直接取最新 `ANNUAL_FY`。

---

## 7. 六道入库质量防火墙、合规出境路由与 `EvidenceRef v2` 契约

### 7.1 六道入库质量防火墙与增量同步机制

```mermaid
flowchart LR
    A["1. 上游拉取与限流\n(令牌桶 / 熔断 / 环境合规闸门)"] --> B["2. Schema 与单位归一化\n(UTC 微秒 / 腾讯A股x100 / '.'转NULL)"]
    B --> C["3. 单棒完整性审核\n(bar_validation: OHLC/非负/去重)"]
    C --> D["4. 交易时段与闭合守卫\n(select_closed_bars + 交易所日历)"]
    D --> E["5. 跨源对账与拆股核验\n(split_guard + 价差<=15bps + 100x量检)"]
    E --> F["6. PIT/版权打标与原子落盘\n(LocalMarketStore.commit_bars)"]
    C -. "不合格记录" .-> Q["隔离审计表 quality_audit_log\n(拒绝静默修复或填0)"]
    E -. "未证实跳变/单位异常" .-> Q
```

1. **增量同步 `N = 5` 重叠回看窗**：常规更新从 `sync_watermarks.last_bar_end_utc - 5 trading days` 开始回拉，捕获 T+1 补正收盘价与迟到拆合股/分红；若历史已提交 `RAW` 收盘价无对应 `corporate_actions` 记录却变动 `> 5 bps`，触发 `UPSTREAM_HISTORY_MUTATION` 告警而非静默覆写。
2. **SEC / 宏观大文件增量优化**：SEC 监听 `submissions` 新增 `accn` 后才按需重拉 4 MB `companyfacts`（带 `If-Modified-Since` / `ETag`）；FRED 仅按 API `observation_start` 增量拉取，避免 12 秒全量 CSV。
3. **跨源对账阈值**：
   - 同日同 `RAW` 收盘价偏差 `<= 15 bps` 视为通过，`15–50 bps` 写 `WARN`，`> 50 bps` 阻断自动覆盖并触发 `split_guard` 核验；
   - A 股腾讯成交量先乘 100 转为股，主备股数偏差容差 `<= 2%`，若检出约 `100×` 倍数偏差立即硬阻断入库；
   - 缺口归因结合 `exchange_calendars` 自动区分 `MARKET_HOLIDAY`（忽略）、`TRADING_HALT_SUSPECT`（个股停牌记 `INFO`）与 `PROVIDER_OUTAGE`（全市场缺失自动切备源回补）。
4. **单源限流硬配置**：SEC `<= 8 req/s`（留 20% 缓冲）、Alpaca `<= 160 req/min`、Massive `<= 4 req/min`、CoinGecko Demo `<= 25 req/min`、GDELT `1 req/5s`、Yahoo 随机退避 `0.4–1.2s` + 429 指数退避熔断。

### 7.2 合规作用域与 AI / LLM 宏观出境路由闸门（`[仲裁锁定]`）

继承并升级 `backend/data_gateway/access_policy.py` 为 **Deny-by-Default 三级运行域 + AI 合规路由闸门**：

| 运行域 / 消费者 | 放行规则（硬编码于数据网关与 `ResearchContextPacket Builder`） | 强拦截对象 |
| :--- | :--- | :--- |
| **`LOCAL_RESEARCH`**（默认个人桌面） | 放行 `Tier A + Tier B + S1_USER_AUTH`，仅写本机私有 `<DATA_ROOT>` | Stooq 自动通道；回测/回放模式下拦截全部 `pit_verified = false` |
| **`CLOUD_PRIVATE`**（可选单用户私密 VPS） | 放行 `Tier A` + 允许个人云端运行的 `Tier B` | 禁止多用户共享；禁止对外暴露 Yahoo/腾讯/AKShare 代理 |
| **`PUBLIC_OR_COMMERCIAL`**（公网展示/商业版） | 仅放行 `Tier A PUBLIC_DOMAIN` + 已购商业授权付费源 | **硬阻断**全部非商用 `Tier B/C`（Yahoo、Alpaca Free、Massive Basic、Binance `CC BY-NC-SA`、腾讯、AKShare、FRED 第三方版权序列） |
| **全部 ML / 因子训练管线** | 强制 `WHERE ai_training_allowed = 1` | **100% 硬拦截全部 FRED / ALFRED 序列**（无论本地或云端） |
| **外部云端 LLM（Gemini/OpenAI/DeepSeek/Anthropic）** | 强制 `WHERE copyright_class = 'PUBLIC_DOMAIN' AND ai_training_allowed = 1`（Treasury / BLS / BEA / EIA 库存 / ECB / SEC EDGAR） | **强制剔除全部 FRED 序列**并自动路由至等价 Tier A 官方序列（如用 Treasury 10Y 代 FRED `DGS10`、BLS 代 FRED CPI）；仅 FRED 独有长尾序列替换为占位 `[已依数据源条款屏蔽外发 · 请于本地宏观面板查看]` |
| **本地 Ollama（`127.0.0.1:11434`，零出境仅推理）** | 放行 `Tier A` 与非第三方版权本地宏观摘要（标 `local_inference_only_no_training = true`） | 拦截 `THIRD_PARTY_RESTRICTED` 与回放截止时刻之后的未来数据 |

### 7.3 全站唯一 `EvidenceRef v2` JSON 契约（`[仲裁锁定]`）

所有 AI 研究简报、Copilot 引证、策略证据卡与投资假设快照必须携带此标准化证据护照，确保每一条数字均可追溯至原始申报与 PIT 时间戳：

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "EvidenceRefV2",
  "type": "object",
  "required": [
    "evidence_id", "category", "source_tier", "source_id",
    "instrument_id", "symbol", "venue_scope", "available_at_utc",
    "pit_verified", "copyright_class", "ai_training_allowed",
    "metric_key", "value", "unit", "local_snapshot_sha256"
  ],
  "example": {
    "evidence_id": "E_SEC_NVDA_FY27Q3_OCF",
    "category": "FINANCIAL_STATEMENT",
    "source_tier": "TIER_A",
    "source_id": "sec_edgar_xbrl",
    "instrument_id": "US:CIK0001045810",
    "symbol": "NVDA",
    "venue_scope": "OFFICIAL_FILING",
    "period_start": "2026-07-27",
    "period_end": "2026-10-25",
    "filing_date": "2026-12-09",
    "first_filed_date": "2026-12-09",
    "available_at_utc": "2026-12-09T21:14:32Z",
    "vintage_seq": 1,
    "restated": false,
    "derivation": "YTD_DIFF_Q3",
    "pit_verified": true,
    "copyright_class": "PUBLIC_DOMAIN",
    "ai_training_allowed": true,
    "accession_number": "0001045810-26-000112",
    "form": "10-Q",
    "xbrl_tag": "us-gaap:NetCashProvidedByUsedInOperatingActivities",
    "metric_key": "operating_cash_flow",
    "value": 48254000000,
    "unit": "USD",
    "formula": "YTD_9M(122675000000) - YTD_6M(74421000000)",
    "url": "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000112/",
    "local_snapshot_sha256": "a3f9c2e8b4d1...81d0"
  }
}
```

> 枚举约束：`category` ∈ `FINANCIAL_STATEMENT | MARKET_BAR | INDICATOR | MACRO | PEER_COMP | EVENT | BACKTEST`；`venue_scope` ∈ `OFFICIAL_FILING | CONSOLIDATED | SINGLE_EXCHANGE:BINANCE_SPOT | SINGLE_EXCHANGE:COINBASE_SPOT | BAR_APPROXIMATION`。

---

## 8. 分层行情质量边界、交易所授权成本现实与预埋付费适配接口契约（Tiered Data Quality & Pre-Wired Adapter Contracts）

> **核心工程立场**：**绝不因为免费而牺牲核心行情质量认知，更绝不用低质免费源冒充机构级实时/逐笔行情**。QuantPilot AI 2.0 采取 **“分层质量边界诚实声明 + 正视交易所授权与成本现实 + 现阶段 `$0` 零购买但先行预埋强类型 Python Protocol 适配接口与零静默降级门禁”** 的务实策略，保证今日免费研究严谨诚实、未来接入授权源零代码重构。

### 8.1 诚实质量边界：免费层能做什么 vs 物理上不能替代什么

| 维度 | **Tier 0：免费 / 官方层（`FREE_PUBLIC` / `FREE_PERSONAL`）**<br>*当前 Phase 1–2 默认标配（`$0/月`）* | **Tier 1：授权个人 / 券商带权层（`LICENSED_PERSONAL` / `BROKER_ENTITLED`）**<br>*接口现已预埋，现阶段 `$0` 零购买，按需即插即用* | 物理边界与严禁伪造红线 `[已知限制]` |
| :--- | :--- | :--- | :--- |
| **美股行情覆盖范围（Tape Scope）** | **强项**：历史 `1d / 4h(RTH) / 1h` 波段研究与本地 Parquet 扫描（Alpaca Free 7+ 年 + `yfinance` 全史日线） | **全美整合实时/历史 SIP（CTA + UTP Consolidated Tape）**：完整全美交易所 NBBO、全市场成交量与盘前盘后 | **物理天花板**：Alpaca 免费实时 IEX 仅覆盖全美股票约 **`~2%–3%`** 成交量（部分时段波动至 2%–6%），**物理上绝非全美 SIP**，不可冒充全市场成交与完整 NBBO |
| **报价时效（Latency Class）** | `EOD` / **`15 分钟延迟`**（Alpaca Free REST 查近 15m 返 HTTP 403；Yahoo 延迟 ~15m） | **实时全美 SIP / 券商带权实时推送**（IBKR / Longbridge 本人合法只读账户或个人付费聚合源） | 免费层严禁渲染“实时行情”误导标签，必须显式暴露 `latency_class` 与 `delay_seconds` |
| **官方宏观与基本面（Macro & PIT）** | **强项（已达研究级上限）**：SEC EDGAR 4 维 PIT 财报三表、US Treasury、CBOE CDN（VIX OHLC）、BLS/BEA/EIA/ECB（AI 安全）及本地非训练 FRED/ALFRED | 商业退市全覆盖库（如 Norgate Data，消除幸存者偏差）与卖方一致预期库（解锁 `H1-Pro` PEAD） | 免费层美股存在退市幸存者偏差（`survivorship_coverage_ratio < 95%` 强制告警），且无多年卖方预期 $\sigma_{\text{est}}$ |
| **期权链与期权订单流（Options）** | 仅 `CBOE CDN` VIX/延迟静态快照或 `yfinance` 静态链（`EOD_OR_DELAYED_SNAPSHOT`） | **真实 OPRA 期权全链 + 实时 Greeks / IV 曲面 + 逐笔成交流 / 大单扫单（`OPRA_LIVE_CHAIN` / `OPRA_LIVE_TICKS`）** | **物理天花板**：免费层 **`0` OPRA 实时逐笔流**；任何需要实时期权扫单、精确日内 Gamma 敞口的功能必须被门禁拦截 |
| **盘口深度与逐笔订单流（Orderflow / Depth）** | 股票仅基于 `15m/1h` OHLCV 估算 **`BAR_PROXY`** Volume Profile / CVD；加密仅单所 `data.binance.vision`（`SINGLE_EXCHANGE`） | **真实 L2/L3 订单簿与逐笔订单流**：Nasdaq TotalView ITCH / NYSE Integrated / Databento `MBP-10` & `MBO` | **物理天花板**：柱内代理（`BAR_PROXY`）**物理上不能替代**逐笔 Tick 订单流与 L2 盘口挂撤单，严禁去除披露徽标或当作真实主力资金流 |

### 8.2 交易所授权结构与非专业个人成本现实（现阶段零购买，先看清真实账单）

> **定价严谨性声明**：交易所与商业数据商月费随年度费表、券商返佣政策及订阅档位动态变动，下表严格区分 **`[已核查条款]`**（交易所合规框架与再分发边界）、**`[官方公开定价参考]`**（行业公开量级结构）与 **`[需实时复核]`**（购买前须核对官网最新价目表），绝不编造虚构报价。

| 授权标的 / 通道类型 | 覆盖核心质量能力 | 非专业个人自用（Non-Professional Personal）成本结构 | 专业机构 / 商业再分发（Pro / Redistribution）现实门槛 | 2.0 架构应对策略 |
| :--- | :--- | :--- | :--- | :--- |
| **美股全美整合带（CTA + UTP SIP）** | 全美交易所完整 NBBO、全市场逐笔与全量成交 | `[官方公开定价参考 · 需实时复核]` 经持牌券商（IBKR/Longbridge）或个人数据商 Pass-Through 接入通常为低月费（数美元至数十美元/月量级，视是否含实时推送与历史全量而定） | `[已核查条款]` 面向多用户 SaaS 展示或 Non-Display 机读再分发需与 CTA/UTP 签直连或 Vendor 协议，月度固定费 + 每席位 Display 费 + 年度合规审计门槛达数千美元/月以上 | **现阶段 `$0` 零购买**；预埋 `RealtimeEquityStreamAdapter` (`FULL_US_SIP`)，未来仅个人自用按需勾选 |
| **全美期权报价源（OPRA）** | 全美期权全链、实时报价、Greeks 与逐笔成交 | `[官方公开定价参考 · 需实时复核]` 个人非专业通过券商（如 IBKR）或专用期权商（如 ThetaData / Massive Options 个人档）通常为十余至百余美元/月量级 | `[已核查条款]` OPRA 是全美期权唯一法定整合源，商业再分发与 Non-Display 授权费高昂且审计严苛，零免费替代品 | **现阶段 `$0` 零购买**；预埋 `OptionsChainAndTickAdapter` (`OPRA_LIVE_CHAIN` / `OPRA_LIVE_TICKS`)，缺源硬拦截 |
| **美股 L2/L3 深度盘口（Nasdaq TotalView ITCH / NYSE Integrated）** | 逐档委托簿（MBP-10）与逐笔订单事件（MBO） | `[官方公开定价参考 · 需实时复核]` 券商个人非专业实时附加包通常约十余至数十美元/月；全历史研究更宜按需拉取而非包月囤积 | `[已核查条款]` 交易所直连与商业分发授权复杂且带宽存储极高，单机全量常驻不经济 | **现阶段 `$0` 零购买**；预埋 `OrderflowDepthAdapter` (`L2_MBP10` / `L3_MBO`) |
| **按需/个人量化聚合商（Databento / Massive / Alpaca Plus / ThetaData）** | 历史与实时 SIP、MBP-10/MBO、OPRA、企业行为 | `[官方公开定价参考 · 需实时复核]` **Databento** 采用按用量计费（Pay-as-you-go，按请求/GB 计费，无固定月租，适合阶段性拉取 ITCH/MBO/OPRA 科研样本）；**Massive / Alpaca Algo Trader Plus / ThetaData** 提供个人分层月度订阅（基础股票档约数十美元/月起，全 SIP/期权高阶档更高） | `[已核查条款]` 个人档位条款均明确禁止转售、公开展示或多用户共享 | 所有聚合商均通过统一 `contracts.py` 适配；密钥经 OS `safeStorage` 加密存盘、零硬编码 |
| **券商本人带权只读通道（IBKR / Longbridge OpenAPI · `S1`）** | 复用用户已有交易账户的非专业实时行情包（美/港/期权） | `[已核查条款 · 需实时复核]` 用户直接向所属持牌券商按交易所勾选非专业行情包（部分账户达佣金门槛可减免），QuantPilot 端零额外收费 | `[已核查条款]` 严格绑定 `USER_AUTHORIZED` 本人桌面只读隔离域；受券商并发订阅上限与速率限制，严禁中转给他人 | 2.0 保留并收紧 `S1` 只读协议边界，永不开启真实资金下单（`live_execution_locked_off = 1`） |

> **关键原则**：**现阶段零购买（`$0/月`），先把分层质量边界、能力描述符与 Zero-Silent-Downgrade 预埋接口写实**。这样既避免了过早支付高额交易所月费，也彻底杜绝了“因为先用免费数据就把架构写死成只认 IEX / 日线代理”的不可逆设计债。

### 8.3 零重构预埋适配接口契约（`backend/data_gateway/contracts.py`）

为确保未来从 Tier 0 免费源平滑升级至 Tier 1 授权源（全美 SIP / OPRA 期权流 / L2-L3 盘口 / 券商带权实时源）时**下游引擎、策略 IR、指标与前端零重构**，同时彻底封堵“默默拿 IEX 或柱内代理冒充高质量数据”的隐患，`backend/data_gateway/contracts.py` 锁定以下强类型 Python Protocol 契约与 **Zero-Silent-Downgrade（零静默降级）能力门禁**：

```python
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import AsyncIterator, Literal, Protocol, Sequence, runtime_checkable

TapeScope = Literal[
    "IEX_PARTIAL",            # Free US IEX (~2-3% consolidated volume; NOT full SIP)
    "DELAYED_CONSOLIDATED",   # 15m+ delayed consolidated or EOD bar snapshot
    "FULL_US_SIP",            # Licensed CTA + UTP full US consolidated tape
    "SINGLE_EXCHANGE",        # Single crypto venue or single equity exchange
    "OFFICIAL_FILING",        # Regulatory / government public-domain release
]

LatencyClass = Literal[
    "EOD",
    "DELAYED_15M",
    "REALTIME_IEX",
    "REALTIME_SIP_OR_EXCHANGE",
]

OptionsCoverage = Literal[
    "NONE",
    "EOD_OR_DELAYED_SNAPSHOT",
    "OPRA_LIVE_CHAIN",
    "OPRA_LIVE_TICKS",
]

OrderflowFidelity = Literal[
    "NONE",
    "BAR_PROXY",              # Derived from OHLCV bars; NOT tick orderflow
    "SINGLE_EXCHANGE_TRADES", # Single exchange trade tape (e.g. Binance Spot)
    "L2_MBP10",               # Top-10 market-by-price order book
    "L3_MBO",                 # Full market-by-order event feed (e.g. ITCH/MBO)
]

LicensingCostTier = Literal[
    "FREE_PUBLIC",            # Tier A official public domain
    "FREE_PERSONAL",          # Tier B free personal research quota
    "BROKER_ENTITLED",        # S1 personal broker account entitlement (read-only)
    "PAID_PERSONAL",          # Paid non-professional personal feed (e.g. Databento/Massive/ThetaData)
    "COMMERCIAL_REDIST",      # Commercial redistribution license
]

_TAPE_RANK: dict[TapeScope, int] = {
    "OFFICIAL_FILING": 0,
    "SINGLE_EXCHANGE": 1,
    "IEX_PARTIAL": 2,
    "DELAYED_CONSOLIDATED": 3,
    "FULL_US_SIP": 4,
}
_LATENCY_RANK: dict[LatencyClass, int] = {
    "EOD": 1,
    "DELAYED_15M": 2,
    "REALTIME_IEX": 3,
    "REALTIME_SIP_OR_EXCHANGE": 4,
}
_OPTIONS_RANK: dict[OptionsCoverage, int] = {
    "NONE": 0,
    "EOD_OR_DELAYED_SNAPSHOT": 1,
    "OPRA_LIVE_CHAIN": 2,
    "OPRA_LIVE_TICKS": 3,
}
_ORDERFLOW_RANK: dict[OrderflowFidelity, int] = {
    "NONE": 0,
    "BAR_PROXY": 1,
    "SINGLE_EXCHANGE_TRADES": 2,
    "L2_MBP10": 3,
    "L3_MBO": 4,
}


@dataclass(frozen=True)
class DataQualityCapabilities:
    """Immutable capability passport declared by every market data adapter."""

    provider_id: str
    tape_scope: TapeScope
    latency_class: LatencyClass
    options_coverage: OptionsCoverage
    orderflow_fidelity: OrderflowFidelity
    licensing_cost_tier: LicensingCostTier
    exchange_entitlement_required: tuple[str, ...] = ()
    redistribution_allowed: bool = False


@dataclass(frozen=True)
class DataCapabilityRequirement:
    """Minimum quality contract demanded by a strategy, chart overlay, or feature."""

    min_tape_scope: TapeScope | None = None
    min_latency_class: LatencyClass | None = None
    min_options_coverage: OptionsCoverage | None = None
    min_orderflow_fidelity: OrderflowFidelity | None = None
    require_redistribution: bool = False


class CapabilityGateError(RuntimeError):
    """Zero-Silent-Downgrade error raised when an active adapter cannot satisfy a feature."""

    def __init__(
        self,
        feature_name: str,
        current: DataQualityCapabilities,
        gaps: Sequence[str],
    ) -> None:
        self.feature_name = feature_name
        self.current = current
        self.gaps = tuple(gaps)
        self.code = "DATA_CAPABILITY_UNSATISFIED"
        detail = "; ".join(self.gaps)
        super().__init__(
            f"预留接口未接入授权源：功能 [{feature_name}] 已被能力门禁拦截，"
            f"当前源 [{current.provider_id}] 不满足质量契约 ({detail})；"
            f"系统禁止静默降级至 IEX 或柱内代理伪造结果。"
        )


def require_capabilities(
    capabilities: DataQualityCapabilities,
    feature_name: str,
    requirement: DataCapabilityRequirement,
) -> None:
    """Enforce Zero-Silent-Downgrade before executing SIP/OPRA/L2-dependent features."""
    gaps: list[str] = []
    if requirement.min_tape_scope is not None:
        if _TAPE_RANK[capabilities.tape_scope] < _TAPE_RANK[requirement.min_tape_scope]:
            gaps.append(
                f"tape_scope={capabilities.tape_scope} < required {requirement.min_tape_scope}"
            )
    if requirement.min_latency_class is not None:
        if _LATENCY_RANK[capabilities.latency_class] < _LATENCY_RANK[requirement.min_latency_class]:
            gaps.append(
                f"latency_class={capabilities.latency_class} < required {requirement.min_latency_class}"
            )
    if requirement.min_options_coverage is not None:
        if _OPTIONS_RANK[capabilities.options_coverage] < _OPTIONS_RANK[requirement.min_options_coverage]:
            gaps.append(
                f"options_coverage={capabilities.options_coverage} < required {requirement.min_options_coverage}"
            )
    if requirement.min_orderflow_fidelity is not None:
        if _ORDERFLOW_RANK[capabilities.orderflow_fidelity] < _ORDERFLOW_RANK[requirement.min_orderflow_fidelity]:
            gaps.append(
                f"orderflow_fidelity={capabilities.orderflow_fidelity} < required {requirement.min_orderflow_fidelity}"
            )
    if requirement.require_redistribution and not capabilities.redistribution_allowed:
        gaps.append("redistribution_allowed=False")

    if gaps:
        raise CapabilityGateError(feature_name=feature_name, current=capabilities, gaps=gaps)


@dataclass(frozen=True)
class EquityTickEvent:
    instrument_id: str
    symbol: str
    event_ts_utc: datetime
    received_ts_utc: datetime
    price: float
    size: float
    bid: float | None
    ask: float | None
    tape_scope: TapeScope
    exchange_code: str


@dataclass(frozen=True)
class OptionContractQuote:
    underlying_symbol: str
    occ_symbol: str
    expiration_date: str
    strike: float
    right: Literal["C", "P"]
    quote_ts_utc: datetime
    bid: float | None
    ask: float | None
    last: float | None
    volume: int | None
    open_interest: int | None
    implied_vol: float | None
    delta: float | None
    gamma: float | None
    theta: float | None
    vega: float | None
    coverage: OptionsCoverage


@dataclass(frozen=True)
class OrderBookLevel:
    price: float
    size: float
    order_count: int | None = None


@dataclass(frozen=True)
class OrderBookSnapshot:
    instrument_id: str
    symbol: str
    event_ts_utc: datetime
    received_ts_utc: datetime
    bids: tuple[OrderBookLevel, ...]
    asks: tuple[OrderBookLevel, ...]
    fidelity: OrderflowFidelity
    venue_scope: str


@runtime_checkable
class HistoricalBarAdapter(Protocol):
    """Pre-wired contract for canonical 26-column BarIdentity v2 historical bars."""

    def capabilities(self) -> DataQualityCapabilities: ...

    async def fetch_bars(
        self,
        instrument_id: str,
        interval: Literal["1m", "15m", "1h", "1d"],
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[dict[str, object]]: ...


@runtime_checkable
class RealtimeEquityStreamAdapter(Protocol):
    """Pre-wired contract for licensed US SIP or broker-entitled real-time streams."""

    def capabilities(self) -> DataQualityCapabilities: ...

    async def subscribe_ticks(
        self,
        symbols: Sequence[str],
    ) -> AsyncIterator[EquityTickEvent]: ...

    async def unsubscribe(self, symbols: Sequence[str]) -> None: ...


@runtime_checkable
class OptionsChainAndTickAdapter(Protocol):
    """Pre-wired contract for OPRA real-time option chain, Greeks, and sweep flow."""

    def capabilities(self) -> DataQualityCapabilities: ...

    async def fetch_option_chain(
        self,
        underlying_symbol: str,
        as_of_utc: datetime | None = None,
    ) -> list[OptionContractQuote]: ...

    async def stream_option_trades(
        self,
        underlying_symbols: Sequence[str],
    ) -> AsyncIterator[OptionContractQuote]: ...


@runtime_checkable
class OrderflowDepthAdapter(Protocol):
    """Pre-wired contract for L2 MBP-10 / L3 MBO order book and true tick orderflow."""

    def capabilities(self) -> DataQualityCapabilities: ...

    async def fetch_book_snapshot(
        self,
        instrument_id: str,
        depth_levels: int = 10,
    ) -> OrderBookSnapshot: ...

    async def stream_depth_updates(
        self,
        instrument_ids: Sequence[str],
    ) -> AsyncIterator[OrderBookSnapshot]: ...
```

- **Zero Silent Downgrade（零静默降级铁律）运行期行为**：
  1. 当用户或策略请求依赖 `FULL_US_SIP`（如全美盘中实时成交量突破监控）、`OPRA_LIVE_TICKS`（如期权异动扫单与实时 Gamma 墙）或 `L2_MBP10` / `L3_MBO`（如真实订单簿失衡）的能力时，路由层在执行前强制调用 `require_capabilities()`；
  2. 在仅配置 Tier 0 免费源的默认状态下，系统**绝不静默降级**到 IEX `~2–3%` 流量或 OHLCV `BAR_PROXY` 蒙混过关，而是立即抛出结构化 `CapabilityGateError`（HTTP `422 DATA_CAPABILITY_UNSATISFIED`），在 UI 清晰提示 **“预留接口未接入授权源：需接入 [FULL_US_SIP / OPRA / L2_MBP10] 授权适配器”** 并给出当前可用免费替代路径（如仅做已收盘日/4h 级别研究，并显式标注 `BAR_PROXY`）。

### 8.4 四阶段零重构演进路线（从 `$0` 冷启动到按需插拔授权源）

| 阶段 | 月数据成本 | 启用数据源 | 对应 `contracts.py` 能力层级与诚实边界 |
| :--- | :---: | :--- | :--- |
| **Phase 0：零配置冷启动** | **`$0`** | `SEC EDGAR` + `yfinance` + `US Treasury` + `CBOE CDN` + `Binance Vision` + `Coinbase Public` + `DefiLlama` | `FREE_PUBLIC` / `FREE_PERSONAL`；零 Key 跑通美股全史日线、2.9 年 `60m/4h(RTH)`、SEC 4 维 PIT 财报与加密历史；诚实披露幸存者偏差与 15m 延迟。 |
| **Phase 1–2：5 源 US-First 免费增强（核心标配）** | **`$0`** | 填入免费注册 Key：`Alpaca Free Basic`（7+年 `15m/1h/1d`）、`BLS v2`、`BEA`、`EIA v2`、`CoinGecko Demo`、`Massive Basic`（企业行为核验） | 美股盘中深度跃至 **7+ 年**；核心宏观全官方直连 AI 合规；月维护税 `<= 4 hr`；SIP/OPRA/L2 高阶功能保持清晰能力门禁未激活态。 |
| **Phase 2+：跨市场与券商自带授权（BYOK）** | `$0` *(账户自带)* | 本地可选 `BaoStock` / 腾讯（×100 修复）/ `ALFRED`（禁训练隔离）/ `Longbridge OpenAPI` 或 `IBKR`（`BROKER_ENTITLED` 只读） | 扩展 A/H 股本地研究并按需复用本人持牌券商非专业实时行情包；严格受控于 `LOCAL_RESEARCH` 与 `USER_AUTHORIZED`。 |
| **Phase 3：按需商业/专业级插件升级（可选）** | 按需订阅 / 按量计费 | 按实际策略瓶颈插拔 `Databento`（按需 ITCH/MBP-10/MBO/OPRA）、`Massive` / `Alpaca Plus`（`FULL_US_SIP`）、`ThetaData`（`OPRA_LIVE_CHAIN`）、`Norgate Data`（无退市偏差）或卖方预期源（解锁 `H1-Pro`） | 因 26 列 `BarIdentity v2`、`access_policy.py` 与 `contracts.py` 四大 Protocol 已解耦，升级仅注入对应 Adapter 与凭据，**下游引擎/指标/前端零重写**。 |

### 8.5 数据层强制 CI 验证门禁

1. **`test_sec_pit_replay_accuracy.py`**：以 `NVDA`、`AAPL`、`TSM (20-F IFRS)` 夹具验证：(a) `as_of = 2025-06-01` 精准返回 FY2025 营收 `\$130.497B`（未被 FY2026 10-K 比较栏覆盖 `first_filed_date`）；(b) FY2027 Q2/Q3 单季 OCF 差分误差 `< 0.01%`；(c) 回放态下 `0` 条 `pit_verified = false` 数据进入回测或 Copilot。
2. **`test_macro_llm_compliance_gate.py`**：注入 `ai_training_allowed = 0`（FRED）与 `THIRD_PARTY_RESTRICTED`（`VIXCLS`）记录，断言外部云端 LLM 请求体与 ML 特征矩阵出现次数 `== 0`。
3. **`test_provider_unit_and_timestamp_guards.py`**：(a) 验证腾讯 A 股 `49,685 手 -> 4,968,500 股` 换算及 100× 偏差阻断；(b) 验证 Binance 13 位毫秒与 16 位微秒（`1795996800000000`）双解析零误差；(c) 断言全仓自动同步路由中 `0` 处引用 Stooq 自动下载。
4. **`test_data_capability_gate_zero_silent_downgrade.py`**：断言当仅注册 Tier 0 免费适配器（`IEX_PARTIAL` / `DELAYED_15M` / `BAR_PROXY` / `NONE` OPRA）时，任何声明需要 `FULL_US_SIP`、`OPRA_LIVE_TICKS` 或 `L2_MBP10` 的功能调用必定抛出 `CapabilityGateError`（`code="DATA_CAPABILITY_UNSATISFIED"`），严禁静默回退至 IEX 或 `BAR_PROXY`；当注入满足契约的 Tier 1 Mock Adapter 时门禁平滑放行。
5. **每日轻量探针健康检查**：5 核心源可用率 `>= 98%`，任何 HTTP 451 / 429 / 格式变更自动写入 `quality_audit_log` 并触发诚实降级横幅。
