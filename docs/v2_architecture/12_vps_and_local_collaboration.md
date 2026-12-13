# QuantPilot AI 2.0 — 可选 2c / 2.5 GB VPS 远程 Worker 与本地协同规范

> **文档角色**：QuantPilot AI 2.0 可选轻量云端协同（2 核 / 2.5 GB RAM VPS 远程 Worker）权威设计规范（严格对齐 [cross_review_log.md](./cross_review_log.md) 仲裁 1.3、2.2、6.3、7.1、7.3，以及 [02_system_architecture.md](./02_system_architecture.md) 与 [03_desktop_runtime_and_tech_selection.md](./03_desktop_runtime_and_tech_selection.md)）  
> **核心原则**：**100% 非强制插件 · 零双写 SQLite · 单向冻结包推送 + SHA-256 幂等拉取 · 7 态诚实心跳 · `systemd MemoryMax=1400M` · 超配硬返 `HTTP 422` · 实盘永久关闭**。

---

## 1. 战略定位与五条不可违背红线

QuantPilot AI 2.0 的**唯一产品主干是 100% 离线可用的本地优先桌面端**。绝大多数日常投研（多周期看图、721 标本地 Polars 扫描、多标的 OOS 回测、因子实验、`skfolio` 组合配置、6 表复式记账与本地 Ollama 研报）全部在用户本机完成，**无需任何服务器、无需登录云端账号、月度云成本为 `\$0`**。

只有当用户明确存在 **“合盖/离机后的 24/7 轻哨兵需求”**（例如定时收盘增量拉取 ≤100 只自选池、定时运行冻结策略信号扫描、发送 Webhook/邮件条件提醒、按日更新只读 `SHADOW_VIRTUAL` 影子盘或排队跑轻量单标/小组合回测）时，才可在 `/settings?section=remote-worker` 自愿绑定一台个人微型 VPS（典型配置 **2 vCPU / 2.5 GB RAM / 20–40 GB NVMe，约 `\$5–\$8`/月**）。

### 五条不可违背架构红线

1. **100% 非强制且默认静默（Phase 3 可选插件）**：未配置 VPS 时，系统处于默认态 `UNCONFIGURED`（顶栏与设置页仅温和显示 `仅本机运行`），**零弹窗推销、零云端账号绑定、零功能阉割**；即便已配置后 VPS 宕机或断网，桌面端核心研究与复盘 100% 不受影响。
2. **零双写 SQLite（Zero Dual-Write）**：桌面端 SQLite WAL 与 VPS 端 SQLite WAL **物理完全独立**。严禁任何形式的文件级双向同步（包括但不限于 Litestream 双向同步、rsync、Syncthing、iCloud/Dropbox 挂载同步 `.db`），从物理上根除离线编辑冲突与 WAL 损坏。
3. **单向不可变冻结包推送 + SHA-256 幂等结果拉取**：桌面端只推送内容寻址、不可变的 **`FrozenWorkerBundle`**（严禁推送可变策略草稿）；VPS 仅写自身隔离结果库，桌面端按 `(remote_job_id, idempotency_key)` 幂等拉取并在校验双重 SHA-256 后落库为只读归档记录（`source = REMOTE_VPS`）。
4. **去中间件极简栈 + 诚实过载拒收（HTTP 422）**：2c / 2.5 GB 节点严禁部署 Next.js、PostgreSQL、Redis、Celery、Kafka 与 **DuckDB**（与桌面端一致，已物理退役 `_duckdb.abi3.so`）；计算 Worker 受 `systemd MemoryMax=1400M` 硬墙保护，超出配额的重型任务（如 500–3,000 标多因子训练或大规模进化）在入口直接返回 **`HTTP 422 WORKLOAD_EXCEEDS_VPS_QUOTA`** 并引导回本机 16 GB+ 工作站执行。
5. **实盘物理锁死与隐私边界隔离**：VPS 与桌面端同样执行 `TRADING_LIVE_ENABLED=false` 与数据库级 `CHECK (live_execution_locked_off = 1)`；用户的私密手工交易账本（`MANUAL_IMPORTED`）、券商快照（`BROKER_READONLY`）、个人资金余额与 BYOK 私钥 **永不上传至 VPS**。

---

## 2. 协同架构拓扑与端到端交互时序

### 2.1 本地工作站 ↔ 可选 2c/2.5GB VPS 部署拓扑

```mermaid
flowchart TB
    subgraph Desktop["Local Desktop Workstation (Authoritative · 16GB+ RAM)"]
        DUI["Vite 6 SPA (Status Pill: 默认 仅本机运行)"]
        DKEY["OS safeStorage (Encrypted VPS Bearer Token)"]
        DAPI["Local FastAPI Sidecar (Bundle Builder & SHA-256 Verifier)"]
        DSQL[("Authoritative Local SQLite WAL (6-Table Ledger · remote_worker_jobs)")]
        DPQ[("Local Full-Universe Float64 Parquet")]
    end

    subgraph VPS["Optional 2c / 2.5GB RAM VPS (Ubuntu Minimal · Zero Middleware)"]
        CADDY["Caddy v2 (Auto TLS 1.3 · Port 443 Only · Bearer Auth)"]
        VAPI["Headless FastAPI Control Plane (1 Worker · systemd MemoryMax=320M)"]
        GATE["Admission Quota Gate (<=100 Symbols · Reject Heavy Jobs with HTTP 422)"]
        VWORK["Single-Concurrency Python Worker (systemd MemoryMax=1400M · Nice=10 · Polars <=2 Threads)"]
        VSQL[("Isolated VPS SQLite WAL (Queue & remote_worker_results · live_execution_locked_off=1)")]
        VPQ[("Scoped Watchlist Float64 Parquet (<=100 Symbols · Single-Symbol Partitioned)")]
        NOTIF["Optional Outbound Notifier (Webhook / SMTP · A09 6-Tuple Dedupe)"]
    end

    DUI --> DAPI
    DAPI <--> DKEY
    DAPI <--> DSQL
    DAPI <--> DPQ
    DAPI -.->|"HTTPS TLS 1.3 (Heartbeat · Push FrozenBundle · Pull Result)"| CADDY
    CADDY --> VAPI
    VAPI --> GATE
    GATE -->|"202 Accepted"| VSQL
    VWORK -->|"BEGIN IMMEDIATE Claim (concurrency=1)"| VSQL
    VWORK -->|"<=100-Symbol Chunked Polars Read"| VPQ
    VWORK -->|"Write Immutable Result + SHA-256"| VSQL
    VWORK -->|"FORMAL / RISK_STOP Only"| NOTIF
```

### 2.2 冻结包推送、配额校验与 SHA-256 幂等拉取时序

```mermaid
sequenceDiagram
    participant Desk as Desktop Sidecar (Authoritative Local SQLite WAL)
    participant Key as OS Keychain / safeStorage
    participant VPS as Optional 2c/2.5GB VPS (Caddy TLS + FastAPI + 1 Worker)

    Note over Desk,VPS: 铁律：严禁 SQLite 文件级同步；仅单向冻结包推送 + 幂等结果拉取
    Desk->>Key: 主进程内存态读取加密存储的 VPS Bearer Token (Renderer 不可见)
    Desk->>VPS: GET /worker/v1/heartbeat (每 30s 或用户手动刷新)
    VPS-->>Desk: {state, rss_mb, ram_total_mb, swap_used_mb, active_job_id, queue_depth, worker_version, server_utc}

    Desk->>Desk: 组装不可变 FrozenWorkerBundle 并计算 bundle_sha256，写入 local remote_worker_jobs
    Desk->>VPS: POST /worker/v1/bundles (Idempotency-Key + FrozenWorkerBundle JSON + bundle_sha256)
    Note right of VPS: 校验协议版本、bundle_sha256、标的数与内存配额
    alt 超出 2c/2.5GB 负载配额或内存吃紧
        VPS-->>Desk: 422 Unprocessable Entity {code: "WORKLOAD_EXCEEDS_VPS_QUOTA", suggested_target: "LOCAL_DESKTOP"}
    else 通过准入闸门
        VPS-->>Desk: 202 Accepted {remote_job_id, bundle_sha256, lease_expires_utc}
        VPS->>VPS: systemd MemoryMax=1400M 单 Worker 顺序执行 (Polars MAX_THREADS=2)
        VPS->>VPS: 计算 result_sha256 并持久化至 VPS SQLite WAL
    end

    Desk->>VPS: GET /worker/v1/jobs/{remote_job_id}/result (支持断线重试，完全幂等)
    VPS-->>Desk: 200 OK {remote_job_id, bundle_sha256, result_sha256, result_json, execution_audit}
    Desk->>Desk: 双重校验 bundle_sha256 匹配 & 重新计算 SHA256(result_json) == result_sha256
    Desk->>Desk: 验签通过 -> 写入本地 SQLite WAL 只读归档 (source="REMOTE_VPS"，不覆盖本地手工账本)
```

---

## 3. `FrozenWorkerBundle` 不可变协议与结果回拉契约

### 3.1 下行推送载荷：`FrozenWorkerBundle`（Desktop → VPS）

任何远程任务或定时哨兵在离开桌面端前必须先冻结为不可变内容寻址包，确保 VPS 执行的策略逻辑、指标版本与撮合参数与桌面端 **100% 同源**：

```json
{
  "schema_version": "qp.vps.bundle.v1",
  "bundle_id": "bnd_20261213_01J9XYZ",
  "idempotency_key": "idem_9e4c7a1f8b2d",
  "job_type": "SCHEDULED_SIGNAL_SCAN | SHADOW_DAILY_STEP | WATCHLIST_SYNC | LIGHT_BACKTEST",
  "created_at_utc": "2026-12-13T04:10:00Z",
  "strategy_snapshot": {
    "snapshot_id": "snap_a81c4f92d013",
    "spec_ir_hash": "sha256:...",
    "code_hash": "sha256:...",
    "params_hash": "sha256:...",
    "indicator_manifest_hash": "sha256:...",
    "execution_model_version": "2.0.0",
    "lifecycle_stage": "ACTIVE_CHAMPION | RESEARCH_OBSERVE",
    "compiled_ir_payload": { "...": "L1 dsl_ast 或已签名版本化 L2 原语引用" }
  },
  "workload_spec": {
    "universe_symbols": ["NVDA", "MSFT", "AVGO", "TSM", "VST"],
    "timeframe": "1d",
    "lookback_years": 3,
    "cost_profile": "MARKET_REALISTIC",
    "stress_multiplier": 1.0,
    "grid_combinations": 1,
    "schedule_cron_utc": "30 21 * * 1-5"
  },
  "data_compliance": {
    "allow_fred_ml_llm": false,
    "closed_bars_only": true,
    "live_execution_locked_off": true
  },
  "bundle_sha256": "sha256:canonical_json_digest_excluding_this_field"
}
```

- **强制防篡改约束**：VPS 收到推送后先重算 `canonical_json` 哈希，与 `bundle_sha256` 不一致立即拒收（`HTTP 400 BUNDLE_DIGEST_MISMATCH`）；相同 `idempotency_key` 重复提交直接返回原 `remote_job_id` 与当前状态，零重复排队。
- **策略状态一致性**：VPS 仅对 `ACTIVE_CHAMPION` 快照发射 `FORMAL` 通知；当桌面端触发 `StrategyMortalityEngine` 将某快照置为 `PAUSED_BY_GUARDIAN` / `RETIRED_OBITUARY` 时，桌面端推送轻量吊销指令 `POST /worker/v1/bundles/{snapshot_id}/revoke`，VPS 立即停止新 `FORMAL` 发射但保持活跃影子持仓的 `RISK_STOP` 保护。

### 3.2 上行回拉载荷：`RemoteJobResultEnvelope`（VPS → Desktop）

```json
{
  "schema_version": "qp.vps.result.v1",
  "remote_job_id": "rjob_20261213_0042",
  "bundle_id": "bnd_20261213_01J9XYZ",
  "bundle_sha256": "sha256:...",
  "worker_version": "2.0.0",
  "status": "SUCCEEDED | FAILED | CANCELLED | QUOTA_ABORTED",
  "completed_at_utc": "2026-12-13T21:31:12Z",
  "execution_audit": {
    "duration_ms": 1420,
    "peak_rss_mb": 368,
    "bars_snapshot_as_of_utc": "2026-12-13T21:00:00Z",
    "missing_symbols": [],
    "a09_emitted_keys": ["sha256:..."]
  },
  "result_json": { "...": "信号事件 / 影子盘前向成交 / 轻量回测报告" },
  "result_sha256": "sha256:canonical_json_digest_of_result_json"
}
```

- **桌面端验签与只读合并边界**：
  1. 桌面端先核对 `bundle_sha256` 等于本地 `remote_worker_jobs` 记录的原始哈希，再独立重算 `SHA256(canonical_json(result_json)) == result_sha256`；任一失配直接拒收并写入审计异常日志（`REMOTE_RESULT_TAMPER_OR_CORRUPT`）。
  2. 远程产生的信号事件沿用同一 A09 6 元组 `dedupe_key` 幂等落入本地事件表（`source = REMOTE_VPS`）；远程影子盘成交严格仅允许写入对应 `book_type = 'SHADOW_VIRTUAL'` 的只读远程流，**严禁接触或改写本地 `LOCAL_PAPER`、`MANUAL_IMPORTED`、`BROKER_READONLY` 账本或假设立论原文**。

---

## 4. 7 态诚实心跳与降级状态机

桌面端绝不用“前端缓存绿灯”欺骗用户。基于 `GET /worker/v1/heartbeat` 返回的真实服务端时间戳、RSS 与队列深度，顶栏与 `/settings?section=remote-worker` 严格渲染以下 **7 种真实状态**：

```mermaid
stateDiagram-v2
    [*] --> UNCONFIGURED: 默认启动态 (仅本机运行 · 零远端请求)

    UNCONFIGURED --> ONLINE_IDLE: 用户配置 VPS URL + Bearer Token 且心跳 <45s、内存 <75%
    UNCONFIGURED --> AUTH_EXPIRED: 凭据校验返回 401/403 或协议版本不兼容
    UNCONFIGURED --> OFFLINE_UNREACHABLE: TLS / TCP 握手失败

    ONLINE_IDLE --> ONLINE_BUSY: active_job_id != null 或 queue_depth > 0
    ONLINE_BUSY --> ONLINE_IDLE: 任务完成且内存回落至 <75%

    ONLINE_IDLE --> DEGRADED_MEMORY_PRESSURE: VPS 可用内存 <350 MB 或 Swap 持续抖动
    ONLINE_BUSY --> DEGRADED_MEMORY_PRESSURE: VPS 可用内存 <350 MB
    DEGRADED_MEMORY_PRESSURE --> ONLINE_IDLE: 内存恢复 >=500 MB 且无积压

    ONLINE_IDLE --> STALE_HEARTBEAT: 连续 >60s 未收到有效心跳
    ONLINE_BUSY --> STALE_HEARTBEAT: 连续 >60s 未收到有效心跳
    STALE_HEARTBEAT --> OFFLINE_UNREACHABLE: 连续 3 次探测连接失败
    STALE_HEARTBEAT --> ONLINE_IDLE: 心跳恢复

    OFFLINE_UNREACHABLE --> ONLINE_IDLE: 网络与 VPS 恢复连通
    ONLINE_IDLE --> AUTH_EXPIRED: Token 过期 / 吊销 / 协议主版本不兼容
    AUTH_EXPIRED --> ONLINE_IDLE: 用户重新签发并验证 Token
    AUTH_EXPIRED --> UNCONFIGURED: 用户解除绑定回归纯本机模式
    OFFLINE_UNREACHABLE --> UNCONFIGURED: 用户解除绑定回归纯本机模式
```

| 状态枚举 | 界面胶囊文案与语义色 | 精确触发阈值 | 桌面端与派发行为 |
| :--- | :--- | :--- | :--- |
| **`UNCONFIGURED`** *(默认)* | `仅本机运行`（中性灰，不喧宾夺主） | 未保存 VPS 绑定配置 | 零外发探测；所有能力 100% 本机运行 |
| **`ONLINE_IDLE`** | `远端就绪 · RSS 360/2560 MB`（正常绿） | 最近心跳 `< 45s`，RSS `< 75%`，空闲 | 允许定时哨兵与轻量冻结包推送 |
| **`ONLINE_BUSY`** | `远端执行中 · 队列 k`（强调蓝 `#0071E3`） | 存在活跃 `active_job_id` 或 `queue_depth > 0` | 展示实时任务 ID 与实际 RSS；新任务进入单并发队列 |
| **`DEGRADED_MEMORY_PRESSURE`** | `远端内存紧张 · 已暂缓重任务`（琥珀黄） | 节点可用内存 `< 350 MB` 或 Swap 抖动 | 仅维持轻量行情提醒；暂缓派发新回测，建议改在本机运行 |
| **`STALE_HEARTBEAT`** | `远端心跳超时 · X 分钟前`（琥珀黄） | 超过 `60s` 未收到有效响应 | 不显示绿灯；提示网络波动，本地研究不受影响 |
| **`OFFLINE_UNREACHABLE`** | `远端离线 · 本机正常`（低饱和灰） | 连续 3 次 TLS/TCP 连接失败 | 本地全功能无缝运行；恢复连通后自动触发未拉取结果补拉 |
| **`AUTH_EXPIRED`** | `远端凭据失效 · 需重新认证`（警示红） | 返回 `HTTP 401/403` 或 `PROTOCOL_VERSION_MISMATCH` | 停止推送；引导用户至设置页重新签发 Token 或解绑 |

---

## 5. 2 核 / 2.5 GB RAM VPS 精确内存预算、去中间件部署与诚实上限

### 5.1 去中间件极简栈与精确内存预算（`2.5 GB = 2,560 MB`）

> **硬性部署铁律**：2c / 2.5 GB 节点**严禁**部署 Next.js、PostgreSQL、Redis、Celery、Kafka、Grafana 或 **DuckDB**。与桌面端共享同一份瘦身 Python 后端引擎（`SQLite WAL + 单标分区 Float64 Parquet + Polars 2.2`），彻底避免 DuckDB + Polars `708.5 MB` 双池 OOM 陷阱。

| 内存占用项（总物理 RAM `2,560 MB`） | 预算区间 | 硬保护参数与工程约束 |
| :--- | :---: | :--- |
| Linux 内核 + systemd + SSH + **Caddy v2** | `~260–280 MB` | 最小化 Ubuntu Server，仅开放 443（HTTPS）与受限 SSH，禁用无用守护进程 |
| **FastAPI 控制面（1 Uvicorn Worker）** | `~160–180 MB` | `systemd MemoryMax=320M`；绝不预加载 `polars`/`lightgbm`/`skfolio`，仅负责心跳、准入校验与 SQLite 入队 |
| **Python 计算 Worker（严格 `concurrency=1`）** | **`~350–950 MB`** | **`systemd MemoryMax=1400M`、`MemoryHigh=1150M`、`Nice=10`**；强制 **`POLARS_MAX_THREADS=2`**、扫描分块 **`<=100` 标/批**；0 DuckDB |
| Linux Page Cache + 突发安全余量 | `~1,150–1,750 MB` | 保障 Parquet 读取热缓存 + **`2 GB` NVMe Swap（`vm.swappiness=10`）** 安全垫防瞬时 OOM Killer |

### 5.2 2c / 2.5 GB VPS 诚实能力边界与 `HTTP 422` 硬门控表

| 工作负载类型 | 2c / 2.5 GB 胜任判定 | 推算耗时与峰值 RSS | API 准入闸门策略 |
| :--- | :---: | :---: | :--- |
| 24/7 定时行情增量拉取与 Parquet 提交（`<= 100` 标的） | **完全胜任** | `5–15 s/轮` · RSS `~280–340 MB` | **允许（默认）** |
| 定时策略信号扫描 + A09 幂等 Webhook/邮件推送（`<= 100` 标的） | **完全胜任** | `< 1.5 s/轮` · RSS `~320–400 MB` | **允许（默认）** |
| `SHADOW_VIRTUAL` 影子盘每日收盘步进与风控巡检 | **完全胜任** | `< 2 s/轮` · RSS `~340–390 MB` | **允许（默认）** |
| 离机单标/小组合回测（`<= 50` 标的、`<= 5` 年）或小网格（`<= 40` 组） | **可胜任（单并发排队）** | `10–90 s` · RSS `~550–920 MB` | **允许（排队串行执行）** |
| 500–3,000 标全市场多因子截面 / LightGBM 重训 / 大进化寻优（`> 100` 试次） | **明确不胜任（高 OOM 风险）** | 峰值 RSS 易破 `1.8–3.5 GB` | **硬返 `HTTP 422 WORKLOAD_EXCEEDS_VPS_QUOTA`**，明确引导至本机 16 GB+ 桌面工作站运行 |

### 5.3 生产级 `systemd` 与 `Caddyfile` 最小部署范本

以下为去中间件参考配置（所有域名与密钥均为占位符，实际凭据仅存于 VPS 受限环境文件 `chmod 600`）：

```ini
# /etc/systemd/system/quantpilot-vps-api.service
[Unit]
Description=QuantPilot AI 2.0 Optional VPS Control Plane (No Live Trading)
After=network-online.target

[Service]
Type=simple
User=quantpilot
WorkingDirectory=/opt/quantpilot-vps
EnvironmentFile=/etc/quantpilot-vps/env
Environment="RUNTIME_MODE=vps_worker"
Environment="TRADING_LIVE_ENABLED=false"
Environment="POLARS_MAX_THREADS=1"
ExecStart=/opt/quantpilot-vps/.venv/bin/uvicorn backend.vps_worker.api:app --host 127.0.0.1 --port 18421 --workers 1
MemoryHigh=260M
MemoryMax=320M
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
```

```ini
# /etc/systemd/system/quantpilot-vps-worker.service
[Unit]
Description=QuantPilot AI 2.0 Optional Single-Concurrency VPS Worker
After=quantpilot-vps-api.service

[Service]
Type=simple
User=quantpilot
WorkingDirectory=/opt/quantpilot-vps
EnvironmentFile=/etc/quantpilot-vps/env
Environment="RUNTIME_MODE=vps_worker"
Environment="TRADING_LIVE_ENABLED=false"
Environment="POLARS_MAX_THREADS=2"
ExecStart=/opt/quantpilot-vps/.venv/bin/python -m backend.vps_worker.worker --concurrency 1 --chunk-size 100
Nice=10
CPUQuota=150%
MemoryHigh=1150M
MemoryMax=1400M
OOMPolicy=kill
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```caddyfile
# /etc/caddy/Caddyfile
<vps.example.com> {
    encode zstd gzip
    reverse_proxy 127.0.0.1:18421 {
        header_up X-Forwarded-Proto {scheme}
    }
    header {
        Strict-Transport-Security "max-age=31536000; includeSubDomains"
        X-Content-Type-Options "nosniff"
    }
}
```

---

## 6. 安全边界、数据合规与公网静态展示站解耦

1. **传输与凭据安全**：仅允许 HTTPS（TLS 1.3，Caddy 自动续签证书）；桌面端 Bearer Token 由 Electron `safeStorage` fail-closed 加密存储，Renderer 沙箱不可读回明文；Token 签发支持独立轮换与单点吊销，且遵循最小权限（无实盘权限、无修改本地数据库权限）。
2. **数据条款与隐私合规联动**：
   - VPS 同样强制运行 5 核心 US-First 数据源准入规则与 `ai_training_allowed=0`（FRED 拦截）守卫；`data.binance.vision`（CC BY-NC-SA 4.0）仅限个人非商业研究自托管使用；
   - VPS 严禁运行 `OllamaLoopbackGuard`（因其运行模式为 `vps_worker` 而非 `local_research`，所有环回/RFC1918/云元数据 `169.254.169.254` 出站探测 100% 拒绝）；
   - 用户的真实持仓明细、手工导入 CSV 与个人资金余额严禁作为 `FrozenWorkerBundle` 字段发往 VPS。
3. **与公网只读展示站（Showcase）的彻底物理边界**：
   - 若项目或个人希望对外展示脱敏研究样例，采用 **纯静态 `vite build` + 脱敏预计算只读 JSON** 部署至 Cloudflare Pages（`\$0`/月、零服务端计算、零边缘 JS 量化引擎）；
   - 公网 Showcase 站与个人可选 2c/2.5GB VPS Worker **彼此零网络连通、零共享存储、零代码耦合**。

---

## 7. 2c / 2.5 GB VPS 上线与压测验收门禁（Phase 3 DoD）

在将可选 VPS 插件标记为 Phase 3 可交付前，必须在严格限制 `--cpus=2 --memory=2560m --memory-swap=4608m` 的容器或实机节点上通过以下 5 项硬核验收：

1. **内存硬墙与零 OOM 压测**：连续 24 小时执行 100 标定时同步 + 规则扫描 + 影子盘步进 + 连续 10 轮 50 标×5 年小回测，断言 Worker 峰值 RSS **`<= 1,100 MB`**（稳居 `MemoryMax=1400M` 下方）、0 次 OOM Killer、SQLite WAL 文件在定期 `wal_checkpoint(TRUNCATE)` 后保持 `< 50 MB`。
2. **超配 `HTTP 422` 诚实拒收测试**：提交 500 标多因子任务、LightGBM 重训任务与 `> 40` 组大网格寻优，断言 **100% 在入队前返回 `HTTP 422 WORKLOAD_EXCEEDS_VPS_QUOTA`** 且 0 任务进入 Worker。
3. **SHA-256 防篡改与幂等测试**：刻意篡改 1 字节 `bundle_sha256` 断言 VPS 返 `400`；刻意篡改 1 字节 `result_json` 断言桌面端 100% 拒收；重复提交同一 `Idempotency-Key` 10 次断言仅执行 1 次；重复拉取同一结果 10 次断言本地零重复行。
4. **7 态心跳与断网零阻塞测试**：依次模拟未配置、正常空闲、运行中、内存低于 350 MB、65 秒超时、断网与 401 失效，断言顶栏状态胶囊 100% 精准映射 7 种状态，且在断网/宕机下桌面端看图、扫描、回测、复盘 0 报错 0 卡顿。
5. **实盘硬锁与账本隔离验证**：对 VPS SQLite 与桌面 SQLite 运行 `scripts/verify_ledger_independent.py`（v2），断言两端 `live_execution_locked_off == 1`、远程结果 0 污染本地 `MANUAL_IMPORTED`/`LOCAL_PAPER` 账本。
