# QuantPilot AI 2.0 开发宪章与工程约定

> **架构权威层级（Tier 1 唯一真源）**：本 `AGENTS.md` 与 [QuantPilot AI 2.0 总架构蓝图](docs/v2_architecture/README.md)（含 `docs/v2_architecture/01`–`15`、`cross_review_log.md` 与锁定决策 `ADR-01..ADR-15`）构成仓库最高技术依据。任何历史 1.x 云端 SaaS、Glacier 视觉或旧规划文档与 2.0 蓝图冲突时，一律以 Tier 1 为准。

## 架构定位与文档权威体系

- **唯一产品定位**：QuantPilot AI 2.0 是**本地优先 · 统计诚实 · 证据驱动的个人系统化投研桌面工作台**（Electron 35 + Vite 6 / React 19 SPA + FastAPI/Polars Sidecar + SQLite WAL + 26 列 `RAW` Parquet；可选单向 2c/2.5GB VPS 插件默认关闭）。物理退役全云端 SaaS 多用户架构与 Cloudflare 边缘 JS 重复量化引擎。
- **四级文档权威层级**（详见 [代码重构与文档权威清单](docs/v2_architecture/13_code_refactoring_and_migration_inventory.md) §5）：
  - **Tier 1（最高权威）**：`AGENTS.md` + [docs/v2_architecture/README.md](docs/v2_architecture/README.md)（`01`–`15` 与 `cross_review_log.md`）。
  - **Tier 2（专题支撑）**：`README.md`、[README 编写规范](docs/README_GUIDELINES.md)、[PO3 结构位说明](docs/PO3结构位说明.md)、`docs/design/references/apple-liquid-glass/` 及同步至 2.0 的 `docs/design/approved/` 布局与视觉合同。
  - **Tier 3（只读历史档案）**：旧版 `ROADMAP.md`、`V45_*`、`audit/`、`qp38/`、`qp50/` 等仅作法证溯源，**严禁作为 2.0 架构或当前运行态依据**。
  - **Tier 4（已退役删除）**：已物理清除旧 Glacier 视觉规范、过期 `01–33` 截图、冗余边缘引擎与废弃云端设计稿，严禁恢复或重新引入。
- 编写和更新 README 时遵循 [README 编写规范](docs/README_GUIDELINES.md)。策略状态、性能基线和界面截图以当前可核实的实机结果为准，记录实际验证平台与环境，并严格保护账户、订单与凭据。

## 开发与安全规则

- **数据诚实与 PIT 因果**：数据缺失时保留空值（`null`/`NaN`）；回测、因子与 AI 投研严格按 `available_at_utc <= cutoff` 当时可获得的数据计算，严禁未来函数与无 PIT 退市数据冒充无偏结论；用户导入数据仅用于个人本地研究。
- **本地优先与实盘永久安全锁**：真实资金委托在数据库级永久锁定关闭（`live_execution_locked_off = 1` / `TRADING_LIVE_ENABLED=false`）；严禁跨 `book_type`（`SHADOW_VIRTUAL` / `LOCAL_PAPER` / `MANUAL_IMPORTED` / `BROKER_READONLY`）资产加总，严禁未归因或历史回填（`BACKFILL`）成交污染策略前向验证与死亡评估。
- **接口与契约同步**：修改 FastAPI 接口后，运行 `scripts/export_openapi.py` 和 `scripts/generate_ts_client.py`，再运行 `scripts/check_openapi_sync.py` 核对接口。
- **回归与安全门禁**：保留 `backend/tests/e2e_v45/` 与 `backend/tests/test_w2_legacy_engine_surface.py` 中的行为、隔离、退役与安全测试；测试失败时修复根因并复验。提交前必须运行 `python3 scripts/security_scan.py`，密钥、私有环境文件、个人路径和临时目录保存在仓库之外。

## 计算口径硬规则（QuantPilot AI 2.0 升级，评审必查）

1. **一个指标只有一份实现**：唯一数学真源在 `backend/quant_core/indicators.py`，前端离线/回放镜像唯一在 `frontend/src/lib/indicators.ts`（受跨语言 `< 1e-10` 黄金测试锁死）。业务模块只允许 import，严禁内联 `avgGain/avgLoss`、`trSum/period`、`ewm(alpha=...)` 等公式；新增指标先加真源再写测试。`scripts/check_indicator_singletons.py` 必须保持 **0 豁免项**，严禁重新引入重复的边缘/前端 JS 量化引擎。
2. **策略必须明示口径**：任何策略/信号使用非默认平滑（如 `method="sma"`）必须在代码与界面写明，否则一律用 Wilder。RSI 超卖、ATR 止损在所有工作区与复盘视图中必须是同一个数。
3. **零主观综合分·全证据驱动与唯一撮合入口（2.0 ADR-09 升级）**：用户面向的决策、选股排序、信号、核心证券研究主视图与策略淘汰路径**严禁使用主观 3D/6D 拼盘总分**主导判断，必须只输出客观**证据三元组**（客观市场体制 `Regime` + 策略规则与样本外 OOS/前向证据 + 可核验硬指标分位与原始事实）；任何遗留评分端点仅作历史兼容且严禁标榜为交易建议或排位依据。任何收益、胜率、夏普与模拟撮合必须走唯一 `backend/backtest/execution_model.py` 并经由完整 `RiskGuard`，严禁自定义 bps/佣金常数或绕过撮合模型直接改账。
4. **预热期只给空值**：样本不足返回 `null`/`NaN`，禁止用 `0`、`50`、`1.0` 等中性常量冒充算出来的值；少于最小样本门槛（如 `< 10` 笔已平仓交易）强制隐藏胜率百分比。
5. **零内联主观评分分界与证据档位唯一真源（2.0 ADR-09 升级）**：2.0 决策与排序路径全面采用客观证据三元组（无主观分档）；过渡期任何仍展示历史只读档位的遗留页面只能引用唯一映射真源 `frontend/src/lib/scoreBands.ts` 并受 `scripts/check_score_bands.py` 只减不增门禁约束，任何页面或组件严禁私自硬编码 `>=70`、`>=80` 等内联分界。
6. **未收盘 K 线不参与评级与信号**：评级、扫描与正式信号默认只用已收盘 bar（`filter_closed_bars` / `available_at_utc` 因果屏障），盘中估算只能用独立字段标注，不得覆盖同一个 `rsi_14` 或触发正式策略信号。

## 提交前检查

在仓库根目录运行以下命令（先按 [快速开始](README.md#快速开始) 安装前后端依赖）：

```bash
# 1. 安全、代码卫生与单一真源治理门禁
python3 scripts/security_scan.py
backend/.venv/bin/python scripts/check_indicator_singletons.py
backend/.venv/bin/python scripts/check_score_bands.py
backend/.venv/bin/python scripts/check_noqa_budget.py
backend/.venv/bin/python scripts/check_openapi_sync.py

# 2. 四项独立复算与因果审计脚本（禁止用被测模块自证）
backend/.venv/bin/python scripts/verify_indicators_independent.py
backend/.venv/bin/python scripts/verify_backtest_independent.py
backend/.venv/bin/python scripts/verify_ledger_independent.py
backend/.venv/bin/python scripts/verify_factor_causality.py

# 3. 前后端全量自动化测试、类型检查与视觉回归
(cd backend && .venv/bin/python -m pytest -v)
(cd frontend && npx tsc --noEmit && npm test && npm run build)
(cd frontend && npm run test:design)
(cd frontend && npm run test:visual)
```

网页与桌面界面的浏览器检查入口为 `frontend/e2e/`，GitHub 自动检查配置在 `.github/workflows/ci.yml`。
布局合同与视觉回归基线的运行方式、失败信息读法和基线更新批准条件见 [自动化校验说明](docs/design/approved/自动化校验说明.md)。

## 已批准视觉与动效设计基准（QuantPilot AI 2.0）

- **唯一视觉与动效准绳**：以 [apple-design-skill](https://github.com/naplesblue/apple-design-skill)（`apple-liquid-glass`）、`emilkowalski/apple-design` 及 `emil-design-eng` 工程工艺与流畅动效规范为唯一视觉与交互标准，结合 [页面设计规格](docs/v2_architecture/10_page_design_specifications.md) 与 [高保真设计原型](docs/v2_architecture/11_high_fidelity_design_and_prototype.md) 锁定的 **Direction C（Hybrid Workbench）** 桌面工作台体系执行。
- **色彩、材质与排版硬约束**：
  - 浅色冷灰白地面 `#f5f5f7`、纯白表面 `#ffffff` + `rgba(0,0,0,0.07)` 细线、单一强调蓝 `#0071e3`；2.0 深色工作台统一收敛至中性暗面令牌（向 `#0B0F17` / `#141923` / `#1C2331` / `#0A84FF` 演进），保留量化涨跌与图表 WCAG 2.2 AA 语义色。
  - `backdrop-filter` 玻璃材质**仅限三处**：滚动后粘性顶栏、弹层/Popover、彩色主 CTA；禁止碎片化嵌套小卡片、彩色左边框与 `--glacier-*` 历史样式回流。
  - 系统字体栈（SF Pro / PingFang SC）、大标题负字距、所有价格/涨跌/仓位/指标数字强制 `tabular-nums`、交互触控目标 `>=44px`。
- **流体动效与交互工程纪律（`emil-design-eng`）**：
  - 所有过渡与微交互必须可中断、物理克制（优先 `ease-out-quart`/`ease-out-quint` 与轻量弹簧曲线，避免弹跳炫技与阻塞交互的长动画），仅动画合成层属性（`transform`/`opacity`），并在 `prefers-reduced-motion` / `prefers-reduced-transparency` 下无损降级。
- **令牌真源与功能完整性**：
  - 唯一颜色与令牌真源为 `frontend/src/styles/globals.css`（组件内仅引用 `var(--...)` 或 Tailwind 语义令牌，禁止硬编码偏离体系的色值、半像素字号或单层硬阴影）。
  - UI 改动必须保留既有功能、真实数据、权限边界、路由与关键操作；禁止演示数据、空壳控件、无效按钮与为让测试通过而随手覆写视觉基线。
  - 既有自动化布局合同与视觉基线位于 `docs/design/approved/`（`布局合同.md`、`pages.json`、`reference_v2/`）；推进 2.0 改版须在多桌面与移动视口覆盖深浅主题实机截图、通过 `checklist.md` 与 axe 无障碍检查，经明确审批后再同步升级至 `reference_v3/`。
