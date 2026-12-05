# QP-010 权限矩阵与健康一致性证据

## 结论

本项在隔离环境完成，不是生产管理员验收：

- 基线提交：`a119ab9ac32041525def93976489d2bffd12ec5e`，分支 `codex/qp38-acceptance-final`。
- 自动枚举 FastAPI 实际注册的 **275 个路由/方法对**。
- 云端矩阵 **1100/1100 通过**，本地研究矩阵 **825/825 通过**；合计 **1925/1925，失败 0，跳过 0**。
- 管理员可读模拟监管接口；无权限公开用户访问同一接口为 `403 ADMIN_ROLE_REQUIRED`。
- 数据库不可用时 `/healthz` 实测 `503 {"status":"DEGRADED"}`。
- 后台心跳过期时，`/api/settings/health.status` 从 `HEALTHY` 变为 `DEGRADED`，子系统的 `background_scan.status=stale`、`error=HEARTBEAT_STALE`；即使 `blocks_operations=false`，顶层也不会隐藏为正常。写入新的成功心跳后恢复 `HEALTHY`。
- 真实前端管理员页面复现了同样的状态：设置右侧逐项展示 9 个真实子系统；过期时侧栏“系统明确报告降级”、右侧“部分降级”、后台巡检行“数据过期”，其余 8 行为正常；点击侧栏的真实健康探查后两处同时恢复“核心服务均已明确确认”与“全部正常”。
- 全程实盘能力关闭：Live 券商账户 `0`，`ExecutionOrder=0`、`ExecutionFill=0`、模拟订单 `0`，风险策略均为 `READ_ONLY_PAPER`，`can_execute_live=false`、`can_submit_live_order=false`。

**未验证生产管理员矩阵。** 本证据使用隔离 SQLite、隔离本地 PostgreSQL 临时管理员会话和测试依赖链，不能替代生产账号、生产数据库或真实券商的验收。

## 环境与隔离

- 后端基线服务：`127.0.0.1:18081`，`RUNTIME_MODE=cloud`、`ENVIRONMENT=production`、独立 SQLite，`ENABLE_SCHEDULER=false`、`MONITOR_ENABLED=false`、`DAILY_REPORT_ENABLED=false`。
- 前端管理员复验后端：`127.0.0.1:18084`，独立 SQLite；调度进程和监控 Worker 均未启动。临时 Better Auth 管理员数据库使用本机隔离 PostgreSQL `127.0.0.1:15432`，仅用于生成 `127.0.0.1:13010` 的管理员页面会话。
- 最终前端页面来自独立副本（逻辑别名 `QP010_ISOLATED_FRONTEND`；采集机实际目录未入库）：复制当时源码后在该副本内构建 Next.js `15.5.29`，监听 `127.0.0.1:13010`，视口 `1536x864`、浅色主题。共享工作树的 `13005/13008` 已停止，最终构建、启动和截图均未触碰共享 `frontend/.next`。
- 所有外部 LLM、行情、邮件和券商凭据为空。为让 9 个真实子系统中的通知通道显示已配置状态，隔离实例设置了一个不可用的本机占位通知通道；未触发任何外发请求。
- 后端测试命令在仓库根目录执行；前端构建、类型检查、Vitest 和设计合同检查在独立副本执行。全程不读取生产 Cookie、生产管理员账号或真实券商凭据。

历史日志中的 `<QP_REPO_ROOT>`、`<QP010_ISOLATED_FRONTEND>` 与
`<QP010_RUNTIME_DATA>` 是打包时替换的路径占位符，不是断言字段；测试数量、
状态和结论未改。

## 会话与身份构造

### 云端

保护路由统一经过 `require_gateway_access`：

- 必须提供 `X-QuantPilot-Service-Secret`；
- 管理员还必须提供 `X-QuantPilot-User-Role: admin`；
- 缺少或轮换后的旧服务密钥为 `401 GATEWAY_REQUIRED`；
- 服务密钥有效但为公开用户时，公开只读/计算路由允许通过，其余为 `403 ADMIN_ROLE_REQUIRED`。

### 本地研究

- 必须提供逐次启动的 `X-QuantPilot-Local-Token`，并要求 loopback Origin；
- 缺少或轮换后的旧令牌为 `401 LOCAL_SESSION_UNAUTHORIZED`；
- `local_owner` 可访问研究接口，但 36 个云端管理/实盘路由为 `403 LOCAL_ADMIN_FORBIDDEN`。

代码中没有“按时间自然过期”的自有 JWT；本项所称“过期会话”是把服务密钥或本地令牌轮换后，旧凭据立即失效。轮换测试同时验证旧值失败、新值成功。真实 Better Auth 的时间型 session 过期属于未覆盖边界。

## 路由矩阵

测试文件：`backend/tests/e2e_v45/test_qp010_permission_matrix.py`

工作方式：

1. 从 `main.app.routes` 和实际挂载的 `APIRoute` 枚举所有具体路由/方法，跳过 `/healthz`、`HEAD`、`OPTIONS`。
2. 使用真实 FastAPI TestClient 和真实认证依赖。
3. 认证依赖通过后立刻返回测试哨兵 `418 AUTH_PROBE_PASSED`，不进入业务处理器，因此矩阵本身不会创建、修改或提交任何订单。
4. 逐路由记录身份、期望/实际状态码、错误码和通过情况。

云端四种身份：

| 身份 | 结果 |
| --- | --- |
| 缺少服务密钥 | 275/275 通过，全部 `401 GATEWAY_REQUIRED` |
| 轮换后的旧服务密钥 | 275/275 通过，全部 `401 GATEWAY_REQUIRED` |
| 有效服务密钥 + 无权限公开用户 | 108 个公开只读/计算路由到认证哨兵；167 个路由 `403 ADMIN_ROLE_REQUIRED` |
| 有效管理员 | 275/275 到认证哨兵，`418 AUTH_PROBE_PASSED` |

本地研究三种身份：

| 身份 | 结果 |
| --- | --- |
| 有效 `local_owner` | 239 个研究接口到认证哨兵；36 个云端管理路由 `403 LOCAL_ADMIN_FORBIDDEN` |
| 缺少本地令牌 | 275/275 `401 LOCAL_SESSION_UNAUTHORIZED` |
| 轮换后的旧本地令牌 | 275/275 `401 LOCAL_SESSION_UNAUTHORIZED` |

`418` 是测试探针固定哨兵，不代表生产接口返回 418；它证明请求已通过真实认证依赖，同时避免执行任何业务写操作。

### 监管读取越权

`supervision_access.json` 记录：

- `/api/monitor/status`：管理员 `200`，公开用户 `403 ADMIN_ROLE_REQUIRED`。
- `/api/trading/portfolio/overview`：管理员 `200`，公开用户 `403`，本地 `local_owner` `200`。
- `/api/settings/diagnostics/export`：管理员 `200`，公开用户 `403`。
- `/api/workbench/pulse?scope=PRIVATE_OWNER`：管理员 `200`，公开用户 `403`。
- `/api/workbench/pulse?scope=CLOUD_ADMIN`：本地 `local_owner` `403 LOCAL_ADMIN_FORBIDDEN`。

### 503

隔离测试把本地 SQLite 引擎置为不可用后，`GET /healthz` 返回：

```json
{"status":"DEGRADED"}
```

HTTP 状态为 `503`。本项只实测 `/healthz` 的数据库不可用语义，**没有把所有路由在数据库故障下都宣称为 503**；认证矩阵已经覆盖全部路由的 401/403 认证阶段，但业务处理器在数据库故障下的错误映射不在本项全量范围内。

## 健康一致性

### 后端

`health_heartbeat_lifecycle.json` 与 `test_qp010_background_heartbeat_degrades_and_recovers_health` 记录：

| 状态 | 顶层 status | background_scan | error | blocks_operations |
| --- | --- | --- | --- | --- |
| 无执行记录 | `HEALTHY` | `idle` | `null` | `false` |
| 插入 1 小时前 RUNNING 心跳 | `DEGRADED` | `stale` | `HEARTBEAT_STALE` | `false` |
| 插入新的 OK 完成记录 | `HEALTHY` | `healthy` | `null` | `false` |

这说明 root 对 `backend/api/settings.py` 的顶层聚合改动有效：`blocks_operations=false` 的过期巡检不会被误报为正常。该文件未被本任务回退或修改。

### 前端

侧栏通过 viewer 的 `health.status` 驱动的统一健康状态展示；设置页右侧状态栏现在逐项展示 `subsystems_v2` 的全部 9 个真实子系统。修复前它只汇总四个可见服务行，后台心跳过期时可能仍显示“全部正常”。最小修复：

- 新增 `frontend/src/features/settings/railHealth.ts`：顶层 `health.status` 的归一结果优先于全部可见服务行；降级、过期、离线、异常和未知状态都不会显示为正常。
- `SettingsStatusRail.tsx` 接收顶层 `overallStatus`。
- `settings/page.tsx` 把 `health.data.status` 传给右侧状态栏，展示 9 个真实子系统，并监听真实健康探测事件同步本地详情。
- `lib/viewer.tsx` 在全局健康探查成功后广播 `qp:health-changed`；这修复了实测中“侧栏已恢复、设置右侧仍停留降级”的不一致。

真实浏览器证据：

- `screenshots/02-admin-settings-healthy-1536x864.png`：正常，侧栏“核心服务均已明确确认”，右侧 9 行全部为“正常”且徽标为“全部正常”。
- `screenshots/04-admin-settings-stale-1536x864.png`：心跳过期，侧栏“系统明确报告降级”，右侧徽标“部分降级”；“后台巡检任务”行本身为“数据过期”，其余 8 行为“正常”，说明变化来自真实顶层健康字段而非伪造的整页错误。
- `screenshots/07-admin-settings-recovered-1536x864.png`：在侧栏弹出层点击“立即重新检查系统状态”，触发真实 `/api/settings/health` 探查后，侧栏和设置右侧同时恢复“核心服务均已明确确认”/“全部正常”。
- `raw/ui-health-consistency.json`、`raw/ui-stale-status-final.json`、`raw/ui-recovered-status-final.json`、`raw/ui-*-dom-final.txt`：保存页面实际读取到的 9 行状态、侧栏 aria-label、徽标和 DOM 文本。

## 实盘关闭与 0 订单

`runtime-safety-18084.json` 和 `runtime-safety-18081.json` 记录：

- Live 券商账户：`0`；唯一账户为 `local_paper` / `PAPER`，不是真实券商。
- `execution_orders=0`、`execution_fills=0`、`simulated_orders=0`。
- 风险策略均为 `READ_ONLY_PAPER`，`live_unlocked_at=null`。
- 健康能力返回 `live_channel_enabled=false`、`can_execute_live=false`、`can_submit_live_order=false`，限制原因 `BROKER_LIVE_ACCOUNT_NOT_CONFIGURED`。

矩阵探针本身也在认证成功后停止，不执行路由处理器；因此权限测试没有产生真实委托。

## 复现命令

在隔离工作树根目录执行：

```bash
OUT="docs/qp38/证据/QP-010-权限矩阵与健康一致性-20261205"
QP010_MATRIX_REPORT_DIR="$OUT/raw" \
  backend/.venv/bin/python -m pytest \
  backend/tests/e2e_v45/test_qp010_permission_matrix.py \
  -q -o addopts=''
```

回归：

```bash
backend/.venv/bin/python -m pytest \
  backend/tests/test_qp010_access_capabilities.py \
  backend/tests/test_api_endpoints.py \
  -q -o addopts=''
```

前端：

```bash
QP010_ISOLATED_FRONTEND="${QP010_ISOLATED_FRONTEND:?请先设置独立前端副本目录}"
cd "$QP010_ISOLATED_FRONTEND"
NEXT_TELEMETRY_DISABLED=1 ./node_modules/.bin/next build
./node_modules/.bin/tsc --noEmit
./node_modules/.bin/vitest run
PLAYWRIGHT_SKIP_WEBSERVER=1 BASE_URL=http://127.0.0.1:13010 \
  ./node_modules/.bin/playwright test --project=design-desktop
```

构建和页面验证必须在独立副本执行；**不得**在共享 `frontend` 启动 Next 构建、dev 或 start。

实盘安全快照（替换为本机隔离数据库和已保存的健康响应）：

```bash
QP010_RUNTIME_DATA="${QP010_RUNTIME_DATA:?请先设置隔离运行数据目录}"
python3 "$OUT/scripts/runtime_safety_snapshot.py" \
  --db "$QP010_RUNTIME_DATA/data/quantpilot.db" \
  --health-json "$OUT/raw/admin-health-final-18084.json" \
  --out "$OUT/raw/runtime-safety-18084.json" \
  --runtime-mode cloud
```

健康故障/恢复复现：用 SQLite 向 `background_job_runs` 插入 `monitor_cycle` 的旧 `RUNNING` 行，观察 `/api/settings/health.status=DEGRADED`；再插入 `OK/COMPLETED` 的新行，观察恢复为 `HEALTHY`。

## 测试结果

| 检查 | 结果 |
| --- | --- |
| `pytest test_qp010_permission_matrix.py` | **6 passed** |
| 云端路由矩阵 | **1100 passed / 0 failed / 0 skipped** |
| 本地研究路由矩阵 | **825 passed / 0 failed / 0 skipped** |
| `pytest test_qp010_access_capabilities.py + test_api_endpoints.py` | **25 passed** |
| 最终源码 `tsc --noEmit` | 退出码 `0` |
| 最终源码 Vitest | **15 个文件、107 个测试通过** |
| 最终源码设计合同检查 | **38 passed** |
| 独立副本 Next 生产构建 | 成功，20 个路由生成 |

原始输出：`logs/pytest-qp010-permission-matrix.log`、`logs/pytest-qp010-regression.log`、`logs/frontend-build-isolated.log`、`logs/frontend-source-snapshot-hashes.txt`、`logs/frontend-tsc-final.log`、`logs/frontend-vitest-final.log`、`logs/frontend-test-design-final.log`。

## 未覆盖的生产条件

- **生产管理员矩阵：未验证（不是通过）。** 无生产管理员账号、生产 Better Auth/Supabase session、生产 Cookie。
- 未验证真实生产数据库断开时的所有业务路由错误码；只实测 `/healthz` 的 503。
- 未验证真实券商/交易所连接、实盘授权或撤单对账；这是刻意关闭的边界。
- 未做 external DNS/HTTP 依赖故障下的全路由矩阵；测试使用隔离进程和本地数据。
- 真实时间型 token/session 过期未构造；本项验证的是密钥/令牌轮换导致的旧凭据失效。
- 前端健康一致性截图为隔离管理员会话的 `1536x864` 浅色页面，不代表生产或四视口全量视觉基线。

## 文件

- `raw/cloud_permission_matrix.json`、`raw/local_owner_permission_matrix.json`：逐路由/方法矩阵原始记录。
- `raw/supervision_access.json`：管理员/公开/本地监管读取对照。
- `raw/healthz_database_unavailable.json`：503 原始响应。
- `raw/health_heartbeat_lifecycle.json`：HEALTHY → DEGRADED → HEALTHY 健康快照。
- `raw/frontend-health-stale.json`、`raw/frontend-health-recovered-public.json`：前端实际读到的健康响应。
- `raw/admin-health-stale-18084.json`、`raw/admin-health-recovered-18084.json`、`raw/admin-health-final-18084.json`、`raw/admin-health-baseline-18081.json`：隔离 admin 健康响应。
- `raw/runtime-safety-18081.json`、`raw/runtime-safety-18084.json`：券商、订单、风控策略快照。
- `raw/ui-health-consistency.json`、`raw/ui-stale-status-final.json`、`raw/ui-recovered-status-final.json`、`raw/ui-*-dom-final.txt`：页面 9 行状态与 DOM 文本。
- `screenshots/02-admin-settings-healthy-1536x864.png`、`screenshots/04-admin-settings-stale-1536x864.png`、`screenshots/07-admin-settings-recovered-1536x864.png`：最终真实页面截图（全页高度 1063px）。
- `screenshots/superseded/`：已被最终 9 行版本替换的旧 4 行截图和异常裁切弹出层截图；不作为验收证据。
