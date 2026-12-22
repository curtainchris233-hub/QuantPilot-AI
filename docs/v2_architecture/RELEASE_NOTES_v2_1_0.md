# QuantPilot AI v2.1.0

本版优先支持 Windows x64。当前分发渠道为 **内部测试包（`INTERNAL_TEST_BUILD`）**，真实资金委托永久关闭。升级前请备份本地数据库。若旧环境显式设置了 `APP_VERSION`，请移除旧值，让应用读取随包提供的 `VERSION`。

## 主要变化

- **Windows 桌面**　NSIS 安装测试覆盖启动、强制退出、进程回收、卸载和用户数据保留。修复未签名构建跳过主程序图标和版本资源的问题，安装后检查图标及产品信息。
- **数据状态**　设置页和任务中心共享 `TtlStatusCache` 缓存的 `/api/v2/data-health` 结果。行情按交易日核对，财报按报告期核对。下载工具新增 `--profile expanded`，可分批请求 145 个标的的行情及其中 50 家公司的 SEC 财报。实际入库取决于数据源。
- **研究分析**　独立实现风险统计、市场广度、波动率锥和 Fama-MacBeth 回归。新增 6 个按披露时点计算的基本面因子、最长 10 年的杜邦分解、4 类财务异常检查及 GTJA Alpha 191 中的 24 个因子。本地 SQL 查询采用只读连接、表列授权、超时和行数限制。
- **账本与信号**　Alembic 迁移至 SQLite `user_version=210`。6 表不可变复式账本隔离四类账户，A09 用 3 张表跟踪事件、投递和后续结果。
- **维护与接口**　移除 1.x 云端部署脚本、废弃的适配器、链上与同步模块，拆分前后端大型文件。抽象语法树检查约束组合优化与 Parquet 写入边界。`openapiClient.ts` 使用生成的请求和响应类型，无新增运行时依赖。

## 自动检查覆盖范围

[前序提交 ac9b4e7（PR #100）的持续集成与跨平台打包](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51153761656)已 **7/7 全部通过**：后端测试（`14m48s`）、前端构建与六视口无障碍（`4m52s`）、V-06 独立验证（`1m11s`）、安全扫描（`19s`）、桌面安全与单测（`1m16s`）、[Windows x64 打包与安装冒烟](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51153761655/job/157981864139)（`30m39s`）及 [macOS ARM64 打包](https://github.com/curtainchris233-hub/QuantPilot-AI/actions/runs/51153761655/job/157981864148)（`18m7s`，产物 `491.1 MB`）。

Windows x64 实测报告 `windows-smoke-report.json` 记录 `passed: true`、`self_check_ok: true`、`install_ok: true`、`exe_icon_matches_build: true`（`32x32 pixels compared with build/icon.ico`）、`exe_metadata_matches_build: true`、`installer_unsigned: true`、`exe_unsigned: true`、`startup_ms: 295`、`orphan_exit_ms: 154`、`orphan_count_after_3s: 0`、`uninstall_ok: true`、`userdata_preserved_after_uninstall: true`（两份日志 0 error / 0 warning）。前序检查不代替 v2.1.0 最终安装包自身验收。

## 已知限制

- 尚未配置可信签名证书。内部测试包保持 `signed: false`、`notarized: false`、`auto_update_enabled: false`。Windows 多屏缩放、任务栏图标、交易导入和长时间运行仍待人工探索性验收。
- `macos-15` 托管运行器此前数次排队超时（如 PR #92），PR #100 已跑通 macOS ARM64 未签名构建（`491.1 MB`）；v2.1.0 最终标签的 Mac 构建与真机验收仍以对应 CI 及真机核验为准。
- **`0/6 Validated`**。第 11 阶段（S11）的 14 个实际交易日观察期尚未完成，还须满足至少 10 笔可归因的已平仓交易等条件。`start_s11_shadow_forward.py` 可初始化或恢复影子账户并查询进度。回填、回放和未归因成交不能补足观察期。
- **`survivorship_coverage_ratio: null`**。历史成分和退市证券覆盖率未知，扩展清单无法消除幸存者偏差。结果仅供探索，详见 [退市数据可行性分析](https://github.com/curtainchris233-hub/QuantPilot-AI/blob/69623c4e522e44b90b143509dd0b2e9d4b59f8f7/docs/v2_architecture/16_delisted_pit_feasibility.md)。
