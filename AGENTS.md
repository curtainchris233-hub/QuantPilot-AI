# QuantPilot AI 开发约定

## 文档维护

- 编写和更新 README 时遵循 [README 编写规范](docs/README_GUIDELINES.md)。核对功能入口、运行方式、数据来源、权限和验证证据，随重要功能变更同步更新说明。
- 策略状态和界面截图以当前可核实的结果为准。记录实际验证的平台与环境。截图使用公开页面或独立示例环境，保护账户、订单和凭据。
- 使用 [云端部署指南](docs/DEPLOYMENT.md)、[架构与路线图](docs/ROADMAP.md)、[统一策略与信号开发手册](docs/UNIFIED_STRATEGY_SIGNAL_MANUAL_V5.md) 和 [开发档案](docs/V45_HANDOFF_PROGRESS.md) 维护详细说明。

## 开发规则

- 数据缺失时保留空值。回测按当时可获得的数据计算，用户导入的数据用于个人研究。
- 保持本地研究与云端管理的权限边界。本地研究模式只提供本地研究能力，云端管理、真实下单和定时任务由对应的云端配置控制。
- 修改 FastAPI 接口后，运行 `scripts/export_openapi.py` 和 `scripts/generate_ts_client.py`，再运行 `scripts/check_openapi_sync.py` 核对接口。
- 保留 `backend/tests/e2e_v45/` 中的行为、隔离与安全测试。测试失败时修复原因并复验。
- 提交前运行 `python3 scripts/security_scan.py`。密钥、私有环境文件、个人路径和临时代理目录保存在仓库之外。

## 提交前检查

在仓库根目录运行以下命令。先按 [快速开始](README.md#快速开始) 安装前后端依赖。

```bash
python3 scripts/security_scan.py
backend/.venv/bin/python scripts/check_openapi_sync.py
(cd backend && .venv/bin/python -m pytest -v)
(cd frontend && npx tsc --noEmit && npm test && npm run build)
```

网页改动的浏览器检查入口为 `frontend/e2e/`，GitHub 自动检查配置在 `.github/workflows/ci.yml`。
