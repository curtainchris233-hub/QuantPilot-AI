# QuantPilot AI 2.0 — 桌面端运行时架构、打包瘦身与关键技术选型规范

> **文档角色**：QuantPilot AI 2.0 桌面端运行时与本地工程选型权威规范（已完整吸收 [cross_review_log.md](./cross_review_log.md) Round 2 仲裁 1.1、1.2、1.4、2.2、2.3、3.1、4.1–4.4、6.3、8.4，并与 [02_system_architecture.md](./02_system_architecture.md) 保持 100% 一致）  
> **实测硬件基线**：Apple Mac mini M4（10 核 ARM64，16 GB RAM，macOS 26.2），Python 3.12.13（`polars 2.2.0`、`pyarrow 26.0.1`、`pandas 3.1.2`、`skfolio 1.15.10`、`fastapi 0.165.2`、`uvicorn 0.55.0`），Electron `35.7.5` / `electron-builder 26.0.12`  
> **核心裁决（Option B 锁定）**：保留已深度加固的 **Electron 35** 安全壳（`desktop/main/`）+ 彻底迁移前端自 Next.js 15 Standalone 至 **Vite 6 + React 19 + TanStack Router** 纯桌面 SPA（`app://quantpilot.local`）+ 瘦身并物理退役 DuckDB 的 **Python Sidecar（`quantpilot-local-api` + `--job-worker` 独立子进程）** + **SQLite WAL + 单标分区 Float64 `RAW` Parquet + Polars 2.2 / PyArrow 26** + 唯一 **`TradingView Lightweight Charts v5`** 图表引擎。

---

## 1. 现状实测基线与五大结构性瓶颈（v4.6.0 实机审计）

通过对仓库 `desktop/`、`frontend/`、`backend/quantpilot_local.spec`、`backend/storage/local_market_store.py`、`backend/jobs/runner.py` 及本地冻结打包产物的直接实测，得到以下不可争议的工程基线：

| 观测维度 | 1.x 基线实测值（v4.6.0 / M4） | 精确构成拆解 |
| :--- | :--- | :--- |
| **安装包体积** | DMG `350–352 MB` / ZIP `345–355 MB` | 未签名 `INTERNAL_TEST_BUILD`（`desktop/release/`） |
| **解包 `.app` 体积** | **`1,020 MB`（`1.02 GB`）** | `python-sidecar` **`605 MB` (59.5%)** + `Electron Frameworks` `244 MB` (24.0%) + `next-standalone` **`154 MB` (15.1%)** + `LICENSES.chromium.html` `12 MB` + `app.asar` `88 KB` |
| **冷启动耗时** | `2.45–3.09 s` | Python Sidecar 串行等 `/healthz` 占 **`2.38–3.00 s` (97%)** + Next.js Standalone `0.07 s` |
| **空闲常驻内存（RSS）** | **`~750–850 MB`** | Python Sidecar `~350 MB` + Next.js Node 进程 **`~245 MB`** + Electron 主/渲染进程 `~160–250 MB` |
| **全池扫描耗时** | **`374–414 s`**（721 标的） | 96%+ 耗时源于扫描热路径隐式在线 HTTP 请求与逐标 Pandas 计算 |

### 实测暴露的五大核心痛点

1. **Next.js 15 Standalone 在桌面端零 SSR 收益、纯负资产**：全仓 `321` 个 TS/TSX 文件含 `188` 个 `"use client"`、**`0` 个 `"use server"`**，全部 13 页 100% 客户端渲染；桌面模式下唯一运行时职责仅为 `frontend/src/app/api/qp/[...path]/route.ts`（742L）本地反代。却为此白付 **`~245 MB` RAM**、**`154 MB`（`4,030` 文件）**、第二套 `ELECTRON_RUN_AS_NODE=1` 进程与端口、脆弱的 `electron-builder.yml` `node_modules` 二次复制 hack、Linux CI `React #418` 水合 Bug，且实测已将 **`playwright` (`12.7M`)、`esbuild` (`22M`)、`typescript` (`9.1M`)、`@img` (`18M`，0 处 `next/image`)、`@mastra` (`14M`)、`drizzle` (`7.8M`)** 泄露进桌面安装包。
2. **Python Sidecar 依赖冗余与闲置二进制膨胀（`605 MB`，`5,110` 文件）**：`_internal/` 中打包了本地研究路径 **0 调用** 的 `botocore/boto3` (`19–25M`)、`plotly` (`12.67M`)、`PIL` (`10.08M`)、`psycopg2` (`8.70M`)、`ta`、`opentelemetry`，以及全仓仅在 2 个文件跑简单 `read_parquet(?)` 的 **`_duckdb.abi3.so` (`48.34M`)**；且启动同步加载重型科学库与 70 表反射导致近 3 秒白屏。
3. **高价值 Electron 35 安全壳不应被轻率丢弃**：现有 `desktop/`（`4,099 LOC`）已完成单实例锁、`safeStorage` fail-closed、`sandbox + contextIsolation`、白名单 IPC、多屏拔插恢复（`recoverVisibleWindowBounds`）、副窗 `backgroundThrottling: false` 与零孤儿进程组关闭。
4. **进程内线程池触发 GIL 抢占**：`backend/jobs/runner.py` 现用 `ThreadPoolExecutor(max_workers=2)` 与 FastAPI 共享单 Python 进程，重型回测/网格寻优直接导致图表与报价接口尾延迟抖动，且无法在超时后强杀用户沙箱死循环。
5. **多窗口上下文断层**：`window-state.json` 仅存主窗坐标，副图表窗坐标、叠加指标与跨窗回放锁未持久化亦未同步。

---

## 2. 三大桌面运行时方案定量对比（Option A vs B vs C）

| 评估维度 | 1.x 基线（v4.6.0） | Option A：保留并裁剪 Next.js | **Option B（2.0 锁定）：Electron 35 + Vite 6 SPA + 瘦身无 DuckDB Sidecar** | Option C：Tauri v2（Rust + OS WebView）全重写 |
| :--- | :---: | :---: | :---: | :---: |
| **前端运行时进程** | 独立 Node SSR | 独立 Node SSR | **0 独立服务进程**（`app://quantpilot.local` 零拷贝静态资源） | 0 独立服务进程 |
| **安装包体积（DMG / arm64）** | `352 MB` | `~290–310 MB` | **`~215–245 MB`**（去 Next `-48M` + 去 DuckDB `-16M` + 瘦身 Sidecar `-35~45M`） | `~145–175 MB`（Python Sidecar 仍占主体） |
| **解包 `.app` 体积** | `1,020 MB` | `~820 MB` | **`~680–750 MB`**（去 Next `148M` + 去 DuckDB/plotly/PIL/botocore/psycopg2/云包 `~115–130M`） | `~450–510 MB` |
| **空闲常驻 RAM（主窗）** | `~750–850 MB` | `~680–760 MB` | **`~420–500 MB`**（直降 **`>=250–350 MB`**） | `~280–360 MB` |
| **感知首帧 / 数据就绪（M4）** | `2.45–3.09 s` 白屏 | `1.5–1.9 s` | **感知首帧 `< 0.4 s` · Sidecar 就绪 `1.1–1.5 s`** | 首帧 `< 0.3 s` · Sidecar 就绪 `0.9–1.3 s` |
| **多屏图表与 Liquid Glass 一致性** | 高（三端 Chromium） | 高 | **极高**（Chromium 134 三端统一、`backgroundThrottling: false`、延续 Playwright 视觉基线） | **中偏低**（三端 WebView 在 `backdrop-filter` 与字距分裂；`WKWebView` 对副屏窗节流 `rAF` 且锁 60Hz） |
| **4,099 LOC 安全壳复用率** | 100% | 100% | **`~90%` 直接复用** | `0%`（需用 Rust 重写全部 IPC/Keychain/多窗/测试） |
| **迁移工期与工程风险** | 债务堆积 | 3–5 天（治标不治本） | **12–16 人日（低–中风险，每步可独立验真）** | **35–55 人日（高风险 + 三语言栈 + PyInstaller 嵌套公证坑）** |

> **架构期权原则**：Option B 通过将前端彻底剥离为与宿主无关的纯 Vite 6 SPA（`~4–6 MB`），吃掉了 80% 的真实内存与体积红利，仅付 25% 成本，同时为未来 v2.5+ 若确需尝试 Tauri v2 保留了 **0 前端返工** 的单向演进期权。

---

## 3. 前端运行时迁徙（Next.js 15 → Vite 6 + React 19 + TanStack Router）与图表引擎选型

### 3.1 严格三步迁徙方案（总工期约 6–8 人日）

1. **Step 1：物理清理死代码与云端依赖（前置减负）**：删除 35 个 BFS 证明 0 可达的死文件（`11,312 LOC`）、3 个客户端闪屏跳转页、8 个云端 SaaS npm 依赖（`better-auth`/`drizzle-orm`/`postgres`/`@upstash/*`/`@aws-sdk/client-s3`/`@mastra/core`/`resend`）以及 `frontend/src/{db,mastra,app/api/{auth,cron,mastra}}` 和 `frontend/cloudflare-*.mjs`。
2. **Step 2：薄适配层无痛切换路由与懒加载**：
   - `67` 处 `next/link` + `24` 处 `next/navigation` → AST codemod 映射至统一薄适配层 `@/lib/router`（底层驱动 `@tanstack/react-router`，强类型 Search Params 原生支持 `/stock/NVDA?interval=4h&replay=...`）；
   - `16` 处 `next/dynamic` → 10 行 `React.lazy + Suspense` 封装；
   - `13` 页业务路由收敛为 **`6+1` 规范路由表**（`/`、`/market`、`/stock/:symbol`、`/strategy`、`/opportunities`、`/portfolio`、`/settings`），并由 TanStack Router 统一承接 5 组历史别名无损重定向（零闪屏）；
   - 环境变量统一封装至 `@/lib/env.ts`（`import.meta.env.VITE_*`）。
3. **Step 3：注册特权静态协议 `app://quantpilot.local`**：
   - 使用 Electron `protocol.registerSchemesAsPrivileged([{ scheme: 'app', privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true } }])` 直接从打包静态目录零拷贝投递 Vite `dist/`（`~4–6 MB`、`~40` 文件），未命中静态路径自动 fallback 至 `index.html`；
   - 在 `onHeadersReceived` 注入严格 CSP（仅放行 `connect-src 'self' http://127.0.0.1:<pythonPort>` 及用户显式授权的 BYOK/VPS 域名）；
   - 彻底删除 `frontend/src/app/api/qp/[...path]/route.ts` 与 `desktop/scripts/stage_next_standalone.mjs`，在 FastAPI 侧直接提供轻量 `GET /api/local/session`。

### 3.2 唯一图表引擎与组件库选型裁决

- **强制升级 `TradingView Lightweight Charts v5`（`QuantChartEngine`）**：Apache-2.0（~40 KB gzipped），原生支持 Multi-Pane 多副图与 Canvas 2D `ISeriesPrimitive`/`IPanePrimitive`，彻底消除 1.x 切图层整图 `chart.remove()` 闪烁与字符串十字线匹配缺陷。物理删除 `ChanlunChart.tsx`（2,044L）与 `CandlestickChart.tsx`（1,014L），承接 7 类逻辑坐标持久化画线（存 SQLite `chart_drawings`）、PO3/SMC/AVWAP/Volume Profile/可选缠论及双向拖拽 Entry/SL/TP 计划线。
- **一票否决 ECharts；Phase 2 彻底退役 `recharts`**：全仓仅 12 个活跃文件使用 `recharts`，其中净值/回撤/因子 IC 时序曲线迁入 `QuantChartEngine (LWC v5)`，极简柱状/热力/占比图迁至 `<200 LOC` 零依赖 React SVG 原语（100% 消费 `globals.css` `--qp-chart-1..6` 深浅令牌）。
- **指标计算边界**：后端 `quant_core/indicators.py` 为一切评级/扫描/策略信号/回测唯一权威；前端 `frontend/src/lib/indicators.ts` 保留为受跨语言 `< 1e-10` 黄金测试锁死的离线镜像，专供断网浏览、回放 `<4ms` 截断重算与交互叠加预览。

---

## 4. 瘦身 Python Sidecar 打包、冷启加速与零孤儿保障

### 4.1 PyInstaller `one-dir` 精确依赖裁决（Round 2 仲裁终版）

保留 **PyInstaller `one-dir`**（拒绝 `--onefile` 每次冷启解压 `>300 MB` 增 3–6s 延迟与杀软拦截；拒绝 Nuitka 对 `pyarrow`/`polars` 长耗时脆编译）。

基于对冻结 ARM64 Sidecar `_internal/`（`605 MB`）与 `backend/.venv` 的实测核验，`backend/quantpilot_local.spec` 实施如下精准手术：

| 类别 | 包 / 二进制 | 实测未压缩体积 | 2.0 裁决 | 精确工程依据 |
| :--- | :--- | :---: | :---: | :--- |
| **物理退役** | **`_duckdb.abi3.so`** | **`48.34 MB`** | **EXCLUDE（彻底移除）** | 全仓仅 2 文件简单 `read_parquet`；Polars 单标打平、全扫快 3.2×，且物理根除 `708.5 MB` 双池 OOM 陷阱 |
| **物理排除** | `botocore` / `boto3` / `s3transfer` | `19.22–25 MB` | **EXCLUDE** | 仅云端 R2 使用，本地研究路径 0 调用 |
| **物理排除** | **`plotly`** | **`12.67 MB`** | **EXCLUDE** | 仅被 `skfolio` `.plot_*()` 传递引入，全仓 0 调用（净减重关键项） |
| **物理排除** | `PIL` / `Pillow` | `10.08 MB` | **EXCLUDE** | 本地桌面后端 0 业务调用 |
| **物理排除** | `psycopg2` | `8.70 MB` | **EXCLUDE** | 本地研究纯 SQLite WAL，无需 PG 驱动 |
| **物理排除** | `ta`、`opentelemetry`、`scs`、`osqp` | `~6–12 MB` | **EXCLUDE / 删死项** | `ta` 被 `quant_core` 替代；`opentelemetry` 桌面无用；`scs`/`osqp` 根本未安装 |
| **物理移除** | `backend/{sync,sentinel,onchain,adapters}` | `~4–6 MB` | **移除收集** | 剥离云端/链上/遗留适配器，不打包进本地桌面研究引擎 |
| **强制保留（纠偏）** | **`lxml`** | **`9.07 MB`** | **KEEP（严禁排除！）** | **Round 2 实测纠偏：`yfinance 1.8.0` 硬依赖 `lxml>=4.9.0`**，误删将致离线/兜底行情直接 `ImportError` |
| **强制保留（核心）** | **`skfolio 1.15.10 + cvxpy-base + clarabel`** | **`5.08 MB`** | **KEEP（唯一优化器）** | 已在冻结 `.dmg` 实机验真，原生覆盖 HRP/HERC/NCO/Min-CVaR/Ledoit-Wolf，比 `Riskfolio-Lib` 轻 12–20 倍 |
| **强制保留（核心）** | `polars 2.2` + `pyarrow 26` + `numpy/scipy/sklearn/lightgbm/exchange_calendars/cryptography/curl_cffi` | `~335 MB` | **KEEP** | 500 标 `68.7 ms` 扫描、精确 Wilder 平滑、交易日历与安全加密的核心底座 |

- **体积实算收口**：`python-sidecar` 未压缩体积由 `605 MB` 降至 **`~475–490 MB`**（净减重 `~115–130 MB`），叠加 Next.js 剥离（`-148 MB`）与资源精简，解包 `.app` 由 `1.02 GB` 降至 **`~680–750 MB`**，ARM64 `.dmg` 由 `352 MB` 降至 **`~215–245 MB`**。

### 4.2 冷启动加速至感知首帧 `< 0.4s` / 数据就绪 `1.1–1.5s`

1. **Electron 异步首帧**：主进程立即创建窗口并从 `app://quantpilot.local` 渲染 Vite 静态壳与骨架屏（`<200 ms` 见界面），后台并行拉起 Python Sidecar，通过 IPC 广播 `sidecar:ready` 无缝点亮实时数据，彻底消灭 3 秒白屏等待。
2. **Python 惰性导入（Lazy Import）**：将 `polars`、`skfolio`、`cvxpy`、`lightgbm`、`sklearn`、`scipy` 从 FastAPI 模块顶层移入函数级按需导入。
3. **Alembic / `PRAGMA user_version` 启动快路径**：版本号匹配时跳过全表反射与列检查循环，直省 `~400–700 ms`。

### 4.3 双向死活绑定与“绝对零孤儿进程”机制

- **父控子（Electron 侧）**：POSIX（macOS/Linux）采用独立进程组，退出先调 `/api/internal/shutdown`（取消活跃任务 + `PRAGMA wal_checkpoint(TRUNCATE)`），再对 `-pid` 发 `SIGTERM`（宽限 4s）→ 超时 `SIGKILL`；Windows 将 Sidecar 及其 `--job-worker` 全部加入同一 **Windows Job Object（`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`）**。
- **子监父（Python Watchdog）**：启动传入 `--parent-pid <electron_pid>` 并绑定只读匿名 `stdin` pipe；守护线程每 `1.5s` 监测 `os.getppid()` 或等待 `stdin` EOF——即便 Electron 遭 `kill -9` 强杀，`stdin` 瞬间 EOF 触发 Python 2 秒内自清理退出（0 孤儿）。
- **Supervisor 自愈**：运行期异常退出执行指数退避重启（上限 3 次 / 60s），自动标记中断任务为 `INTERRUPTED_BY_RESTART` 并推送诚实恢复提示；超限进入降级态并提供一键诊断包导出。

---

## 5. 通信协议、无感认证与安全边界

```mermaid
sequenceDiagram
    participant UI as Renderer Sandbox (app://quantpilot.local)
    participant Pre as Preload Bridge (Allowlisted 10-12 IPC)
    participant Main as Electron Main Process (safeStorage & Header Injector)
    participant API as FastAPI Sidecar (127.0.0.1:ephemeral)
    participant Ollama as Optional Local Ollama (127.0.0.1:11434)

    Note over UI,API: 通道 1：OS 能力走白名单 IPC；通道 2：量化业务与 SSE 直连 Loopback HTTP/1.1
    UI->>Pre: invoke("desktop:openFileDialog" / "workspace:save")
    Pre->>Main: 校验 senderFrame.url == app://quantpilot.local + Schema
    Main-->>UI: 返回原生结果 (绝不传明文 Token/密钥)

    UI->>Main: fetch("http://127.0.0.1:{port}/api/...") / EventSource
    Note right of Main: webRequest.onBeforeSendHeaders 无感注入 X-QuantPilot-Local-Token
    Main->>API: Loopback HTTP/1.1 + Token + Origin 校验 (hmac.compare_digest)
    API-->>UI: 量化 JSON / SSE 实时流 (Renderer 沙箱全程零接触原始 Token)

    Note over API,Ollama: 本地 LLM 推理受 OllamaLoopbackGuard 6 条 SSRF 红线保护
    API->>Ollama: 仅 RUNTIME_MODE=local_research · 字面 127.0.0.1:11434 · 禁重定向 · 路径与 /api/tags 指纹校验
    Ollama-->>API: 100% 零出境推理结果 (顶栏亮绿色 本地 Ollama 徽章)
```

- **凭据安全**：所有可选外部凭据（BYOK 行情/LLM 密钥、可选 VPS Bearer Token）经 OS `safeStorage`（macOS Keychain / Windows DPAPI / Linux Secret Service）fail-closed 加密存盘，Renderer 永不可明文读回。
- **云端 LLM 隐私出境守卫（`PrivacyEgressScrubber`）**：外发云端 LLM 前在后端中间件硬剥离持仓股数、成本、余额、账户号、手工 CSV 原行、密钥及本机用户主目录路径，并保留最近 10 次脱敏请求审计环。

---

## 6. 非阻塞双通道本地任务队列与 GIL 隔离

为彻底解决 1.x `374s` 扫描阻塞与重型回测抢占 GIL 两大瓶颈，2.0 实施 **Sync / Scan 物理拆解 + 双通道混合执行器**：

```mermaid
flowchart TB
    UI["Vite 6 SPA 渲染层"] -->|"POST /api/screener/scan (100% 本地 Parquet)"| API["FastAPI 控制面 (Uvicorn AsyncIO)"]
    UI -->|"POST /api/jobs (Idempotency-Key)"| API
    API -->|"SSE /api/jobs/{id}/events"| UI
    API -->|"BEGIN IMMEDIATE 入队"| DB[("SQLite WAL: local_research_jobs")]
    API -->|"任务路由"| DISP["JobDispatcher (有界背压)"]
    DISP -->|"快速 I/O 与释放 GIL 的 Polars 扫描 (<=100 标分块)"| TP["Bounded ThreadPool (max=2)"]
    DISP -->|"重回测 / 参数网格 / LightGBM / 唯一 Python 沙箱"| PP["独立子进程: quantpilot-local-api --job-worker (os.nice(10))"]
    TP -->|"Zero-Copy Read"| PQ[("Single-Symbol Float64 RAW Parquet")]
    PP -->|"只读不可变快照 (SnapshotManifest)"| PQ
    PP -->|"CAS 状态推进与心跳"| DB
    DISP -.->|"取消宽限 3s 超时 -> SIGKILL 强杀 (result_json=NULL)"| PP
```

1. **Sync 与 Scan 严格解耦**：`POST /api/screener/scan` 与 `POST /api/engine/strategies/batch-scan` 严禁在热路径发外网 HTTP，100% 读取本地 Parquet 并返回每标 `snapshot_as_of_utc` 与缺失披露（721 标端到端 **`<= 2–5 s`**，硬上限 `<= 15 s`）；行情同步作为独立异步 Sync 任务按源令牌桶限速与 `N=5` 天重叠窗增量执行。
2. **进程级 CPU / GIL 隔离**：重型计算通过复用冻结二进制自调用机制（`quantpilot-local-api --job-worker`）在独立子进程以低优先级（POSIX `os.nice(10)` / Windows `BELOW_NORMAL_PRIORITY_CLASS`）执行，确保并发 2 个重型任务时单标图表 `/api/market/bars/{symbol}` p99 **`<= 30 ms`**。
3. **有界并发、CAS 取消与崩溃恢复**：默认 `CPU Worker = min(2, max(1, cpu_count // 4))`；取消先发协作信号，3 秒未响应直接 `SIGKILL` 并回写 `CANCELLED (result_json = NULL)`；重启自动将遗留 `RUNNING/QUEUED` 标为 `FAILED (INTERRUPTED_BY_RESTART)` 并支持按原 `frozen_input_sha256` 一键重跑。

---

## 7. 本地存储引擎实测选型与双层架构（DuckDB 退役论证）

### 7.1 Mac mini M4 实机基准测试（20 标真实 1h 数据 + 500 标×5 年 63 万行 zstd Parquet）

测试条件：隔离进程使用 `resource.getrusage(RUSAGE_SELF).ru_maxrss` 精确采样独立峰值 RSS；全市场扫描含 `SMA20`、`SMA50`、20 日波动率、`ATR14`、`RSI14`（满 50 bar 预热）与截面动量百分位排序。

| 引擎 / 方案 | 冷导入 | 导入后 RSS | 单标下推 (`AAPL 1h`) | 500 标单标下推 | **500 标×5 年全扫+指标 (`630k` 行, 500 文件)** | **独立进程峰值 RSS** | Sidecar 磁盘占用 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| DuckDB 2.0.1（SQL 下推） | `78.1 ms` | `35.0 MB` | `0.593 ms` | `0.691 ms` | `217.31 ms` (p95 `222.2`) | `262.3 MB` | `48.34 MB` |
| **Polars 2.2.0（Lazy `scan_parquet` + 原生 Wilder EWM）** | `143.3 ms` | `54.8 MB` | **`0.620 ms`** | **`0.625 ms`** | **`68.69 ms`** (p95 `87.7`) | `511.9 MB` *(全扫)* / **`<=320 MB` *(100 标分块)*** | `142.01 MB` |
| Polars 2.2.0（`engine="streaming"`） | `73.8 ms` | `54.6 MB` | `0.640 ms` | `0.660 ms` | **`70.02 ms`** (p95 `75.1`) | `513.1 MB` | `142.01 MB` |
| Pandas 3.1.2 + PyArrow（逐文件） | `275.7 ms` | `95.2 MB` | `0.763 ms` | `0.767 ms` | `753.27 ms` (p95 `794.8`) | `118.6 MB` | `18 + 121.3 MB` |
| DuckDB → Arrow → Polars（双池串联） | `92.9 ms` | `61.2 MB` | — | — | `113.27 ms` (p95 `123.4`) | **`708.5 MB`（致命双池叠加！）** | `311.6 MB` |

**为什么 2.0 正式退役 DuckDB（Round 2 仲裁 2.2）**：
1. **单标下推 Polars 已持平甚至反超**：500 文件下定位单标 Polars **`0.625 ms`** 优于 DuckDB `0.691 ms`，单标图表延迟瓶颈完全在 HTTP/JSON 序列化而非查询引擎。
2. **全市场扫描 Polars 快 3.2× 且原生精确 Wilder 平滑**：`68.69 ms` 碾压 DuckDB `217.31 ms` 与 Pandas `753.27 ms`，且原生 `ewm_mean(alpha=1/14, adjust=False)` 无损匹配 `quant_core`。
3. **物理根除 `708.5 MB` 双池陷阱 + 立省 `48.34 MB`**：仅改 `local_market_store.py` 中 13 处 `_duckdb_select()` 为 `pl.scan_parquet().filter().select().collect()`，按 `<=100` 标/批分块执行将峰值 RSS 压稳在 `<=320 MB` 内，并一次性卸下 `48.34 MB` 冗余 C++ 二进制。

### 7.2 SQLite WAL 实测并发性能与强韧性规范（M4 NVMe）

| 压测场景 | SQLite **WAL** (`synchronous=NORMAL`) | SQLite **DELETE** (`synchronous=FULL`) | WAL 实测收益 |
| :--- | :---: | :---: | :--- |
| 单事务批量写 `10,000` 行 | `14.61 ms` (`684k rows/s`) | `13.92 ms` | 持平 |
| 突发并发（1 写×500 + 4 读×1,000） | 写 **`1,905.9/s`** / 读 **`15,247.0/s`** | 写 `1,433.5/s` / 读 `11,467.9/s` | 读写吞吐同升 **`+33%`** |
| 突发写延迟 `p50 / p99` | **`0.172 / 0.630 ms`** | `0.198 / 1.782 ms` | 写 `p99` 降 **`2.8×`** |
| 突发读延迟 `p99 / Max` | **`0.854 / 1.568 ms`** | `1.514 / 65.919 ms` | 消灭 **`65.9 ms`（42×）读阻塞尖峰** |
| `PRAGMA wal_checkpoint(TRUNCATE)` | **`0.011 ms`**（`11 μs`） | N/A | 退出与定期回收零卡顿 |

- **强制 PRAGMA 与迁移保护**：统一开启 `journal_mode=WAL; synchronous=NORMAL; busy_timeout=30000; foreign_keys=ON; temp_store=MEMORY; cache_size=-64000; wal_autocheckpoint=1000`，写操作统一 `BEGIN IMMEDIATE` 短事务，空闲每 10 分钟及退出前执行 `wal_checkpoint(TRUNCATE)`。每次 Alembic 升级前自动 `sqlite3.Connection.backup()` 创建 WAL-safe 热备 + `.sha256` + `PRAGMA integrity_check`（保留最近 5 份滚动备份，失败自动回滚）。
- **单标分区 Float64 `RAW` Parquet 布局**：`<DATA_ROOT>/market_parquet/tier=raw/market={M}/interval={IV}/instrument={ID}/year={YYYY}.parquet`（26 列 `BarIdentity v2`、`zstd`、单写入口 `LocalMarketStore.commit_bars()` + SQLite `parquet_snapshot_manifests` 唯一事务真源）。

---

## 8. 多窗口持久化、跨窗因果同步与四视口硬约束

### 8.1 原子工作区快照协议（`workspace-state.v2.json`）

```json
{
  "schema_version": 2,
  "active_preset_id": "default",
  "saved_at_utc": "2026-12-13T04:00:00Z",
  "primary_window": {
    "bounds": { "x": 120, "y": 64, "width": 1440, "height": 900 },
    "is_maximized": false,
    "is_full_screen": false,
    "display_id": 1,
    "route": "/stock/NVDA?interval=4h",
    "nav_rail_mode": "collapsed_56"
  },
  "research_tabs": [
    { "tab_id": "t_nvda", "kind": "symbol", "route": "/stock/NVDA?tf=4h", "title": "NVDA · 4h", "pinned": true },
    { "tab_id": "t_avgo", "kind": "symbol", "route": "/stock/AVGO?tf=1d", "title": "AVGO · 1d", "pinned": false },
    { "tab_id": "t_strat", "kind": "strategy", "route": "/strategy?snapshot_id=snap_a1_v2", "title": "A1 趋势波段 v2", "pinned": false }
  ],
  "closed_tabs_history": [
    { "route": "/stock/MU?tf=1d", "title": "MU · 1d", "closed_at_utc": "2026-12-13T03:54:10Z" }
  ],
  "named_layouts": [
    {
      "layout_id": "us_swing_dual",
      "name": "美股波段双联",
      "panel_splits": { "ws03_left_px": 220, "ws03_right_px": 324, "ws03_bottom_px": 172 },
      "split_mode": "1d+4h",
      "overlays": ["ema20", "ema50", "po3", "volume"]
    }
  ],
  "detached_windows": [
    {
      "window_key": "AAPL:1d",
      "symbol": "AAPL",
      "interval": "1d",
      "link_group": "A",
      "bounds": { "x": 1600, "y": 80, "width": 1200, "height": 780 },
      "display_id": 2,
      "overlays": ["ema20", "ema50", "po3", "volume"]
    }
  ],
  "ui_preferences": {
    "theme": "light",
    "market_colors": "us",
    "density": "compact_34",
    "privacy_mask": false,
    "panel_splits": { "ws03_left_px": 220, "ws03_right_px": 328, "ws03_bottom_px": 172 }
  }
}
```

- **副窗口数量上限收窄至 `4`（`MAX_SECONDARY_CHART_WINDOWS = 4`）**：主窗内联以单图与 `1d+4h` / `4h+1h` 双联为主（Phase 1–2 不做主窗四联）；独立撕出副窗最多 4 个（额外 RAM 严格封顶 `<= +320 MB`），仅留 `36px` 极简顶条，95%+ 视口归还 K 线，配置 `backgroundThrottling: false`。
- **同源跨窗因果同步总线**：依托 Vite SPA 统一同源 `app://quantpilot.local`，通过原生 **`BroadcastChannel('qp_terminal_sync_v2')`**（`rAF` 60fps 节流）零主进程序列化延迟同步 `CROSSHAIR_SYNC(symbol, availableAtUtc)`、`SYMBOL_LINK` 与 **`REPLAY_LOCK_SYNC(replayCutoffUtc)`**（主窗开启回放时全部绑定副窗强制截断并亮琥珀锁边）。
- **防拔屏幽灵窗与错峰恢复**：`move`/`resize` 防抖 `300ms` 经 `tmp + fsync + rename` 原子写盘；冷启与 `display-removed` 对主窗及全部副窗统一运行 `recoverVisibleWindowBounds()`；副窗按 **`150 ms` 错峰恢复**防止 CPU/内存尖峰。
- **四桌面视口硬几何锁定**：全站 Topbar 恒 **`44px`**、全局左导航轨恒 **`56px ↔ 184px`**（WS03 默认 `56px`），顶部 Chrome 硬上限 `<= 108px`，严守 WS03 主图 Center 宽度在 `1536×864` (`59.1%`)、`1440×900` (`58.1%`)、`1280×800` (`55.9%`)、`1024×768` (`64.8%`，左栏默认玻璃浮层) 四视口均 **`>= 55%`** 视口总宽。

---

## 9. 离线优先状态机、双端签名公证与平滑升级保护

### 9.1 离线优先（Offline-First）保证

```mermaid
stateDiagram-v2
    [*] --> ONLINE_LIVE: 联网正常 · 最新快照满足 SLA
    ONLINE_LIVE --> ONLINE_DEGRADED: 上游限流 / HTTP 451 / 超时
    ONLINE_DEGRADED --> ONLINE_LIVE: 探针恢复并补齐增量
    ONLINE_LIVE --> OFFLINE_CACHED: 断网 / 飞行模式 · 本地含 Parquet 快照
    ONLINE_DEGRADED --> OFFLINE_CACHED: 回退读取已提交本地快照
    OFFLINE_CACHED --> OFFLINE_NO_DATA: 查询本地无快照标的
    OFFLINE_NO_DATA --> OFFLINE_CACHED: 导入本地 CSV/Parquet
    OFFLINE_CACHED --> ONLINE_LIVE: 网络恢复 · 后台低并发增量补拉
```

- 断网下 100% 可用：本地 Parquet 多周期看图/指标/画线、单标与组合回测、因子计算、本地 721 标 Polars 扫描、6 表模拟/手工账本、3 表假设复盘、本地 Ollama 零出境推理、CSV 导入与脱敏诊断包导出。
- 严格诚实披露：离线时顶栏与图角显式标明 **`离线模式 · 截至 YYYY-MM-DD HH:mm UTC 本地快照`**，严禁冒充实时价或用 `0` 填充空缺。

### 9.2 Apple Silicon / Windows 签名公证与 v1.x → v2.0 零损迁移

1. **打包卫生红线**：CI 强制运行 `desktop/scripts/verify_bundle_hygiene.mjs` 与 `python3 scripts/security_scan.py`，0 `.env`/`.db`/`vault.key`/`.pem`（除 `certifi/cacert.pem`）泄露，0 `node_modules` 文件、0 `duckdb`/`plotly` 文件。
2. **macOS Bottom-Up 深度签名与公证流水线**：
   - 未签名开发/内测构建强制维持 `INTERNAL_TEST_BUILD`（`auto_update_enabled: false`）fail-closed；
   - 公开 GA 构建在 `electron-builder` 前执行由内而外递归签名脚本：先签 `python-sidecar/_internal` 下全部 `.dylib`/`.so`（`codesign --force --options runtime --timestamp`）→ 签 `quantpilot-local-api` 主二进制（附最小化 `com.apple.security.cs.disable-library-validation` entitlement）→ 交 `electron-builder` 签外层 `.app` → `xcrun notarytool` 公证与 `stapler staple`；Windows 同步引入代码签名证书并在真实 Windows x64 机验证安装与 SmartScreen 放行。
3. **v1.x → v2.0 零停机无损数据迁移**：保留用户数据目录层级兼容（`state/`、`market_parquet/`、`logs/`、`backups/`）；首次启动自动创建 WAL-safe 热备 + `.sha256` → 运行 Alembic 线性迁移（含旧 25 列 Parquet 自动补齐 `available_at_utc`/`session_type`、旧 `window-state.json` 升格 `workspace-state.v2.json`、旧 5 路账本只读归档）→ 失败自动 dispose 连接池、清除残余 `-wal/-shm` 并原子回滚至备份。

---

## 10. 超越“简单打包”：桌面原生工作流七大核心支柱（Desktop-Native Workflow Pillars）

> **核心原则**：**绝不把桌面化理解为“把网页套进 Electron 壳里打包成 DMG/EXE”**。若仅做静态套壳，Electron 付出 `~420–500 MB` 常驻内存毫无正当性。QuantPilot AI 2.0 选择 Option B（Electron 35 + Vite 6 SPA + 本地 Python/SQLite/Parquet Sidecar）的根本目的，是交付浏览器标签页无法稳定实现的 **七大桌面原生投研工作流支柱**（界面交互落点同步定义于 [10_page_design_specifications.md](./10_page_design_specifications.md) §1.5）。

### 10.1 七大支柱运行时契约总览

| # | 桌面原生支柱 | 核心用户价值 | 底层运行时与持久化机制 | 硬性性能与行为 SLA |
| :-: | :--- | :--- | :--- | :--- |
| **1** | **多标签与多窗口工作区** | 同时对比多标的、多策略快照与保存分析，多屏无缝协同 | `workspace-state.v2.json`（`research_tabs` + `closed_tabs_history[20]`）+ 最多 `4` 个独立 Electron 副窗 + `BroadcastChannel('qp_terminal_sync_v2')` | 支持拖拽排序、固定（Pin）、`⌘⇧T` 恢复刚关闭标签；跨窗十字线与回放锁 `< 16 ms` 同步 |
| **2** | **可调整与可保存工作区** | 按研究场景一键切换精调分屏布局，冷启毫秒级复原现场 | 拖拽分屏器（`1px` 细线 + `6px` 热区、`rAF` 0ms）+ 命名布局 `named_layouts[]` 原子写盘（`tmp + fsync + rename`）+ `recoverVisibleWindowBounds()` | 四桌面视口强制锁死主图 `>= 55%`；支持无限自定义命名布局；副窗 `150 ms` 错峰复原 |
| **3** | **本地离线全局搜索（FTS5）** | 断网下毫秒级直达任意标的、主题、策略、假设、预设与动作 | SQLite **FTS5** 虚拟表 `global_search_fts`（`unicode61` 前缀/分词索引，触发器增量更新）+ `GET /api/search/local` + 渲染层内存镜像 | 100% 离线 **`<= 15 ms` p99** 命中 6 类实体；`⌘K` 全局命令面板 + `/` 页内过滤 |
| **4** | **桌面级快捷键与原生菜单** | 全键盘高频研究、零键位冲突、原生 macOS/Win 菜单体验 | 单一真源 `frontend/src/lib/keyboardRegistry.ts`（输入焦点与中文 IME `isComposing` 静默）+ 动态 `?` 速查浮层 + Electron `Menu.buildFromTemplate()` | 完整原生菜单栏（`File / Edit / View / Market / Research / Strategy / Window`）；Vitest CI 断言同路由 `0` 碰撞 |
| **5** | **独立本地数据管理中心** | 让本地数据资产透明、可诊断、可锁定版本、可演练恢复 | 独立管理面（`/settings?section=storage` + `⌘K` 直达）+ `/api/data-manager/*` + SQLite `parquet_snapshot_manifests` 锁定与 A34 沙箱 | 按市场/标的/周期拆解体积；日历级缺口扫描；一键增量补洞；SEC PIT 新鲜度；不可变快照钉选；`VACUUM`/压缩与守恒演练 |
| **6** | **真离线研究模式** | 断网/飞行模式完整开展看图、回放、写策略、回测与复盘 | 100% 本地 Parquet + SQLite WAL + 前端 `indicators.ts` 镜像 + 本地 Ollama（`127.0.0.1:11434`）+ 离线感知任务队列 | 禁用 Wi-Fi 后全研究闭环 `100%` 可用；在线动作优雅入队并明确展示陈旧时间差，`0` 阻断弹窗、`0` 死转圈 |
| **7** | **全局本地任务中心抽屉** | 透明掌控所有后台同步、扫描、WFO、因子与刷新长任务 | 顶栏常驻活动胶囊 → 滑出式任务中心抽屉 + `local_research_jobs` + `--job-worker`（`os.nice(10)`）+ SSE 进度与 Electron 原生通知 | 实时 `%` 与阶段进度、暂停/取消（3s → `SIGKILL`）、CPU 优先级预算可见、单任务日志审查、长任务完成推 macOS/Win 原生通知 |

### 10.2 七大支柱工程实现细节

1. **多标签工作区（Multi-Tab & Multi-Window）**：
   - 主窗口持久化标签栏不仅支持多标的（`/stock/NVDA`、`/stock/AVGO`），同样支持策略快照标签（`/strategy?snapshot_id=...`）与已保存的筛选/分析视图标签（上限 12 个活跃标签，超出按 LRU 提示固定或折叠）；
   - 原生支持鼠标拖拽重排、右键/快捷键固定（Pin，固定标签禁止误关且置左）、中键关闭与 **`⌘⇧T`（Win: `Ctrl+Shift+T`）按栈恢复最近关闭的 20 个标签**；
   - 最多撕出 **4 个独立 Electron 副窗**（`MAX_SECONDARY_CHART_WINDOWS = 4`，`backgroundThrottling: false`），所有窗口同源挂载于 `app://quantpilot.local`，通过 `BroadcastChannel('qp_terminal_sync_v2')` 实现零主进程拷贝的 `< 16 ms` 十字线对齐、链接组换标与全局 `ReplayBarrierContext` 锁定联动。
2. **可调整与可保存工作区（Resizable & Saveable Workspaces）**：
   - 所有内部面板分界统一采用 `1px` 细线 + `6px` 隐形拖拽热区（`rAF` 零延迟拖拽，双击复原默认比例），拖拽引擎内置硬几何不变量——在 `1536×864`、`1440×900`、`1280×800`、`1024×768` 四档桌面视口下，**主图 Center 宽度永不低于视口总宽的 `55%`**（`1280×800` 扩宽单侧栏时互斥自动折叠对侧栏）；
   - 除 5 套系统内置预设外，用户可将任意分屏比例、叠加层组合、副图配置与多标签结构保存为自定义命名布局（`named_layouts[]`），经 `tmp + fsync + rename` 原子写入 `workspace-state.v2.json`；每次冷启动精确复原上次退出时的工作区、打开标签、副窗坐标（经 `recoverVisibleWindowBounds()` 防外接屏拔出幽灵窗）与滚动上下文。
3. **本地离线全局搜索（Local FTS5 Command & Symbol Search `⌘K` / `/`）**：
   - Sidecar 在 SQLite WAL 中维护单一 FTS5 索引表 `global_search_fts(entity_type, entity_id, title, subtitle, tokens, route, updated_at_utc)`，通过写入事务增量更新，统一索引 6 大本地实体：**证券主表（代码/中英文名/别名）**、**9 大规范产业主题**、**策略规范与历史快照**、**3 表投资假设账本**、**已保存筛选与工作区预设**以及**可执行桌面命令**（如“新建回测”“触发增量补洞”“导出脱敏诊断包”）；
   - 离线状态下本地检索 **`<= 15 ms` p99** 返回分组高亮结果并支持全键盘 `↑/↓/Enter` 直达；页内列表统一用 `/` 聚焦本页极速过滤，绝不侵占系统 `⌘F`。
4. **桌面级快捷键体系（Keyboard-First UX + `?` Cheatsheet + macOS Native Menu Accelerators）**：
   - 全站所有快捷键由唯一注册中心 `frontend/src/lib/keyboardRegistry.ts` 声明式注册，自动生成动态 `?` 快捷键速查浮层，且在 `input`/`textarea`/`select`/`[contenteditable]` 聚焦或中文输入法组合态（`event.isComposing === true`）下 100% 静默放行无修饰单键；
   - Electron 主进程构建完整的操作系统原生应用菜单栏（macOS 顶部系统菜单 / Windows 窗口菜单）：**`File（文件：新建研究标签 / 恢复关闭标签 ⌘⇧T / 保存当前布局 / 导入 CSV ⌘I / 导出诊断包）` · `Edit（标准系统编辑）` · `View（导航轨 ⌘\ / 右审查器 ⌘⇧\ / 底栏 ⌘J / 隐私遮罩 ⌘⇧P / 主题与密度）` · `Market（同步增量行情 / 运行本地全池扫描）` · `Research（切换历史回放 R / 撕出独立图表副窗 / 打开本地数据管理中心）` · `Strategy（新建策略 / 运行当前验证步 / 查看可比较策略库）` · `Window（最小化 / 归位多屏副窗 / 切换活跃窗口）`**，菜单加速器与 `keyboardRegistry.ts` 共享同一份键位契约，经 Vitest 单测确保零冲突且不劫持系统基础热键。
5. **独立本地数据管理中心（First-Class Local Data Manager）**：
   - 彻底告别“把数据库路径和同步按钮藏在杂项设置里”的简陋做法，在 `/settings?section=storage` 与 `⌘K → 本地数据管理中心` 建设一等公民数据治理中枢（配套 `/api/data-manager/*` API）：
     - **分级容量透视**：按市场（US/HK/CN/Crypto）、单标的与周期（`15m/1h/4h/1d`）精确展示 `market_parquet/` 文件数、行数、时间跨度与磁盘占用；
     - **Parquet 完整性与交易日历缺口巡检**：结合 `exchange_calendars` 扫描全部已落盘分区，校验 26 列 `BarIdentity v2` Schema 与 SHA-256 清单一致性，自动将缺失区间归类为 `MARKET_HOLIDAY`（忽略）、`TRADING_HALT_SUSPECT`（提示）或 `PROVIDER_OUTAGE`（可修复缺口）；
     - **一键增量补洞（Incremental Backfill）**：针对缺失标的/周期按 `N=5` 交易日重叠窗提交异步 `--job-worker` 回补任务，自动触发 `split_guard` 与 100× 单位校验；
     - **SEC XBRL PIT 缓存新鲜度面板**：展示自选与核心池 `submissions` 最新 `accession_number`、`companyfacts` 缓存年龄与一键差量刷新；
     - **不可变研究快照钉选（Snapshot Pinning）**：允许将任意历史 `parquet_snapshot_manifests`（绑定 `manifest_sha256`）标记为 `pinned = 1`，保护关键回测与策略墓志铭所依赖的数据版本不被自动压缩或清理；
     - **存储维护与 A34 灾备演练**：一键执行 SQLite `VACUUM` + `PRAGMA wal_checkpoint(TRUNCATE)`、Parquet 分区碎片合并、孤立 `.tmp` 清理，以及带 5 项独立复式守恒验证的 A34 热备与沙箱恢复演练。
6. **真离线研究模式（True Offline-First Research）**：
   - 拔掉网线或开启飞行模式后，核心投研闭环零阻断运行，能力矩阵严格可验证：

   | 投研能力模块 | 禁用 Wi-Fi / 全离线表现 | 在线动作与陈旧数据优雅降级契约 |
   | :--- | :--- | :--- |
   | **多周期看图、画线与 6+ 叠加层** | **100% 可用**（本地 Parquet + 前端 `indicators.ts` 镜像 + SQLite `chart_drawings`） | 图角与顶栏恒显 `离线模式 · 截至 YYYY-MM-DD HH:mm UTC 本地快照` |
   | **全终端因果历史回放（`ReplayBarrier`）** | **100% 可用**（本地 `available_at_utc` 二分对齐 + 跨副窗同步） | 天然无需外网，SSE 自动静默 |
   | **策略编辑、回测、WFO、消融与高原测试** | **100% 可用**（`--job-worker` 消费不可变本地 Parquet 快照） | 明确标注所消费的 `parquet_snapshot_sha256` 与截止时间 |
   | **Polars 截面因子实验室与全池扫描** | **100% 可用**（721 标本地扫描 `<= 5 s`） | 绝不尝试同步外网 HTTP，0 超时卡顿 |
   | **6 表组合账本、CSV 导入与 3 表假设复盘** | **100% 可用**（本地 SQLite WAL 全功能读写与复式校验） | 缺当日最新收盘价的持仓按 `UNVALUED` 诚实披露 |
   | **SEC PIT 财务三表与 Peer Comps** | **100% 可用（已缓存标的）**（直读 `sec_xbrl_facts_pit`） | 未缓存标的展示清晰离线空态 + “联网后自动排队拉取”勾选 |
   | **AI 投研简报与 Copilot** | **本地 Ollama (`127.0.0.1:11434`) 100% 可用**；云端 LLM 优雅降级 | 云端请求不挂死转圈，提示一键切本地 Ollama 或暂存问题待联网执行 |
   | **行情增量同步 / SEC 刷新 / 券商只读同步** | **优雅入队（`DEFERRED_OFFLINE`）** | 记录用户意图待网络恢复后按令牌桶自动或确认执行，**零阻断模态、零无限 Spinner** |

7. **全局本地任务中心（Local Task & Job Queue Drawer）**：
   - 全局 `44px` 顶栏右侧内置轻量**任务活动胶囊**（无任务时静默显示最近完成状态，运行中展示并发数与实时 `%`，点击滑出 **`420px` 玻璃边条 + 实底内容任务中心抽屉**）；
   - 统一纳管所有后台 `ThreadPool(max=2)` 与 `--job-worker` 子进程任务（增量行情同步、500/721 标多策略扫描、Purged WFO 回测、参数高原/蒙特卡洛、Polars 因子 IC 评估、SEC XBRL 刷新、A34 备份演练）；
   - 每条任务卡片透明展示：**任务类型、目标标的/快照哈希、实时 SSE 阶段与百分比进度条、CPU 调度预算徽标（`os.nice(10)` / `BELOW_NORMAL` · 并发槽 `1/2`）**、**暂停/取消按钮（协作取消 3s 超时自动 `SIGKILL` 并置 `result_json = NULL`）**、**可折叠结构化日志审查器**，以及重连/重启后对 `INTERRUPTED_BY_RESTART` 任务的同输入哈希一键重跑；
   - 对耗时 `> 15 s` 且主窗处于后台失焦状态的任务，完成或失败时经 Electron 主进程 IPC 触发 **macOS / Windows 原生系统通知**（点击通知直接深链跳转至对应策略报告或数据管理结果页）。
