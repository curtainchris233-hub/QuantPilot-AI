# QuantPilot AI `v4.6.0` 交付说明：市场情报中心 & 面向正常人的大白话体验升级

> **版本定位**：基于 `v1.2` 实施手册（`I01–I18` / `A49–A78`），挑选**普通投资者每天真正用得上、且无需购买昂贵付费行情接口就能诚实落地的核心能力**，同时彻底清理全站界面里的冷冰冰工程黑话，让非程序员一眼看懂。

---

## 一、这一版真正交付了什么（大白话清单）

### 1. 看懂市场风向：热门主线轮动、涨跌家数与集中度提醒（`I03, I05`）
- **后端**：`backend/intelligence/themes.py`、`backend/intelligence/sector_rotation.py`、`GET /api/intelligence/themes`、`GET /api/intelligence/rotation`
- **界面**：首页 `/` 与选股页 `/screener` 均已上线 `ThemeRotationCard.tsx`
- **解决什么痛点**：
  - 支持「近 1 天 / 近 1 周 / 近 1 月 / 近 1 季」切换，对比 AI 算力、半导体制造、存储芯片/HBM、光通信、液冷散热、电力核能、商业航天等热门主线。
  - 自动扣除大盘基准（`SPY`）同周期涨跌幅，算出真实「跑赢/跑输大盘」。
  - 明确展示「几涨几跌」与前 3 只龙头贡献占比，一眼分清是**「板块普涨」**还是**「少数龙头拉动」**。
  - **缺样本诚实门禁**：如果某个主题超过 40% 的成分股暂时没取到行情，自动标为「样本不足，暂不排名」，绝不靠一只暴涨股假装第一名。
  - **自选重叠提醒**：如果用户自选里同时盯了多只属于同一主线的股票（如 `NVDA + AVGO + MSFT + SMCI`），主动提示行业同涨同跌风险。

### 2. 第一时间盯住异动：同口径放量与跳空观察雷达（`I04, I06`）
- **后端**：`backend/intelligence/anomaly_radar.py`、`GET /api/intelligence/anomalies`
- **界面**：选股页 `/screener` 上线 `AnomalyRadarCard.tsx`
- **解决什么痛点**：
  - 盘中严格按「同时段历史成交量中位数」算放量倍数，绝不犯“拿半天成交量除以全天历史”的低级错误。
  - 结合抗极端值干扰的中位数波动偏离与隔夜跳空识别，附带低流动性与疑似除权/拆股提醒。
  - **严格安全隔离**：每一条异动卡片都带有清晰标签**「仅观察提醒 · 不是买卖指令」**（`research_state="OBSERVATION"`, `is_formal_signal=False`），绝不绕过 12 阶验真门禁，也绝不自动下单。
  - 支持严格时点（Point-in-Time）过滤 `filter_events_as_of()`，确保历史回测绝不偷看未来公告。

### 3. 核对公司事实：官方公告、高管买卖区分与行业景气（`I07–I09`）
- **后端**：`backend/intelligence/company_events.py`、`backend/intelligence/industry_kpi.py`、`GET /api/intelligence/company-events/{symbol}`、`GET /api/intelligence/industry-kpis`
- **界面**：研报页 `/research` 上线三标签 `CompanyIntelligencePanel.tsx`
- **解决什么痛点**：
  - 美股免费直连美国证监会 SEC EDGAR 官方公告原文，A 股与港股一键直达巨潮资讯网 / 港交所披露易官方页。
  - **高管增减持防误读**：严格拆清「高管自掏腰包在公开市场买入（代码 `P`）」与「公司发股权激励（`A`）、期权行权（`M`）、归属代扣税（`F`）及提前排期 `10b5-1` 计划」，不再把发股票奖励误读成高管主动抄底。
  - **行业景气指标**：内置四大云厂商 AI 资本开支、HBM/DRAM 存储周期、AI 数据中心电力需求三项可查证公开指标，带出处链接与大白话解读。
  - **分析师一致预期诚实处理**：未购买商业一致预期授权前，明确标为「暂未接入，绝不编造目标价」。

### 4. 防噪音与防误导：新闻聚类去重 & FINRA 做空/场外真相（`I10, I12`）
- **后端**：增强 `backend/intelligence/news_service.py`、新增 `backend/intelligence/short_otc.py`、`GET /api/intelligence/short-otc/{symbol}`
- **解决什么痛点**：
  - 自动把多站点转载的同一条新闻合并成一条事件卡片（保留来源列表），并拦截“SpaceX 火箭发射新闻误标成特斯拉（TSLA）”等实体张冠李戴。
  - 彻底讲清美股三个常被混淆的概念：**半月公布一次的「做空总仓位」** vs **含做市商对冲、绝不等于加空的「当日卖空成交占比」** vs **官方延迟 2–4 周公布、绝非实时暗池的「场外交易周报（ATS）」**。

### 5. 透明数据源清单 + 隔离情报候选因子 + 三分钟大白话早报（`I01–I02, I16–I17`）
- **数据源透明度（`/settings`）**：`backend/data_gateway/source_registry.py` + `DataSourceCatalogCard.tsx`，把免费已接通的 8 类数据源与暂未接入的 3 类高价付费源（OPRA 实时期权流、SIP 逐笔大单/实时暗池、华尔街一致预期）分开列清。
- **隔离情报候选因子（`GET /api/intelligence/candidate-factors`）**：在 `backend/strategy_lab/factors.py` 注册 3 个严格因果市场情报候选因子（`intel_rvol_shock`、`intel_abn_move_z`、`intel_gap_hold_momentum`），独立于原有 12 个核心因子与 `measured_v2` 正式评分权重，全部通过前缀截断 0 泄漏检验。
- **每日三分钟大白话早报**：`backend/decision/daily_report.py` 新增 6 段「正常人三分钟速读清单」（今日结论 / 行业主线 / 自选异动 / 观察 vs 已验真策略 / 风险与大事 / 数据覆盖透明度）。

### 6. 全站大白话 UX 升级 & 「我的常用」快捷收藏（`I11`）
- 顶部搜索框新增持久化「我的常用」标的星标收藏与一键移除（`Navbar.tsx`）。
- 全面清理设置页、后台任务中心、导入导出卡片、云端同步弹窗、趋势判断复盘本与新手引导里的冷冰冰工程黑话（例如去掉 `subsystems_v2`、`HTTP 409 SYNC_VERSION_CONFLICT`、`BarIdentity`、`allow_formal_signals=false`、`有界并发/协作取消` 等外露给普通用户的开发术语）。

### 7. 内置 708 只长桥多市场自选与 19 个主题分组 + 云端公开情报打通（`PR #42–#43`）
- **云端公开访问打通（`PR #42`）**：云端部署下未登录访客可直接浏览主题轮动、放量异动观察、官方公告、行业景气、做空/场外说明与数据源透明清单等只读市场情报，私有账户与写操作继续严格隔离。
- **内置 708 只多市场自选库与 19 个完整分组（`PR #43`）**：
  - `backend/intelligence/default_watchlist_catalog.json` 内置 **708 只**有效标的（681 美股/ETF + 15 A 股 + 11 港股 + 1 加密现货 `BTC-USDT`）与 **19 个**长桥主题分组（`00｜核心投资池`、`00B｜近期交易机会`、`01｜科技巨头与核心关注` … `17｜宏观商品债券与私募`），诚实剔除 17 个不支持的期权合约、内部指数与未上市/非覆盖市场代码，并打入桌面端侧车（`quantpilot_local.spec`）。
  - 首屏并行刷新前 36 只核心/持仓/置顶实时报价，其余标的毫秒级透传公司名称并在切分组或搜索时按需批量拉价（`GET /api/market/quotes` 并行加速），首页支持 19 分组折叠展开、实时筛选与 40 条分页。
  - 新增 `POST /api/workbench/watchlist/import-catalog`，支持老数据库一键无损合并补齐全部 708 只标的与 19 个分组。

---

## 二、`v1.2` 验收口径诚实对照（`A49–A78`）

| 验收项 | 状态 | 说明 |
| --- | --- | --- |
| `A49–A50, A70` 数据源分层、权限与未授权诚实降级 | ✅ 已实现并自动测试通过 | `test_a49_a50_source_registry_tiers_and_unlicensed_honesty` + `/settings` 透明清单 |
| `A51–A52` 版本化主题池与自选重叠集中度提醒 | ✅ 已实现并自动测试通过 | `test_a51_a52_themes_versioned_with_evidence_and_overlap_warning` |
| `A53–A54` 统一时点事件契约与零未来函数截断校验 | ✅ 已实现并自动测试通过 | `test_a53_a54_pit_event_zero_lookahead_filter` |
| `A55–A56` 多周期主线轮动、相对强弱、涨跌家数与样本不足防假第一 | ✅ 已实现并自动测试通过 | `test_a55_a56_rotation_rs_breadth_and_coverage_honesty_guard` |
| `A57–A59` 同口径盘中放量倍数、稳健异动检测与仅观察隔离 | ✅ 已实现并自动测试通过 | `test_a57_same_slot_intraday_rvol_never_uses_full_day_denominator`、`test_a58_a59_*` |
| `A60–A62` SEC 官方公告、Form 4 区分股权激励与诚实一致预期 | ✅ 已实现并自动测试通过 | `test_a61_form4_separates_open_market_from_grants_tax_and_10b5_1`、`test_a60_a62_*` |
| `A63` 行业景气 KPI 结构化字典（AI 资本开支 / 存储 / 电力） | ✅ 已实现并自动测试通过 | `test_a63_industry_kpi_dictionary` |
| `A64` 实体消歧（SpaceX/TSLA、PacSun/NVDA）与新闻聚类去重 | ✅ 已实现并自动测试通过 | `test_a64_news_entity_disambiguation_and_syndicate_clustering` |
| `A65, A76` 移动端 390px 零横向溢出 + 全站大白话卡片 E2E | ✅ 已实现并 Playwright 通过 | `frontend/e2e/workstation.e2e.ts`（桌面 `1366x768` + 手机 `390x844`，共 12 项） |
| `A66–A67` FINRA 做空总仓位 / 当日卖空占比 / 延迟场外周报拆分 | ✅ 已实现并自动测试通过 | `test_a66_a67_finra_short_and_ats_strict_separation` |
| `A68–A72` 商业付费源（OPRA 实时期权 / SIP 逐笔 / 实盘链上） | ⏸️ 诚实未接入（按设计降级） | 未订阅高价商业授权前一律如实显示「暂未接入」，绝不伪造数据或触碰私钥 |
| `A73–A74` 情报候选因子隔离注册与前缀截断零泄漏验证 | ✅ 已实现并自动测试通过 | `test_a73_a74_candidate_factors_isolated_and_zero_leakage` |
| `A75` 每日早报 6 段大白话三分钟速读清单 | ✅ 已实现并自动测试通过 | `test_a75_daily_report_plain_six_section_digest` |
| `A77–A78` 安全扫描、OpenAPI 零漂移与全量回归 CI | ✅ 全部通过 | 0 安全命中、194 操作 / 199 Schema 0 漂移，三平台桌面打包全绿 |
