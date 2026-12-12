# QuantPilot AI 开发约定

## 文档维护

- 编写和更新 README 时遵循 [README 编写规范](docs/README_GUIDELINES.md)。核对功能入口、运行方式、数据来源、权限和验证证据，随重要功能变更同步更新说明。
- 策略状态和界面截图以当前可核实的结果为准。记录实际验证的平台与环境。截图使用公开页面或独立示例环境，保护账户、订单和凭据。
- 使用 [云端部署指南](docs/DEPLOYMENT.md)、[架构与路线图](docs/ROADMAP.md)、[下一阶段完善计划](docs/NEXT_IMPROVEMENT_PLAN.md)、[统一策略与信号开发手册](docs/UNIFIED_STRATEGY_SIGNAL_MANUAL_V5.md) 和 [开发档案](docs/V45_HANDOFF_PROGRESS.md) 维护详细说明。

## 开发规则

- 数据缺失时保留空值。回测按当时可获得的数据计算，用户导入的数据用于个人研究。
- 保持本地研究与云端管理的权限边界。本地研究模式只提供本地研究能力，云端管理、真实下单和定时任务由对应的云端配置控制。
- 修改 FastAPI 接口后，运行 `scripts/export_openapi.py` 和 `scripts/generate_ts_client.py`，再运行 `scripts/check_openapi_sync.py` 核对接口。
- 保留 `backend/tests/e2e_v45/` 中的行为、隔离与安全测试。测试失败时修复原因并复验。
- 提交前运行 `python3 scripts/security_scan.py`。密钥、私有环境文件、个人路径和临时代理目录保存在仓库之外。

## 计算口径硬规则（2026-12 审计后新增，评审必查）

1. **一个指标只有一份实现**：唯一数学在 `backend/quant_core/indicators.py`，前端唯一在 `frontend/src/lib/indicators.ts`。业务模块只允许 import，不允许再内联 `avgGain/avgLoss`、`trSum/period`、`ewm(alpha=...)` 这类公式；新增指标先加真源再写测试。
2. **策略必须明示口径**：任何策略/信号使用非默认平滑（如 `method="sma"`）必须在代码与界面写明，否则一律用 Wilder。RSI 超卖、ATR 止损在两个页面上必须是同一个数。
3. **评级与撮合只有一个入口**：对用户说"好不好"只能用 `GET /api/scoring/evaluate/{symbol}`（3D 融合）；`/api/engine/quant-analysis` 的 6D 分只能标 `research_only`。任何收益/胜率/夏普必须走 `backend/backtest/execution_model.py`，禁止自定义 bps 常数。
4. **预热期只给空值**：样本不足返回 `null`/`NaN`，禁止用 0、50、1.0 等中性常量冒充"算出来的值"。
5. **评分档位只有一张表**：前端 `frontend/src/lib/scoreBands.ts`（≥75 强 / ≥55 较好 / ≥40 中性 / <40 偏弱），任何页面不得再写 `>=70`、`>=80` 之类分界。
6. **未收盘 K 线不参与评级**：评级/信号默认只用已收盘 bar（`filter_closed_bars`），盘中估算只能用独立字段标注，不得覆盖同一个 `rsi_14`。

## 提交前检查

在仓库根目录运行以下命令。先按 [快速开始](README.md#快速开始) 安装前后端依赖。

```bash
python3 scripts/security_scan.py
backend/.venv/bin/python scripts/check_openapi_sync.py
(cd backend && .venv/bin/python -m pytest -v)
(cd frontend && npx tsc --noEmit && npm test && npm run build)
(cd frontend && npm run test:design)
(cd frontend && npm run test:visual)
```

网页改动的浏览器检查入口为 `frontend/e2e/`，GitHub 自动检查配置在 `.github/workflows/ci.yml`。
布局合同与视觉回归基线的运行方式、失败信息读法和基线更新批准条件见 [自动化校验说明](docs/design/approved/自动化校验说明.md)。

## 已批准设计基准（以 apple-design-skill 为唯一准绳）

- 后续所有界面设计与页面改版的**唯一视觉与交互准绳**是 [apple-design-skill](https://github.com/naplesblue/apple-design-skill)（`apple-liquid-glass`，涵盖其 `SKILL.md`、`design-system.md`、`tokens.css`、`components.md`、`patterns.md`、`icons.md`、`motion.md`、`review.md`、`checklist.md` 与 `reference.html`）。核心硬约束：冷灰白地面 `#f5f5f7`、统一纯白表面 `#ffffff` + `rgba(0,0,0,0.07)` 细线（禁止碎片化小卡片与彩色左边框）、`backdrop-filter` 玻璃仅用于滚动后粘性顶栏/弹层/彩色 CTA 三处、正文灰度层级配单一强调蓝 `#0071e3`（保留量化涨跌与图表 AA 语义色）、系统字体栈（SF Pro / PingFang SC）、大标题负字距、数字 `tabular-nums`、触控目标 `>=44px` 与 `motion.md` / `icons.md` 规范。
- 唯一颜色与令牌真源为 `frontend/src/styles/globals.css`（引用 `var(--...)`，逐步清理退役 `--glacier-*` 别名，禁止在组件内硬编码偏离体系的色值/圆角/单层硬阴影）。
- UI 改动必须保留既有功能、真实数据、权限边界、路由与关键操作；禁止演示数据、空壳控件与无效按钮。
- 既有自动化布局合同与视觉基线位于 `docs/design/approved/`（`布局合同.md`、`pages.json`、`reference_v2/`）。按 `apple-design-skill` 推进新改版时，须先在 1536×864、1366×768、1024×768、390×844 四视口覆盖深浅主题实机截图，通过 `checklist.md` 自检并与 `reference.html` 对照，经明确审批后再同步更新视觉回归基线。
- 逐页验收记录写入 `docs/design/approved/实施记录.md`；未通过项不得标记完成。
- 布局与视觉回归检查纳入合并前检查（见 `frontend/e2e/`），不得为让错误通过而随手更新基线。
