"""QuantPilot AI 2.0 Workbench, Local Search, Market Discovery, Data Manager & Local Task Service.

100% offline-first service reading exclusively from:
  - Local partitioned float64 Parquet snapshots (`storage.local_market_store.LocalMarketStore`)
  - Local SQLite WAL tables (`database.SessionLocal` / `database.engine`)
  - Canonical indicator math (`quant_core.indicators`)
  - Tiered data quality capability contracts (`data_gateway.contracts`)
  - Local research job queue (`models.local_job.LocalResearchJob` & `jobs.runner`)

Design invariants:
  - Zero external network egress.
  - Zero subjective 3D/6D blended scores (objective causal Trend x Volatility Regime + rule matches only).
  - Warmup and missing data strictly represented as `None` (JSON `null`) or `UNAVAILABLE`, never fabricated.
  - All 9 canonical frontier themes strictly tagged `is_discovery_only=True`.
  - Strict per-book ledger isolation (`live_execution_locked_off=True`, `cross_book_sum_forbidden=True`).
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
import math
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
import uuid

import pandas as pd
from sqlalchemy import inspect as sa_inspect, text
from sqlalchemy.orm import Session

from data_gateway.contracts import get_provider_capability_catalog
from data_gateway.health import DataHealth
from data_gateway.symbols import InvalidSymbolError, resolve_bar_instrument_meta, resolve_symbol_identity
from jobs.runner import PROCESS_RUN_ID, compute_frozen_input_sha256, local_job_manager
from models.local_job import LocalResearchJob
from models.market_manifest import ParquetSnapshotManifest
from quant_core import indicators as qind
from services.status_cache import TtlStatusCache
from storage.local_market_store import (
    LocalMarketStore,
    local_market_store,
    normalize_snapshot_interval,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Canonical Catalogs (Single Source of Truth for v2 Workbench & Discovery)
# ---------------------------------------------------------------------------

DEFAULT_CORE_WATCH_UNIVERSE: Tuple[str, ...] = (
    "NVDA",
    "SPY",
    "AVGO",
    "TSM",
    "AAPL",
    "MSFT",
    "QQQ",
    "0700.HK",
    "600519.SH",
    "BTC-USDT",
)

DISCOVERY_ONLY_NOTICE_ZH = (
    "仅用于投研发现与主题重合度透视，严禁作为策略硬过滤条件或主观评分加权。"
)

CANONICAL_FRONTIER_THEMES: Tuple[Dict[str, Any], ...] = (
    {
        "slug": "ai_datacenter",
        "theme_id": "ai_datacenter",
        "name_zh": "AI 算力与数据中心",
        "name_en": "AI Datacenter & Compute",
        "description_zh": "GPU/ASIC 芯片、AI 服务器、云基础设施与高速互联核心底座。",
        "symbols": ("NVDA", "AVGO", "AMD", "MRVL", "ARM", "MSFT", "META", "GOOGL", "AMZN", "ORCL", "SMCI"),
        "keywords": ("ai", "gpu", "asic", "datacenter", "compute", "算力", "数据中心", "sl"),
        "is_discovery_only": True,
    },
    {
        "slug": "semi_equipment",
        "theme_id": "semi_equipment",
        "name_zh": "半导体制造与设备",
        "name_en": "Semiconductor Equipment & Foundry",
        "description_zh": "光刻、刻蚀、薄膜沉积、晶圆代工与先进封装产业链。",
        "symbols": ("TSM", "ASML", "AMAT", "LRCX", "KLAC", "688981.SH", "0981.HK"),
        "keywords": ("semi", "semiconductor", "foundry", "euv", "半导体", "设备", "光刻", "晶圆", "bdt"),
        "is_discovery_only": True,
    },
    {
        "slug": "memory_hbm",
        "theme_id": "memory_hbm",
        "name_zh": "高带宽存储（HBM）",
        "name_en": "Memory & High-Bandwidth Storage",
        "description_zh": "HBM 高带宽内存、DRAM 与企业级大容量存储。",
        "symbols": ("MU", "WDC", "STX", "PSTG", "603986.SH", "688525.SH"),
        "keywords": ("hbm", "memory", "dram", "storage", "ssd", "存储", "内存", "cc"),
        "is_discovery_only": True,
    },
    {
        "slug": "optical_interconnect",
        "theme_id": "optical_interconnect",
        "name_zh": "光通信与硅光互联（CPO）",
        "name_en": "Optical Interconnect & CPO",
        "description_zh": "800G/1.6T 数通光模块、硅光引擎、高速交换机与光纤互联。",
        "symbols": ("ANET", "COHR", "LITE", "FN", "AAOI", "CIEN", "GLW", "300308.SZ", "300502.SZ", "300394.SZ"),
        "keywords": ("optical", "cpo", "800g", "1.6t", "interconnect", "光通信", "光模块", "硅光", "gtx"),
        "is_discovery_only": True,
    },
    {
        "slug": "liquid_cooling_power",
        "theme_id": "liquid_cooling_power",
        "name_zh": "液冷散热与数据中心电源",
        "name_en": "Liquid Cooling & Datacenter Power",
        "description_zh": "高功率 AI 机柜液冷 CDU、精密温控、UPS 与供配电设备。",
        "symbols": ("VRT", "ETN", "NVT", "MOD", "TT", "002837.SZ", "300499.SZ"),
        "keywords": ("liquid", "cooling", "power", "ups", "cdu", "液冷", "散热", "电源", "yl"),
        "is_discovery_only": True,
    },
    {
        "slug": "nuclear_grid",
        "theme_id": "nuclear_grid",
        "name_zh": "核电、SMR 与高压电网扩容",
        "name_en": "Nuclear Energy, SMR & Grid Expansion",
        "description_zh": "无碳核电基荷、SMR 小型模块化反应堆、核燃料与高压电网设备。",
        "symbols": ("CEG", "VST", "CCJ", "OKLO", "SMR", "GEV", "NEE", "003816.SZ", "601985.SH", "600900.SH"),
        "keywords": ("nuclear", "smr", "grid", "uranium", "核电", "核能", "电网", "hd"),
        "is_discovery_only": True,
    },
    {
        "slug": "robotics_embodied",
        "theme_id": "robotics_embodied",
        "name_zh": "具身智能与工业机器人",
        "name_en": "Embodied AI & Robotics",
        "description_zh": "人形与手术机器人本体、伺服驱控、减速器与工业自动化。",
        "symbols": ("ISRG", "TSLA", "SYM", "TER", "300124.SZ", "688017.SH", "9880.HK"),
        "keywords": ("robotics", "embodied", "humanoid", "automation", "机器人", "具身智能", "jqr"),
        "is_discovery_only": True,
    },
    {
        "slug": "drones_autonomous",
        "theme_id": "drones_autonomous",
        "name_zh": "无人机与低空自主飞行",
        "name_en": "Drones & Autonomous Flight",
        "description_zh": "自主无人机平台、飞控导航、低空 eVTOL 与反无人机系统。",
        "symbols": ("AVAV", "KTOS", "JOBY", "ACHR", "EH", "688297.SH"),
        "keywords": ("drone", "drones", "uav", "evtol", "autonomous", "无人机", "低空", "wrj"),
        "is_discovery_only": True,
    },
    {
        "slug": "commercial_space",
        "theme_id": "commercial_space",
        "name_zh": "商业航天与低轨卫星通信",
        "name_en": "Commercial Space & LEO Satellites",
        "description_zh": "可回收商业运载火箭、低轨宽带星座、手机直连卫星与航天载荷。",
        "symbols": ("RKLB", "ASTS", "PL", "LUNR", "IRDM", "LMT", "600118.SH"),
        "keywords": ("space", "satellite", "rocket", "leo", "商业航天", "航天", "卫星", "syht"),
        "is_discovery_only": True,
    },
)

CANONICAL_THEME_BY_SLUG: Dict[str, Dict[str, Any]] = {
    item["slug"]: item for item in CANONICAL_FRONTIER_THEMES
}

CANONICAL_STRATEGY_FAMILIES: Tuple[Dict[str, Any], ...] = (
    {
        "family_id": "trend_following",
        "code": "A",
        "name_zh": "趋势跟踪",
        "name_en": "Trend Following",
        "representative_model": "A1_TSMOM_EMA_ADX_SWING",
        "holding_horizon": "3-20d",
        "primary_timeframes": ("1d", "4h"),
        "description_zh": "波动率归一化时序动量结合 EMA 与 Wilder ADX 趋势确认。",
        "keywords": ("trend", "tsmom", "ema", "adx", "趋势", "跟踪", "qsgz"),
    },
    {
        "family_id": "short_term_momentum",
        "code": "B",
        "name_zh": "短线动量",
        "name_en": "Short-Term Momentum",
        "representative_model": "B1_SWING_3_5D_ATR_MOMENTUM",
        "holding_horizon": "1-5d",
        "primary_timeframes": ("1d", "4h", "1h"),
        "description_zh": "3-5 日 ATR 归一化动量与放量相对强弱共振。",
        "keywords": ("momentum", "swing", "atr", "动量", "短线", "dxdl"),
    },
    {
        "family_id": "mean_reversion",
        "code": "C",
        "name_zh": "均值回归",
        "name_en": "Mean Reversion",
        "representative_model": "C1_TREND_FILTERED_RSI_ZSCORE_MR",
        "holding_horizon": "1-5d",
        "primary_timeframes": ("1d", "1h"),
        "description_zh": "大势趋势过滤下的 Wilder RSI 超卖与布林 Z-Score 回归。",
        "keywords": ("mean", "reversion", "rsi", "zscore", "均值", "回归", "jzhg"),
    },
    {
        "family_id": "volatility_breakout",
        "code": "D",
        "name_zh": "波动率突破",
        "name_en": "Volatility Breakout",
        "representative_model": "D1_TTM_SQUEEZE_AND_ORB_BREAKOUT",
        "holding_horizon": "1-7d",
        "primary_timeframes": ("4h", "1d", "1h"),
        "description_zh": "TTM 波动率挤压释放与唐奇安箱体放量突破。",
        "keywords": ("volatility", "squeeze", "breakout", "ttm", "orb", "波动", "挤压", "突破", "bdtp"),
    },
    {
        "family_id": "market_structure",
        "code": "E",
        "name_zh": "市场结构",
        "name_en": "Market Structure",
        "representative_model": "E1_CAUSAL_CHANLUN_AND_SWEEP_RECLAIM",
        "holding_horizon": "1-10d",
        "primary_timeframes": ("1d", "4h", "1h"),
        "description_zh": "严格因果分型/中枢确认与流动性扫损收回（Sweep & Reclaim）。",
        "keywords": ("structure", "chanlun", "sweep", "po3", "结构", "缠论", "扫损", "scjg"),
    },
    {
        "family_id": "volume_orderflow",
        "code": "F",
        "name_zh": "量价与订单流",
        "name_en": "Volume & Orderflow",
        "representative_model": "F1_VWAP_CMF_CVD_RESONANCE",
        "holding_horizon": "1-5d",
        "primary_timeframes": ("4h", "1h"),
        "description_zh": "Rolling VWAP、蔡金资金流（CMF）与量价代理共振（股票标注 BAR_PROXY）。",
        "keywords": ("volume", "vwap", "cmf", "orderflow", "量价", "订单流", "lj"),
    },
)

DESKTOP_NAVIGATION_COMMANDS: Tuple[Dict[str, Any], ...] = (
    {
        "command_id": "nav_today",
        "title": "今日工作台 (Today Workbench)",
        "shortcut": "Cmd+1",
        "route": "/",
        "category": "navigation",
        "keywords": ("today", "brief", "delta", "home", "今日", "工作台", "早报", "jrgzt"),
    },
    {
        "command_id": "nav_market",
        "title": "市场与自选发现 (Market Discovery)",
        "shortcut": "Cmd+2",
        "route": "/market",
        "category": "navigation",
        "keywords": ("market", "discovery", "screener", "heatmap", "themes", "市场", "自选", "热力图", "主题", "sc"),
    },
    {
        "command_id": "nav_terminal",
        "title": "证券研究终端 (Security Terminal)",
        "shortcut": "Cmd+3",
        "route": "/stock/NVDA",
        "category": "navigation",
        "keywords": ("stock", "terminal", "chart", "research", "证券", "研究", "终端", "图表", "zqyj"),
    },
    {
        "command_id": "nav_strategy",
        "title": "策略实验室 (Strategy Lab)",
        "shortcut": "Cmd+4",
        "route": "/strategy",
        "category": "navigation",
        "keywords": ("strategy", "lab", "backtest", "wfo", "factor", "策略", "实验室", "回测", "cl"),
    },
    {
        "command_id": "nav_opportunities",
        "title": "交易机会与记分卡 (Opportunities)",
        "shortcut": "Cmd+5",
        "route": "/opportunities",
        "category": "navigation",
        "keywords": ("opportunities", "signals", "alerts", "scorecard", "机会", "信号", "记分卡", "jyjh"),
    },
    {
        "command_id": "nav_portfolio",
        "title": "投资组合与复盘 (Portfolio & Review)",
        "shortcut": "Cmd+6",
        "route": "/portfolio",
        "category": "navigation",
        "keywords": ("portfolio", "ledger", "review", "journal", "组合", "账本", "复盘", "tzzh"),
    },
    {
        "command_id": "nav_settings",
        "title": "系统设置 (System Settings)",
        "shortcut": "Cmd+,",
        "route": "/settings",
        "category": "navigation",
        "keywords": ("settings", "preferences", "ai", "ollama", "设置", "偏好", "sz"),
    },
    {
        "command_id": "nav_data_manager",
        "title": "本地数据管理中心 (Local Data Manager)",
        "shortcut": ">data",
        "route": "/settings?section=storage",
        "category": "action",
        "keywords": ("data", "parquet", "sqlite", "storage", "backfill", "数据", "存储", "补洞", "sgl"),
    },
    {
        "command_id": "nav_jobs",
        "title": "本地任务中心 (Local Task Queue)",
        "shortcut": ">jobs",
        "route": "/settings?section=jobs",
        "category": "action",
        "keywords": ("jobs", "tasks", "queue", "worker", "任务", "队列", "rw"),
    },
    {
        "command_id": "cmd_replay",
        "title": "切换历史回放模式 (>replay)",
        "shortcut": "R",
        "route": "/stock/NVDA?replay=toggle",
        "category": "action",
        "keywords": (">replay", "replay", "回放", "因果", "hf"),
    },
    {
        "command_id": "cmd_privacy",
        "title": "切换隐私金额脱敏 (>privacy)",
        "shortcut": "Cmd+Shift+P",
        "route": "#action:toggle-privacy",
        "category": "action",
        "keywords": (">privacy", "privacy", "mask", "隐私", "脱敏", "ys"),
    },
    {
        "command_id": "cmd_backup",
        "title": "A34 本地备份与恢复演练 (>backup)",
        "shortcut": ">backup",
        "route": "/settings?section=storage&focus=backup",
        "category": "action",
        "keywords": (">backup", "backup", "restore", "a34", "备份", "恢复", "bf"),
    },
)

INSTRUMENT_METADATA: Dict[str, Dict[str, str]] = {
    "NVDA": {"name": "NVIDIA Corp.", "name_zh": "英伟达", "pinyin": "ywd", "market": "US", "sector": "Semiconductors", "sector_zh": "半导体"},
    "SPY": {"name": "SPDR S&P 500 ETF", "name_zh": "标普500 ETF", "pinyin": "bp500", "market": "US", "sector": "Broad Market ETF", "sector_zh": "宽基指数 ETF"},
    "QQQ": {"name": "Invesco QQQ Trust", "name_zh": "纳指100 ETF", "pinyin": "nz100", "market": "US", "sector": "Broad Market ETF", "sector_zh": "宽基指数 ETF"},
    "AVGO": {"name": "Broadcom Inc.", "name_zh": "博通", "pinyin": "bt", "market": "US", "sector": "Semiconductors", "sector_zh": "半导体"},
    "TSM": {"name": "Taiwan Semiconductor", "name_zh": "台积电", "pinyin": "tjd", "market": "US", "sector": "Semiconductors", "sector_zh": "半导体"},
    "AAPL": {"name": "Apple Inc.", "name_zh": "苹果", "pinyin": "pg", "market": "US", "sector": "Technology", "sector_zh": "科技硬件"},
    "MSFT": {"name": "Microsoft Corp.", "name_zh": "微软", "pinyin": "wr", "market": "US", "sector": "Software & Cloud", "sector_zh": "软件与云计算"},
    "AMD": {"name": "Advanced Micro Devices", "name_zh": "超威半导体", "pinyin": "cw", "market": "US", "sector": "Semiconductors", "sector_zh": "半导体"},
    "MRVL": {"name": "Marvell Technology", "name_zh": "迈威尔科技", "pinyin": "mwe", "market": "US", "sector": "Semiconductors", "sector_zh": "半导体"},
    "ARM": {"name": "Arm Holdings", "name_zh": "Arm 控股", "pinyin": "arm", "market": "US", "sector": "Semiconductors", "sector_zh": "半导体"},
    "META": {"name": "Meta Platforms", "name_zh": "Meta", "pinyin": "meta", "market": "US", "sector": "Software & Cloud", "sector_zh": "软件与云计算"},
    "GOOGL": {"name": "Alphabet Inc.", "name_zh": "谷歌", "pinyin": "gg", "market": "US", "sector": "Software & Cloud", "sector_zh": "软件与云计算"},
    "AMZN": {"name": "Amazon.com Inc.", "name_zh": "亚马逊", "pinyin": "ymx", "market": "US", "sector": "Software & Cloud", "sector_zh": "软件与云计算"},
    "ORCL": {"name": "Oracle Corp.", "name_zh": "甲骨文", "pinyin": "jgw", "market": "US", "sector": "Software & Cloud", "sector_zh": "软件与云计算"},
    "SMCI": {"name": "Super Micro Computer", "name_zh": "超微电脑", "pinyin": "cwdn", "market": "US", "sector": "Technology", "sector_zh": "科技硬件"},
    "ASML": {"name": "ASML Holding", "name_zh": "阿斯麦", "pinyin": "asm", "market": "US", "sector": "Semiconductors", "sector_zh": "半导体"},
    "AMAT": {"name": "Applied Materials", "name_zh": "应用材料", "pinyin": "yycl", "market": "US", "sector": "Semiconductors", "sector_zh": "半导体"},
    "LRCX": {"name": "Lam Research", "name_zh": "泛林集团", "pinyin": "fljt", "market": "US", "sector": "Semiconductors", "sector_zh": "半导体"},
    "KLAC": {"name": "KLA Corp.", "name_zh": "科磊", "pinyin": "kl", "market": "US", "sector": "Semiconductors", "sector_zh": "半导体"},
    "MU": {"name": "Micron Technology", "name_zh": "美光科技", "pinyin": "mgkj", "market": "US", "sector": "Semiconductors", "sector_zh": "半导体"},
    "WDC": {"name": "Western Digital", "name_zh": "西部数据", "pinyin": "xbsj", "market": "US", "sector": "Technology", "sector_zh": "科技硬件"},
    "STX": {"name": "Seagate Technology", "name_zh": "希捷科技", "pinyin": "xjkj", "market": "US", "sector": "Technology", "sector_zh": "科技硬件"},
    "PSTG": {"name": "Pure Storage", "name_zh": "Pure Storage", "pinyin": "pstg", "market": "US", "sector": "Technology", "sector_zh": "科技硬件"},
    "ANET": {"name": "Arista Networks", "name_zh": "Arista 网络", "pinyin": "anet", "market": "US", "sector": "Communications & Optics", "sector_zh": "光通信与网络"},
    "COHR": {"name": "Coherent Corp.", "name_zh": "Coherent", "pinyin": "cohr", "market": "US", "sector": "Communications & Optics", "sector_zh": "光通信与网络"},
    "LITE": {"name": "Lumentum Holdings", "name_zh": "Lumentum", "pinyin": "lite", "market": "US", "sector": "Communications & Optics", "sector_zh": "光通信与网络"},
    "FN": {"name": "Fabrinet", "name_zh": "Fabrinet", "pinyin": "fn", "market": "US", "sector": "Communications & Optics", "sector_zh": "光通信与网络"},
    "AAOI": {"name": "Applied Optoelectronics", "name_zh": "应用光电", "pinyin": "yygd", "market": "US", "sector": "Communications & Optics", "sector_zh": "光通信与网络"},
    "CIEN": {"name": "Ciena Corp.", "name_zh": "Ciena", "pinyin": "cien", "market": "US", "sector": "Communications & Optics", "sector_zh": "光通信与网络"},
    "GLW": {"name": "Corning Inc.", "name_zh": "康宁", "pinyin": "kn", "market": "US", "sector": "Communications & Optics", "sector_zh": "光通信与网络"},
    "VRT": {"name": "Vertiv Holdings", "name_zh": "维谛技术", "pinyin": "wdjs", "market": "US", "sector": "Industrials & Power", "sector_zh": "工业与算力电力"},
    "ETN": {"name": "Eaton Corp.", "name_zh": "伊顿", "pinyin": "yd", "market": "US", "sector": "Industrials & Power", "sector_zh": "工业与算力电力"},
    "NVT": {"name": "nVent Electric", "name_zh": "nVent 电气", "pinyin": "nvt", "market": "US", "sector": "Industrials & Power", "sector_zh": "工业与算力电力"},
    "MOD": {"name": "Modine Manufacturing", "name_zh": "摩丁制造", "pinyin": "mdzz", "market": "US", "sector": "Industrials & Power", "sector_zh": "工业与算力电力"},
    "TT": {"name": "Trane Technologies", "name_zh": "特灵科技", "pinyin": "tlkj", "market": "US", "sector": "Industrials & Power", "sector_zh": "工业与算力电力"},
    "CEG": {"name": "Constellation Energy", "name_zh": "星座能源", "pinyin": "xzny", "market": "US", "sector": "Energy & Utilities", "sector_zh": "电力与能源"},
    "VST": {"name": "Vistra Corp.", "name_zh": "Vistra 电力", "pinyin": "vst", "market": "US", "sector": "Energy & Utilities", "sector_zh": "电力与能源"},
    "CCJ": {"name": "Cameco Corp.", "name_zh": "卡梅科铀业", "pinyin": "kmk", "market": "US", "sector": "Energy & Utilities", "sector_zh": "电力与能源"},
    "OKLO": {"name": "Oklo Inc.", "name_zh": "Oklo 核能", "pinyin": "oklo", "market": "US", "sector": "Energy & Utilities", "sector_zh": "电力与能源"},
    "SMR": {"name": "NuScale Power", "name_zh": "NuScale 小堆", "pinyin": "smr", "market": "US", "sector": "Energy & Utilities", "sector_zh": "电力与能源"},
    "GEV": {"name": "GE Vernova", "name_zh": "GE 能源", "pinyin": "gev", "market": "US", "sector": "Industrials & Power", "sector_zh": "工业与算力电力"},
    "NEE": {"name": "NextEra Energy", "name_zh": "新纪元能源", "pinyin": "xjyny", "market": "US", "sector": "Energy & Utilities", "sector_zh": "电力与能源"},
    "ISRG": {"name": "Intuitive Surgical", "name_zh": "直觉外科", "pinyin": "zjwk", "market": "US", "sector": "Healthcare & Robotics", "sector_zh": "医疗与机器人"},
    "TSLA": {"name": "Tesla Inc.", "name_zh": "特斯拉", "pinyin": "tsl", "market": "US", "sector": "Automotive & Robotics", "sector_zh": "新能源与机器人"},
    "SYM": {"name": "Symbotic Inc.", "name_zh": "Symbotic", "pinyin": "sym", "market": "US", "sector": "Industrials & Power", "sector_zh": "工业与算力电力"},
    "TER": {"name": "Teradyne Inc.", "name_zh": "泰瑞达", "pinyin": "trd", "market": "US", "sector": "Semiconductors", "sector_zh": "半导体"},
    "AVAV": {"name": "AeroVironment", "name_zh": "航空环境", "pinyin": "hkhj", "market": "US", "sector": "Aerospace & Defense", "sector_zh": "航天与防务"},
    "KTOS": {"name": "Kratos Defense", "name_zh": "Kratos 防务", "pinyin": "ktos", "market": "US", "sector": "Aerospace & Defense", "sector_zh": "航天与防务"},
    "JOBY": {"name": "Joby Aviation", "name_zh": "Joby 航空", "pinyin": "joby", "market": "US", "sector": "Aerospace & Defense", "sector_zh": "航天与防务"},
    "ACHR": {"name": "Archer Aviation", "name_zh": "Archer 航空", "pinyin": "achr", "market": "US", "sector": "Aerospace & Defense", "sector_zh": "航天与防务"},
    "EH": {"name": "EHang Holdings", "name_zh": "亿航智能", "pinyin": "yhzn", "market": "US", "sector": "Aerospace & Defense", "sector_zh": "航天与防务"},
    "RKLB": {"name": "Rocket Lab", "name_zh": "火箭实验室", "pinyin": "hjsys", "market": "US", "sector": "Aerospace & Defense", "sector_zh": "航天与防务"},
    "ASTS": {"name": "AST SpaceMobile", "name_zh": "AST 卫星通信", "pinyin": "asts", "market": "US", "sector": "Aerospace & Defense", "sector_zh": "航天与防务"},
    "PL": {"name": "Planet Labs", "name_zh": "Planet Labs", "pinyin": "pl", "market": "US", "sector": "Aerospace & Defense", "sector_zh": "航天与防务"},
    "LUNR": {"name": "Intuitive Machines", "name_zh": "直觉机器", "pinyin": "zjjq", "market": "US", "sector": "Aerospace & Defense", "sector_zh": "航天与防务"},
    "IRDM": {"name": "Iridium Communications", "name_zh": "铱星通信", "pinyin": "yxtx", "market": "US", "sector": "Communications & Optics", "sector_zh": "光通信与网络"},
    "LMT": {"name": "Lockheed Martin", "name_zh": "洛克希德马丁", "pinyin": "lkxdmd", "market": "US", "sector": "Aerospace & Defense", "sector_zh": "航天与防务"},
    "0700.HK": {"name": "Tencent Holdings", "name_zh": "腾讯控股", "pinyin": "txkg", "market": "HK", "sector": "Internet & Media", "sector_zh": "互联网科技"},
    "9988.HK": {"name": "Alibaba Group", "name_zh": "阿里巴巴", "pinyin": "albb", "market": "HK", "sector": "Internet & Media", "sector_zh": "互联网科技"},
    "0981.HK": {"name": "SMIC (HK)", "name_zh": "中芯国际", "pinyin": "zxgj", "market": "HK", "sector": "Semiconductors", "sector_zh": "半导体"},
    "9880.HK": {"name": "UBTECH Robotics", "name_zh": "优必选", "pinyin": "ybx", "market": "HK", "sector": "Healthcare & Robotics", "sector_zh": "医疗与机器人"},
    "600519.SH": {"name": "Kweichow Moutai", "name_zh": "贵州茅台", "pinyin": "gzmt", "market": "CN", "sector": "Consumer Staples", "sector_zh": "消费龙头"},
    "688981.SH": {"name": "SMIC (A)", "name_zh": "中芯国际(A)", "pinyin": "zxgja", "market": "CN", "sector": "Semiconductors", "sector_zh": "半导体"},
    "603986.SH": {"name": "GigaDevice", "name_zh": "兆易创新", "pinyin": "zycx", "market": "CN", "sector": "Semiconductors", "sector_zh": "半导体"},
    "688525.SH": {"name": "BIWIN Storage", "name_zh": "佰维存储", "pinyin": "bwcc", "market": "CN", "sector": "Semiconductors", "sector_zh": "半导体"},
    "300308.SZ": {"name": "Innolight Technology", "name_zh": "中际旭创", "pinyin": "zjxc", "market": "CN", "sector": "Communications & Optics", "sector_zh": "光通信与网络"},
    "300502.SZ": {"name": "Eoptolink", "name_zh": "新易盛", "pinyin": "xys", "market": "CN", "sector": "Communications & Optics", "sector_zh": "光通信与网络"},
    "300394.SZ": {"name": "TFC Optical", "name_zh": "天孚通信", "pinyin": "tftx", "market": "CN", "sector": "Communications & Optics", "sector_zh": "光通信与网络"},
    "002837.SZ": {"name": "Envicool", "name_zh": "英维克", "pinyin": "ywk", "market": "CN", "sector": "Industrials & Power", "sector_zh": "工业与算力电力"},
    "300499.SZ": {"name": "Gaolan", "name_zh": "高澜股份", "pinyin": "glgf", "market": "CN", "sector": "Industrials & Power", "sector_zh": "工业与算力电力"},
    "003816.SZ": {"name": "CGN Power", "name_zh": "中国广核", "pinyin": "zggh", "market": "CN", "sector": "Energy & Utilities", "sector_zh": "电力与能源"},
    "601985.SH": {"name": "China National Nuclear", "name_zh": "中国核电", "pinyin": "zghd", "market": "CN", "sector": "Energy & Utilities", "sector_zh": "电力与能源"},
    "600900.SH": {"name": "China Yangtze Power", "name_zh": "长江电力", "pinyin": "cjdl", "market": "CN", "sector": "Energy & Utilities", "sector_zh": "电力与能源"},
    "300124.SZ": {"name": "Inovance Technology", "name_zh": "汇川技术", "pinyin": "hcjs", "market": "CN", "sector": "Industrials & Power", "sector_zh": "工业与算力电力"},
    "688017.SH": {"name": "Leader Harmonious Drive", "name_zh": "绿的谐波", "pinyin": "ldxb", "market": "CN", "sector": "Industrials & Power", "sector_zh": "工业与算力电力"},
    "688297.SH": {"name": "AVIC Drone", "name_zh": "中无人机", "pinyin": "zwrj", "market": "CN", "sector": "Aerospace & Defense", "sector_zh": "航天与防务"},
    "600118.SH": {"name": "China Spacesat", "name_zh": "中国卫星", "pinyin": "zgwx", "market": "CN", "sector": "Aerospace & Defense", "sector_zh": "航天与防务"},
    "BTC-USDT": {"name": "Bitcoin Spot", "name_zh": "比特币现货", "pinyin": "btb", "market": "CRYPTO", "sector": "Digital Assets", "sector_zh": "数字资产"},
    "ETH-USDT": {"name": "Ethereum Spot", "name_zh": "以太坊现货", "pinyin": "ytf", "market": "CRYPTO", "sector": "Digital Assets", "sector_zh": "数字资产"},
    "SOL-USDT": {"name": "Solana Spot", "name_zh": "Solana 现货", "pinyin": "sol", "market": "CRYPTO", "sector": "Digital Assets", "sector_zh": "数字资产"},
    "^VIX": {"name": "CBOE Volatility Index", "name_zh": "CBOE 波动率指数 (VIX)", "pinyin": "vix", "market": "US", "sector": "Macro Index", "sector_zh": "宏观指数"},
    "^TNX": {"name": "US 10Y Treasury Yield", "name_zh": "美国10年期国债收益率", "pinyin": "us10y", "market": "US", "sector": "Macro Index", "sector_zh": "宏观指数"},
    "^NDX": {"name": "Nasdaq 100 Index", "name_zh": "纳斯达克100指数", "pinyin": "ndx", "market": "US", "sector": "Macro Index", "sector_zh": "宏观指数"},
}

SYMBOL_TO_THEMES: Dict[str, Tuple[str, ...]] = {}
for _theme in CANONICAL_FRONTIER_THEMES:
    _slug = str(_theme["slug"])
    for _sym in _theme["symbols"]:
        SYMBOL_TO_THEMES[_sym] = SYMBOL_TO_THEMES.get(_sym, ()) + (_slug,)

_MARKET_FILTER_ALIASES: Dict[str, str] = {
    "US": "US",
    "US_EQUITY": "US",
    "HK": "HK",
    "HK_EQUITY": "HK",
    "CN": "CN",
    "CN_EQUITY": "CN",
    "A_SHARE": "CN",
    "CRYPTO": "CRYPTO",
    "ALL": "",
    "": "",
}

_REGIME_LABELS_ZH: Dict[Tuple[str, str], str] = {
    ("UPTREND", "LOW_VOL"): "上行趋势 · 低波",
    ("UPTREND", "NORMAL_VOL"): "上行趋势 · 常态波",
    ("UPTREND", "HIGH_VOL"): "上行趋势 · 高波",
    ("RANGE", "LOW_VOL"): "震荡区间 · 低波",
    ("RANGE", "NORMAL_VOL"): "震荡区间 · 常态波",
    ("RANGE", "HIGH_VOL"): "震荡区间 · 高波",
    ("DOWNTREND", "LOW_VOL"): "下行趋势 · 低波",
    ("DOWNTREND", "NORMAL_VOL"): "下行趋势 · 常态波",
    ("DOWNTREND", "HIGH_VOL"): "下行趋势 · 高波",
}

_PRIORITY_ORDER: Dict[str, int] = {"P0": 0, "P1": 1, "P2": 2}
_CANCELLABLE_STATUSES = frozenset({"QUEUED", "RUNNING", "QUEUED_OFFLINE_WAITING_NETWORK"})
_TERMINAL_STATUSES = frozenset({"SUCCEEDED", "FAILED"})
_SCAN_COLUMNS: Tuple[str, ...] = (
    "symbol",
    "session_date",
    "date",
    "bar_start_utc",
    "bar_end_utc",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "closed",
    "source_id",
    "market",
)

# ---------------------------------------------------------------------------
# SQLite FTS5 Offline Global Search Index Helpers (ADR-04)
# ---------------------------------------------------------------------------

FTS5_TABLE_NAME = "v2_global_search_fts"
FTS5_CREATE_TABLE_SQL = (
    "CREATE VIRTUAL TABLE IF NOT EXISTS v2_global_search_fts "
    "USING fts5("
    "entity_type UNINDEXED, "
    "entity_id UNINDEXED, "
    "title, "
    "subtitle, "
    "keywords, "
    "tokenize='unicode61'"
    ")"
)

_CJK_CHAR_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
_FTS5_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
_FTS5_STATE_LOCK = threading.RLock()
_FTS5_SYNC_STATE: Dict[str, Tuple[str, int]] = {}


def _contains_cjk(text_val: str) -> bool:
    return bool(_CJK_CHAR_RE.search(text_val or ""))


def _build_fts5_match_expr(raw_query: str) -> Optional[str]:
    """Build a safe SQLite FTS5 prefix MATCH expression (`\"term\"* ...`) from user input."""
    tokens = _FTS5_TOKEN_RE.findall(str(raw_query or "").lower())
    if not tokens:
        return None
    deduped: List[str] = []
    seen: set[str] = set()
    for tok in tokens:
        clean = tok.replace('"', "").strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        deduped.append(clean)
        if len(deduped) >= 12:
            break
    if not deduped:
        return None
    return " ".join(f'"{tok}"*' for tok in deduped)


def _exec_sqlite(conn: Any, sql: str, params: Any = None) -> Any:
    """Execute SQL on either a SQLAlchemy Connection or raw sqlite3.Connection."""
    if hasattr(conn, "exec_driver_sql"):
        return conn.exec_driver_sql(sql, params) if params is not None else conn.exec_driver_sql(sql)
    return conn.execute(sql, params) if params is not None else conn.execute(sql)


def _exec_sqlite_many(conn: Any, sql: str, rows: Sequence[Tuple[str, str, str, str, str]]) -> None:
    if not rows:
        return
    if hasattr(conn, "exec_driver_sql"):
        conn.exec_driver_sql(sql, list(rows))
    else:
        conn.executemany(sql, list(rows))


def _sqlite_fts5_supported(conn: Any) -> bool:
    try:
        row = _exec_sqlite(conn, "SELECT sqlite_compileoption_used('ENABLE_FTS5')").fetchone()
        return bool(row and int(row[0]) == 1)
    except Exception:
        return False


def _sqlite_table_exists(conn: Any, table_name: str) -> bool:
    try:
        row = _exec_sqlite(
            conn,
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
            (table_name,),
        ).fetchone()
        return row is not None
    except Exception:
        return False


def _fts5_conn_cache_key(conn: Any) -> str:
    try:
        rows = _exec_sqlite(conn, "PRAGMA database_list").fetchall()
        for row in rows:
            if str(row[1]).lower() == "main":
                file_path = str(row[2] or "").strip()
                if file_path:
                    return f"file:{Path(file_path).resolve()}"
    except Exception:
        pass
    return f"mem:{id(conn)}"


def _extract_fts5_rows(
    symbols_docs: Sequence[Mapping[str, Any]],
    theme_docs: Sequence[Mapping[str, Any]],
    strategy_docs: Sequence[Mapping[str, Any]],
    hypothesis_docs: Sequence[Mapping[str, Any]],
    command_docs: Sequence[Mapping[str, Any]],
) -> List[Tuple[str, str, str, str, str]]:
    rows: List[Tuple[str, str, str, str, str]] = []
    groups = (
        ("symbol", symbols_docs),
        ("theme", theme_docs),
        ("strategy", strategy_docs),
        ("hypothesis", hypothesis_docs),
        ("command", command_docs),
    )
    for entity_type, docs in groups:
        for doc in docs:
            rows.append(
                (
                    entity_type,
                    str(doc.get("entity_id") or ""),
                    str(doc.get("title") or ""),
                    str(doc.get("subtitle") or ""),
                    str(doc.get("keywords") or ""),
                )
            )
    return rows


def _compute_fts5_docs_fingerprint(
    symbols_docs: Sequence[Mapping[str, Any]],
    theme_docs: Sequence[Mapping[str, Any]],
    strategy_docs: Sequence[Mapping[str, Any]],
    hypothesis_docs: Sequence[Mapping[str, Any]],
    command_docs: Sequence[Mapping[str, Any]],
) -> str:
    h = hashlib.sha256()
    for etype, eid, title, subtitle, keywords in _extract_fts5_rows(
        symbols_docs,
        theme_docs,
        strategy_docs,
        hypothesis_docs,
        command_docs,
    ):
        h.update(f"{etype}|{eid}|{title}|{subtitle}|{keywords}\n".encode("utf-8"))
    return h.hexdigest()


def _ensure_and_sync_fts5_index(
    conn: Any,
    symbols_docs: Sequence[Mapping[str, Any]],
    theme_docs: Sequence[Mapping[str, Any]],
    strategy_docs: Sequence[Mapping[str, Any]],
    hypothesis_docs: Sequence[Mapping[str, Any]],
    command_docs: Sequence[Mapping[str, Any]],
) -> Dict[str, Any]:
    """Create `v2_global_search_fts` if supported and refresh only when entity fingerprint changes."""
    if not _sqlite_fts5_supported(conn):
        return {
            "ready": False,
            "rebuilt": False,
            "fingerprint": None,
            "indexed_rows": 0,
        }

    fingerprint = _compute_fts5_docs_fingerprint(
        symbols_docs,
        theme_docs,
        strategy_docs,
        hypothesis_docs,
        command_docs,
    )
    cache_key = _fts5_conn_cache_key(conn)
    table_exists = _sqlite_table_exists(conn, FTS5_TABLE_NAME)

    with _FTS5_STATE_LOCK:
        cached = _FTS5_SYNC_STATE.get(cache_key)
        if table_exists and cached is not None and cached[0] == fingerprint:
            return {
                "ready": True,
                "rebuilt": False,
                "fingerprint": fingerprint,
                "indexed_rows": cached[1],
            }

    if not table_exists:
        _exec_sqlite(conn, FTS5_CREATE_TABLE_SQL)

    rows = _extract_fts5_rows(
        symbols_docs,
        theme_docs,
        strategy_docs,
        hypothesis_docs,
        command_docs,
    )
    _exec_sqlite(conn, f"DELETE FROM {FTS5_TABLE_NAME}")
    _exec_sqlite_many(
        conn,
        f"INSERT INTO {FTS5_TABLE_NAME} (entity_type, entity_id, title, subtitle, keywords) "
        "VALUES (?, ?, ?, ?, ?)",
        rows,
    )

    with _FTS5_STATE_LOCK:
        if len(_FTS5_SYNC_STATE) > 256:
            _FTS5_SYNC_STATE.clear()
        _FTS5_SYNC_STATE[cache_key] = (fingerprint, len(rows))

    return {
        "ready": True,
        "rebuilt": True,
        "fingerprint": fingerprint,
        "indexed_rows": len(rows),
    }


def _query_fts5_matches(
    conn: Any,
    match_expr: str,
    *,
    limit: int = 200,
) -> Dict[Tuple[str, str], float]:
    rows = _exec_sqlite(
        conn,
        f"SELECT entity_type, entity_id, bm25({FTS5_TABLE_NAME}) AS score "
        f"FROM {FTS5_TABLE_NAME} "
        f"WHERE {FTS5_TABLE_NAME} MATCH ? "
        "ORDER BY score ASC LIMIT ?",
        (match_expr, int(limit)),
    ).fetchall()
    hits: Dict[Tuple[str, str], float] = {}
    for etype, eid, score in rows:
        key = (str(etype), str(eid))
        val = float(score) if score is not None else 0.0
        if key not in hits or val < hits[key]:
            hits[key] = val
    return hits


def get_fts5_status(target_engine: Optional[Any] = None) -> Dict[str, Any]:
    """Inspect SQLite FTS5 virtual table existence, row count, and sync fingerprint."""
    eng = target_engine
    if eng is None:
        import database

        eng = database.engine

    dialect_name = str(getattr(eng.dialect, "name", "unknown") or "unknown").lower()
    if dialect_name != "sqlite":
        return {
            "dialect": dialect_name,
            "fts5_supported": False,
            "table_name": FTS5_TABLE_NAME,
            "table_exists": False,
            "indexed_rows": 0,
            "fingerprint": None,
            "tokenizer": "unicode61",
        }

    with eng.connect() as conn:
        supported = _sqlite_fts5_supported(conn)
        exists = _sqlite_table_exists(conn, FTS5_TABLE_NAME) if supported else False
        indexed_rows = 0
        if exists:
            row = _exec_sqlite(conn, f"SELECT COUNT(*) FROM {FTS5_TABLE_NAME}").fetchone()
            indexed_rows = int(row[0]) if row and row[0] is not None else 0
        cache_key = _fts5_conn_cache_key(conn)
        with _FTS5_STATE_LOCK:
            cached = _FTS5_SYNC_STATE.get(cache_key)
        return {
            "dialect": dialect_name,
            "fts5_supported": supported,
            "table_name": FTS5_TABLE_NAME,
            "table_exists": exists,
            "indexed_rows": indexed_rows,
            "fingerprint": cached[0] if cached is not None else None,
            "tokenizer": "unicode61",
        }


# ---------------------------------------------------------------------------
# Pure Utility & Objective Indicator Helpers (quant_core.indicators ONLY)
# ---------------------------------------------------------------------------


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _finite_float(val: Any, digits: Optional[int] = None) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return round(num, digits) if digits is not None else num


def _last_finite(series: pd.Series, digits: int = 4) -> Optional[float]:
    if series is None or len(series) == 0:
        return None
    return _finite_float(series.iloc[-1], digits=digits)


def _normalize_market_filter(market: Optional[str]) -> Optional[str]:
    if market is None:
        return None
    key = str(market).strip().upper()
    if not key or key == "ALL":
        return None
    return _MARKET_FILTER_ALIASES.get(key, key)


def _infer_instrument_info(symbol: str, market_hint: Optional[str] = None) -> Dict[str, Any]:
    canon = str(symbol or "").strip().upper()
    curated = INSTRUMENT_METADATA.get(canon)
    if curated is not None:
        return {
            "symbol": canon,
            "name": curated["name"],
            "name_zh": curated["name_zh"],
            "pinyin": curated["pinyin"],
            "market": curated["market"],
            "sector": curated["sector"],
            "sector_zh": curated["sector_zh"],
            "themes": list(SYMBOL_TO_THEMES.get(canon, ())),
        }

    inferred_market = (market_hint or "").strip().upper()
    if not inferred_market:
        try:
            inferred_market = resolve_bar_instrument_meta(canon)["market_code"]
        except Exception:
            inferred_market = "US"

    if inferred_market == "CRYPTO":
        sector, sector_zh = "Digital Assets", "数字资产"
    elif canon.startswith("^"):
        sector, sector_zh = "Macro Index", "宏观指数"
    else:
        sector, sector_zh = "Other Equity", "其他证券"

    return {
        "symbol": canon,
        "name": canon,
        "name_zh": canon,
        "pinyin": canon.lower(),
        "market": inferred_market,
        "sector": sector,
        "sector_zh": sector_zh,
        "themes": list(SYMBOL_TO_THEMES.get(canon, ())),
    }


def _classify_regime_from_frame(
    df: pd.DataFrame,
    *,
    market: str,
    benchmark_symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute strictly causal objective Trend x Volatility regime via quant_core.indicators."""
    n = len(df)
    if n < 20:
        return {
            "code": "UNAVAILABLE",
            "trend": "UNAVAILABLE",
            "volatility": "UNAVAILABLE",
            "label_zh": "本地数据不足（预热期）",
            "benchmark_symbol": benchmark_symbol,
            "as_of_date": str(df["session_date"].iloc[-1]) if n > 0 else None,
            "bars_used": n,
            "evidence": {},
        }

    closes = df["close"].astype(float)
    ema20_s = qind.ema(closes, 20)
    ema50_s = qind.ema(closes, 50)
    atr14_s = qind.atr(df, 14)
    adx_pack = qind.adx(df, 14)
    rsi14_s = qind.rsi(closes, 14)

    close_val = _finite_float(closes.iloc[-1], 4)
    ema20_val = _last_finite(ema20_s, 4)
    ema50_val = _last_finite(ema50_s, 4)
    atr14_val = _last_finite(atr14_s, 4)
    adx14_val = _last_finite(adx_pack["adx"], 2)
    rsi14_val = _last_finite(rsi14_s, 2)
    atr_pct = (
        round((atr14_val / close_val) * 100.0, 2)
        if (atr14_val is not None and close_val is not None and close_val > 0.0)
        else None
    )
    as_of_date = str(df["session_date"].iloc[-1])

    if close_val is None or ema20_val is None:
        return {
            "code": "UNAVAILABLE",
            "trend": "UNAVAILABLE",
            "volatility": "UNAVAILABLE",
            "label_zh": "本地数据不足（预热期）",
            "benchmark_symbol": benchmark_symbol,
            "as_of_date": as_of_date,
            "bars_used": n,
            "evidence": {},
        }

    # Causal trend classification
    if ema50_val is not None:
        if close_val > ema20_val and ema20_val > ema50_val:
            trend = "UPTREND"
        elif close_val < ema20_val and ema20_val < ema50_val:
            trend = "DOWNTREND"
        else:
            trend = "RANGE"
    else:
        ema20_prev = _finite_float(ema20_s.iloc[max(0, n - 6)], 4)
        if ema20_prev is not None and close_val > ema20_val and ema20_val > ema20_prev:
            trend = "UPTREND"
        elif ema20_prev is not None and close_val < ema20_val and ema20_val < ema20_prev:
            trend = "DOWNTREND"
        else:
            trend = "RANGE"

    # Causal volatility classification from Wilder ATR%
    if atr_pct is None:
        volatility = "UNAVAILABLE"
    else:
        high_th, low_th = (5.5, 2.2) if market == "CRYPTO" else (3.2, 1.2)
        if atr_pct >= high_th:
            volatility = "HIGH_VOL"
        elif atr_pct <= low_th:
            volatility = "LOW_VOL"
        else:
            volatility = "NORMAL_VOL"

    code = f"{trend}_{volatility}" if volatility != "UNAVAILABLE" else f"{trend}_UNAVAILABLE"
    label_zh = _REGIME_LABELS_ZH.get((trend, volatility), f"{trend} · {volatility}")

    return {
        "code": code,
        "trend": trend,
        "volatility": volatility,
        "label_zh": label_zh,
        "benchmark_symbol": benchmark_symbol,
        "as_of_date": as_of_date,
        "bars_used": n,
        "evidence": {
            "close": close_val,
            "ema20": ema20_val,
            "ema50": ema50_val,
            "adx14": adx14_val,
            "atr_pct": atr_pct,
            "rsi14": rsi14_val,
        },
    }


def _analyze_closed_bars(
    bars: Sequence[Mapping[str, Any]],
    *,
    symbol: str,
    market: str,
) -> Dict[str, Any]:
    """Compute strictly causal closed-bar metrics, regime, and deterministic rule matches."""
    closed_rows: List[Dict[str, Any]] = []
    for row in bars:
        if row.get("closed") is False or row.get("is_closed") is False:
            continue
        o = _finite_float(row.get("open"))
        h = _finite_float(row.get("high"))
        lo = _finite_float(row.get("low"))
        c = _finite_float(row.get("close"))
        v = _finite_float(row.get("volume"))
        if o is None or h is None or lo is None or c is None or c <= 0.0:
            continue
        session_d = str(row.get("session_date") or row.get("date") or "")[:10]
        sort_key = str(row.get("bar_start_utc") or session_d)
        closed_rows.append(
            {
                "sort_key": sort_key,
                "session_date": session_d,
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "volume": max(0.0, v if v is not None else 0.0),
                "source_id": str(row.get("source_id") or "local_parquet"),
            }
        )

    closed_rows.sort(key=lambda r: r["sort_key"])
    n = len(closed_rows)
    if n == 0:
        return {
            "bars_count": 0,
            "as_of_date": None,
            "source_id": None,
            "price": None,
            "prev_close": None,
            "change_pct": None,
            "ret_5d_pct": None,
            "ret_20d_pct": None,
            "volume_ratio": None,
            "rsi14": None,
            "atr_pct": None,
            "ema20": None,
            "ema50": None,
            "adx14": None,
            "sparkline": [],
            "regime": {
                "code": "UNAVAILABLE",
                "trend": "UNAVAILABLE",
                "volatility": "UNAVAILABLE",
                "label_zh": "本地数据不足",
                "benchmark_symbol": None,
                "as_of_date": None,
                "bars_used": 0,
                "evidence": {},
            },
            "strategy_signals": [],
            "breakout_triggered": False,
            "squeeze_released": False,
        }

    df = pd.DataFrame(closed_rows)
    closes = df["close"].astype(float)
    price = _finite_float(closes.iloc[-1], 4)
    prev_close = _finite_float(closes.iloc[-2], 4) if n >= 2 else None
    change_pct = (
        round(((price - prev_close) / prev_close) * 100.0, 2)
        if (price is not None and prev_close is not None and prev_close > 0.0)
        else None
    )
    ret_5d_pct = (
        round(((price / float(closes.iloc[-6])) - 1.0) * 100.0, 2)
        if (price is not None and n >= 6 and float(closes.iloc[-6]) > 0.0)
        else None
    )
    ret_20d_pct = (
        round(((price / float(closes.iloc[-21])) - 1.0) * 100.0, 2)
        if (price is not None and n >= 21 and float(closes.iloc[-21]) > 0.0)
        else None
    )

    sparkline = [round(float(x), 4) for x in closes.iloc[-16:].tolist()]
    as_of_date = closed_rows[-1]["session_date"] or None
    source_id = closed_rows[-1]["source_id"]

    # Compute indicators strictly from quant_core.indicators (honest None during warmup)
    rsi14 = _last_finite(qind.rsi(closes, 14), 2) if n >= 15 else None
    atr14 = _last_finite(qind.atr(df, 14), 4) if n >= 14 else None
    atr_pct = (
        round((atr14 / price) * 100.0, 2)
        if (atr14 is not None and price is not None and price > 0.0)
        else None
    )
    ema20 = _last_finite(qind.ema(closes, 20), 4) if n >= 20 else None
    ema50 = _last_finite(qind.ema(closes, 50), 4) if n >= 50 else None
    adx14 = _last_finite(qind.adx(df, 14)["adx"], 2) if n >= 28 else None

    vol_ratio: Optional[float] = None
    if n >= 10 and float(df["volume"].iloc[-1]) > 0.0:
        vol_ratio = _last_finite(qind.volume_ratio(df, short_win=1, long_win=20), 2)

    cmf20 = _last_finite(qind.cmf(df, 20), 4) if (n >= 20 and float(df["volume"].iloc[-1]) > 0.0) else None
    donchian_upper = _last_finite(qind.donchian_channel(df, 20)["upper"], 4) if n >= 21 else None

    squeeze_released = False
    if n >= 21:
        sq = qind.ttm_squeeze(df, bb_len=20, bb_mult=2.0, kc_len=20, kc_mult=1.5)
        squeeze_released = bool(sq["squeeze_release"].iloc[-1])

    breakout_triggered = bool(
        donchian_upper is not None
        and price is not None
        and price > donchian_upper
    )

    regime = _classify_regime_from_frame(df, market=market, benchmark_symbol=None)

    # Objective deterministic strategy rule matches (ZERO subjective scores)
    strategy_signals: List[Dict[str, Any]] = []
    if (
        price is not None
        and ema20 is not None
        and ema50 is not None
        and price > ema20 > ema50
        and adx14 is not None
        and adx14 >= 20.0
    ):
        strategy_signals.append(
            {
                "family_id": "trend_following",
                "family_name_zh": "趋势跟踪",
                "direction": "LONG",
                "classification": "RESEARCH_OBSERVE",
                "rule_summary": f"Close > EMA20 > EMA50 且 Wilder ADX14={adx14:.1f} >= 20",
                "bar_date": as_of_date,
            }
        )

    if (
        ret_5d_pct is not None
        and ret_5d_pct >= 2.0
        and vol_ratio is not None
        and vol_ratio >= 1.15
        and rsi14 is not None
        and rsi14 <= 78.0
    ):
        strategy_signals.append(
            {
                "family_id": "short_term_momentum",
                "family_name_zh": "短线动量",
                "direction": "LONG",
                "classification": "RESEARCH_OBSERVE",
                "rule_summary": f"5D收益 +{ret_5d_pct:.2f}% · 量比 {vol_ratio:.2f}x · RSI14={rsi14:.1f}",
                "bar_date": as_of_date,
            }
        )

    if (
        rsi14 is not None
        and rsi14 <= 34.0
        and (ema50 is None or (price is not None and price >= ema50 * 0.92))
    ):
        strategy_signals.append(
            {
                "family_id": "mean_reversion",
                "family_name_zh": "均值回归",
                "direction": "LONG",
                "classification": "RESEARCH_OBSERVE",
                "rule_summary": f"Wilder RSI14={rsi14:.1f} <= 34（顺趋势均值回归观察）",
                "bar_date": as_of_date,
            }
        )

    if squeeze_released or (breakout_triggered and (vol_ratio is None or vol_ratio >= 1.15)):
        reason = (
            "TTM 波动率挤压释放"
            if squeeze_released
            else f"收盘突破 20D 唐奇安上轨 ({donchian_upper:.2f})"
        )
        strategy_signals.append(
            {
                "family_id": "volatility_breakout",
                "family_name_zh": "波动率突破",
                "direction": "LONG",
                "classification": "RESEARCH_OBSERVE",
                "rule_summary": reason,
                "bar_date": as_of_date,
            }
        )

    if vol_ratio is not None and vol_ratio >= 1.5 and cmf20 is not None and cmf20 > 0.05:
        strategy_signals.append(
            {
                "family_id": "volume_orderflow",
                "family_name_zh": "量价与订单流",
                "direction": "LONG",
                "classification": "RESEARCH_OBSERVE",
                "rule_summary": f"量比 {vol_ratio:.2f}x 且 CMF20={cmf20:.2f} > 0.05 (BAR_PROXY)",
                "bar_date": as_of_date,
            }
        )

    return {
        "bars_count": n,
        "as_of_date": as_of_date,
        "source_id": source_id,
        "price": price,
        "prev_close": prev_close,
        "change_pct": change_pct,
        "ret_5d_pct": ret_5d_pct,
        "ret_20d_pct": ret_20d_pct,
        "volume_ratio": vol_ratio,
        "rsi14": rsi14,
        "atr_pct": atr_pct,
        "ema20": ema20,
        "ema50": ema50,
        "adx14": adx14,
        "sparkline": sparkline,
        "regime": regime,
        "strategy_signals": strategy_signals,
        "breakout_triggered": breakout_triggered,
        "squeeze_released": squeeze_released,
    }


# ---------------------------------------------------------------------------
# V2 Workbench Service
# ---------------------------------------------------------------------------


class V2WorkbenchService:
    """Offline-first service powering QuantPilot AI 2.0 Workbench & Data Manager APIs."""

    def __init__(
        self,
        *,
        market_store: Optional[LocalMarketStore] = None,
        session_factory: Optional[Callable[[], Session]] = None,
        engine: Optional[Any] = None,
        job_manager: Optional[Any] = None,
    ) -> None:
        self._market_store = market_store
        self._session_factory = session_factory
        self._engine = engine
        self._job_manager = job_manager
        self.storage_cache = TtlStatusCache(self._collect_storage, ttl_seconds=15)
        self.data_health = DataHealth(self._get_store, self._open_session)
        self._search_cache_lock = threading.RLock()
        self._search_quote_cache: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        self._fts5_ready_engine_id: Optional[int] = None
        self._fts5_ready_fingerprint: Optional[str] = None

    def get_fts5_status(self) -> Dict[str, Any]:
        """Return SQLite FTS5 index status for this workbench service's bound engine."""
        return get_fts5_status(self._get_engine())

    def _get_store(self) -> LocalMarketStore:
        return self._market_store if self._market_store is not None else local_market_store

    def _get_engine(self) -> Any:
        if self._engine is not None:
            return self._engine
        import database

        return database.engine

    def _open_session(self) -> Session:
        if self._session_factory is not None:
            return self._session_factory()
        import database

        return database.SessionLocal()

    def _get_job_manager(self) -> Any:
        return self._job_manager if self._job_manager is not None else local_job_manager

    def _existing_tables(self) -> set[str]:
        eng = self._get_engine()
        try:
            if getattr(eng.dialect, "name", "") == "sqlite":
                with eng.connect() as conn:
                    rows = conn.execute(
                        text("SELECT name FROM sqlite_master WHERE type='table'")
                    ).fetchall()
                return {str(r[0]) for r in rows}
            return set(sa_inspect(eng).get_table_names())
        except Exception as exc:
            logger.debug("Table inspection skipped: %s", exc)
            return set()

    def _ensure_jobs_table(self) -> None:
        eng = self._get_engine()
        LocalResearchJob.__table__.create(bind=eng, checkfirst=True)

    def _discover_local_manifest_entries(
        self,
        interval: str = "1d",
        *,
        tables: Optional[set[str]] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """Read latest local ParquetSnapshotManifest metadata keyed by canonical symbol."""
        existing = tables if tables is not None else self._existing_tables()
        if "parquet_snapshot_manifests" not in existing:
            return {}
        db = self._open_session()
        try:
            rows = (
                db.query(ParquetSnapshotManifest)
                .filter(
                    ParquetSnapshotManifest.interval == interval,
                    ParquetSnapshotManifest.is_latest.is_(True),
                )
                .order_by(ParquetSnapshotManifest.id.desc())
                .all()
            )
            out: Dict[str, Dict[str, Any]] = {}
            for row in rows:
                sym = str(row.symbol or "").strip().upper()
                if not sym or sym in out:
                    continue
                part_files: List[str] = []
                try:
                    part_files = list(json.loads(row.partition_files_json or "[]"))
                except Exception:
                    part_files = []
                out[sym] = {
                    "symbol": sym,
                    "market": str(row.market or "US").upper(),
                    "source_id": str(row.source_id or "local_parquet"),
                    "snapshot_sha256": str(row.snapshot_sha256 or ""),
                    "row_count": int(row.row_count or 0),
                    "bar_end_utc": row.bar_end_utc,
                    "partition_files": part_files,
                    "immutable_snapshot_relpath": row.immutable_snapshot_relpath,
                }
            return out
        finally:
            db.close()

    def _load_closed_bars_map(
        self,
        symbols: Sequence[str],
        *,
        timeframe: str = "1d",
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Batch-load closed bars for `symbols` from LocalMarketStore using Polars pushdown."""
        cleaned: List[str] = []
        seen: set[str] = set()
        for s in symbols:
            tok = str(s or "").strip().upper()
            if not tok or tok in seen:
                continue
            try:
                canon = resolve_symbol_identity(tok)["canonical"]
            except InvalidSymbolError:
                continue
            if canon not in seen:
                seen.add(canon)
                cleaned.append(canon)
        if not cleaned:
            return {}

        store = self._get_store()
        bars_map: Dict[str, List[Dict[str, Any]]] = {}
        try:
            for chunk in store.scan_symbols_chunked(
                cleaned,
                timeframe=timeframe,
                chunk_size=100,
                adjustment=None,
                source_id=None,
                columns=_SCAN_COLUMNS,
                closed_only=True,
                include_user_imported=True,
                as_polars=False,
            ):
                for sym, rows in (chunk.get("bars_by_symbol") or {}).items():
                    if rows:
                        bars_map[str(sym).upper()] = list(rows)
        except Exception as exc:
            logger.warning("LocalMarketStore chunked scan failed: %s", exc)
        return bars_map

    def _quick_last_price_for_symbol(
        self,
        symbol: str,
        manifest_entry: Mapping[str, Any],
    ) -> Dict[str, Optional[float | str]]:
        """Fast cached lookup of latest closed price & 1-bar change_pct for <=15ms search."""
        store = self._get_store()
        root = store.resolve_parquet_root()
        sha = str(manifest_entry.get("snapshot_sha256") or "")
        cache_key = (str(root), symbol, sha)
        with self._search_cache_lock:
            cached = self._search_quote_cache.get(cache_key)
            if cached is not None:
                return dict(cached)

        part_files = list(manifest_entry.get("partition_files") or [])
        target_files: List[Path] = []
        for rel in sorted(part_files):
            p = root / rel
            if p.is_file():
                target_files.append(p)
        if not target_files and manifest_entry.get("immutable_snapshot_relpath"):
            imm = root / str(manifest_entry["immutable_snapshot_relpath"])
            if imm.is_file():
                target_files.append(imm)

        # Read at most the last 2 year partitions (always covers the last 2 closed bars)
        if len(target_files) > 2:
            target_files = target_files[-2:]

        result: Dict[str, Optional[float | str]] = {
            "price": None,
            "change_pct": None,
            "as_of_date": None,
        }
        if target_files:
            try:
                rows = store._polars_select(
                    target_files,
                    columns=["session_date", "close", "closed"],
                )
                closed = [
                    r
                    for r in rows
                    if r.get("closed") is not False and _finite_float(r.get("close")) is not None
                ]
                if closed:
                    last_c = _finite_float(closed[-1]["close"], 4)
                    prev_c = _finite_float(closed[-2]["close"], 4) if len(closed) >= 2 else None
                    chg = (
                        round(((last_c - prev_c) / prev_c) * 100.0, 2)
                        if (last_c is not None and prev_c is not None and prev_c > 0.0)
                        else None
                    )
                    result = {
                        "price": last_c,
                        "change_pct": chg,
                        "as_of_date": str(closed[-1].get("session_date") or "")[:10] or None,
                    }
            except Exception as exc:
                logger.debug("Quick price lookup failed for %s: %s", symbol, exc)

        with self._search_cache_lock:
            if len(self._search_quote_cache) > 2048:
                self._search_quote_cache.clear()
            self._search_quote_cache[cache_key] = dict(result)
        return result

    # -----------------------------------------------------------------------
    # Endpoint 1: GET /api/v2/today/brief
    # -----------------------------------------------------------------------

    def _build_macro_pulse(
        self,
        bars_map: Mapping[str, List[Dict[str, Any]]],
    ) -> List[Dict[str, Any]]:
        specs = (
            ("SPY", ("SPY",), "S&P 500 (SPY)", "标普 500 ETF"),
            ("QQQ", ("QQQ", "^NDX"), "Nasdaq 100 (QQQ)", "纳指 100"),
            ("VIX", ("^VIX", "VIX"), "CBOE VIX", "恐慌指数 VIX"),
            ("US10Y", ("^TNX", "US10Y"), "US 10Y Yield", "美债 10Y 收益率"),
        )
        pulse: List[Dict[str, Any]] = []
        for key, candidates, label, label_zh in specs:
            chosen_sym: Optional[str] = None
            chosen_bars: List[Dict[str, Any]] = []
            for cand in candidates:
                if bars_map.get(cand):
                    chosen_sym = cand
                    chosen_bars = bars_map[cand]
                    break

            if not chosen_bars or chosen_sym is None:
                pulse.append(
                    {
                        "key": key,
                        "symbol": candidates[0],
                        "label": label,
                        "label_zh": label_zh,
                        "value": None,
                        "change_pct": None,
                        "sparkline": [],
                        "source": "UNAVAILABLE_LOCAL",
                        "status": "UNAVAILABLE_LOCAL",
                        "as_of_date": None,
                        "is_live": False,
                    }
                )
                continue

            stats = _analyze_closed_bars(chosen_bars, symbol=chosen_sym, market="US")
            pulse.append(
                {
                    "key": key,
                    "symbol": chosen_sym,
                    "label": label,
                    "label_zh": label_zh,
                    "value": stats["price"],
                    "change_pct": stats["change_pct"],
                    "sparkline": stats["sparkline"],
                    "source": stats["source_id"] or "local_parquet",
                    "status": "OK" if stats["price"] is not None else "UNAVAILABLE_LOCAL",
                    "as_of_date": stats["as_of_date"],
                    "is_live": False,
                }
            )
        return pulse

    def _build_ledger_summary(self, tables: set[str]) -> Dict[str, Any]:
        """Strict per-book non-aggregated ledger summary (zero cross-book sums)."""

        def _empty_book(book_type: str) -> Dict[str, Any]:
            return {
                "book_type": book_type,
                "account_count": 0,
                "total_equity": None,
                "available_cash": None,
                "holdings_value": None,
                "unrealized_pnl": None,
                "currency": "USD",
                "status": "EMPTY",
                "live_execution_locked_off": True,
            }

        local_paper = _empty_book("LOCAL_PAPER")
        manual_imported = _empty_book("MANUAL_IMPORTED")
        broker_readonly = _empty_book("BROKER_READONLY")

        if "broker_accounts" not in tables:
            return {
                "live_execution_locked_off": True,
                "cross_book_sum_forbidden": True,
                "local_paper": local_paper,
                "manual_imported": manual_imported,
                "broker_readonly": broker_readonly,
            }

        from models.trading import AccountSnapshot, BrokerAccount

        db = self._open_session()
        try:
            accounts = db.query(BrokerAccount).order_by(BrokerAccount.id.asc()).all()
            latest_snaps: Dict[int, AccountSnapshot] = {}
            if "account_snapshots" in tables and accounts:
                acct_ids = [int(a.id) for a in accounts]
                snaps = (
                    db.query(AccountSnapshot)
                    .filter(AccountSnapshot.account_id.in_(acct_ids))
                    .order_by(AccountSnapshot.id.asc())
                    .all()
                )
                for snap in snaps:
                    latest_snaps[int(snap.account_id)] = snap

            buckets: Dict[str, List[Tuple[BrokerAccount, Optional[AccountSnapshot]]]] = {
                "local_paper": [],
                "manual_imported": [],
                "broker_readonly": [],
            }
            for acct in accounts:
                broker_key = str(acct.broker or "").strip().lower()
                access_key = str(acct.access_mode or "").strip().upper()
                snap = latest_snaps.get(int(acct.id))
                if broker_key == "local_paper":
                    buckets["local_paper"].append((acct, snap))
                elif broker_key == "manual_imported" or access_key == "MANUAL_LEDGER":
                    buckets["manual_imported"].append((acct, snap))
                else:
                    buckets["broker_readonly"].append((acct, snap))

            def _summarize_bucket(book_type: str, items: List[Tuple[BrokerAccount, Optional[AccountSnapshot]]]) -> Dict[str, Any]:
                if not items:
                    return _empty_book(book_type)
                with_snaps = [snap for _, snap in items if snap is not None]
                currencies = {str(s.base_currency or "USD").upper() for s in with_snaps}
                # Only sum within the SAME book AND same base currency; mixed currencies stay honest None
                if with_snaps and len(currencies) == 1:
                    ccy = next(iter(currencies))
                    total_eq = round(sum(float(s.total_equity or 0.0) for s in with_snaps), 2)
                    avail_cash = round(sum(float(s.available_cash or 0.0) for s in with_snaps), 2)
                    hold_val = round(sum(float(s.holdings_value or 0.0) for s in with_snaps), 2)
                    upnl = round(sum(float(s.unrealized_pnl or 0.0) for s in with_snaps), 2)
                else:
                    ccy = next(iter(currencies)) if len(currencies) == 1 else "MULTI"
                    total_eq = None
                    avail_cash = None
                    hold_val = None
                    upnl = None

                return {
                    "book_type": book_type,
                    "account_count": len(items),
                    "total_equity": total_eq,
                    "available_cash": avail_cash,
                    "holdings_value": hold_val,
                    "unrealized_pnl": upnl,
                    "currency": ccy,
                    "status": "ACTIVE" if with_snaps else "NO_SNAPSHOT",
                    "live_execution_locked_off": True,
                }

            local_paper = _summarize_bucket("LOCAL_PAPER", buckets["local_paper"])
            manual_imported = _summarize_bucket("MANUAL_IMPORTED", buckets["manual_imported"])
            broker_readonly = _summarize_bucket("BROKER_READONLY", buckets["broker_readonly"])
        finally:
            db.close()

        return {
            "live_execution_locked_off": True,
            "cross_book_sum_forbidden": True,
            "local_paper": local_paper,
            "manual_imported": manual_imported,
            "broker_readonly": broker_readonly,
        }

    def _build_strategy_health(self, tables: set[str]) -> Dict[str, Any]:
        validated_count = 0
        eliminated_count = 0
        revoked_count = 0
        active_local_jobs = 0
        running_jobs = 0
        queued_offline_jobs = 0

        db = self._open_session()
        try:
            if "strategy_versions" in tables:
                from models.strategy_registry import StrategyVersion

                validated_count += int(
                    db.query(StrategyVersion)
                    .filter(
                        StrategyVersion.lifecycle_state.in_(
                            ("VALIDATED", "SHADOW_RUNNING", "SHADOW_PASSED", "APPROVED_LIVE")
                        )
                    )
                    .count()
                )
                revoked_count += int(
                    db.query(StrategyVersion)
                    .filter(StrategyVersion.lifecycle_state.in_(("PAUSED_DRIFT", "RETIRED")))
                    .count()
                )

            if "engine_strategy_versions" in tables:
                from models.engine_models import EngineStrategyVersion

                validated_count += int(
                    db.query(EngineStrategyVersion)
                    .filter(
                        EngineStrategyVersion.is_archived.is_(False),
                        EngineStrategyVersion.verdict == "PASS",
                        EngineStrategyVersion.lifecycle_status != "RETIRED",
                    )
                    .count()
                )
                eliminated_count += int(
                    db.query(EngineStrategyVersion)
                    .filter(EngineStrategyVersion.verdict == "REJECT")
                    .count()
                )
                revoked_count += int(
                    db.query(EngineStrategyVersion)
                    .filter(EngineStrategyVersion.lifecycle_status == "RETIRED")
                    .count()
                )

            if "strategy_experiments" in tables:
                from models.strategy_registry import StrategyExperiment

                eliminated_count += int(
                    db.query(StrategyExperiment)
                    .filter(StrategyExperiment.status == "ELIMINATED")
                    .count()
                )

            if "strategy_validations" in tables:
                from models.strategy_registry import StrategyValidationReport

                eliminated_count += int(
                    db.query(StrategyValidationReport)
                    .filter(
                        StrategyValidationReport.overall_status.in_(
                            ("REJECTED", "HOLDOUT_CONTAMINATED")
                        )
                    )
                    .count()
                )

            if "strategy_approvals" in tables:
                from models.strategy_registry import StrategyApproval

                revoked_count += int(
                    db.query(StrategyApproval)
                    .filter(StrategyApproval.revoked_at.is_not(None))
                    .count()
                )

            if "retirement_obituaries" in tables:
                cnt_row = db.execute(text("SELECT COUNT(*) FROM retirement_obituaries")).fetchone()
                if cnt_row and cnt_row[0]:
                    eliminated_count += int(cnt_row[0])

            if "local_research_jobs" in tables:
                active_local_jobs = int(
                    db.query(LocalResearchJob)
                    .filter(LocalResearchJob.status.in_(tuple(_CANCELLABLE_STATUSES)))
                    .count()
                )
                running_jobs = int(
                    db.query(LocalResearchJob)
                    .filter(LocalResearchJob.status == "RUNNING")
                    .count()
                )
                queued_offline_jobs = int(
                    db.query(LocalResearchJob)
                    .filter(LocalResearchJob.status == "QUEUED_OFFLINE_WAITING_NETWORK")
                    .count()
                )
        finally:
            db.close()

        return {
            "validated_count": validated_count,
            "total_families": len(CANONICAL_STRATEGY_FAMILIES),
            "eliminated_count": eliminated_count,
            "revoked_count": revoked_count,
            "active_local_jobs": active_local_jobs,
            "running_jobs": running_jobs,
            "queued_offline_jobs": queued_offline_jobs,
        }

    def _collect_db_deltas(
        self,
        tables: set[str],
        latest_prices: Mapping[str, Optional[float]],
    ) -> List[Dict[str, Any]]:
        deltas: List[Dict[str, Any]] = []
        db = self._open_session()
        try:
            if "engine_formal_signals" in tables:
                from models.engine_models import EngineFormalSignal

                rows = (
                    db.query(EngineFormalSignal)
                    .filter(EngineFormalSignal.opportunity_status.in_(("NEW", "ACTIVE")))
                    .order_by(EngineFormalSignal.id.desc())
                    .limit(12)
                    .all()
                )
                for sig in rows:
                    is_risk = str(sig.action or "").upper() == "RISK_STOP"
                    sym = str(sig.symbol or "").upper()
                    deltas.append(
                        {
                            "id": f"delta:formal_signal:{sig.signal_uid}",
                            "priority": "P0" if is_risk else "P1",
                            "category": "RISK_STOP" if is_risk else "FORMAL_SIGNAL",
                            "symbol": sym,
                            "title": f"{sym} · {sig.strategy_name_zh} ({sig.action})",
                            "summary": str(sig.reason_zh or f"{sig.classification} · {sig.timeframe} @ {sig.bar_date}"),
                            "target_workspace": f"/stock/{sym}?rightTab=strategy",
                            "read": False,
                            "as_of_date": str(sig.bar_date or "")[:10] or None,
                        }
                    )

            if "trade_plans" in tables:
                from models.signal import TradePlan

                plans = (
                    db.query(TradePlan)
                    .filter(TradePlan.status.in_(("PENDING", "EXPIRED")))
                    .order_by(TradePlan.id.desc())
                    .limit(12)
                    .all()
                )
                for plan in plans:
                    sym = str(plan.symbol or "").upper()
                    cur_px = latest_prices.get(sym)
                    if str(plan.status).upper() == "EXPIRED":
                        deltas.append(
                            {
                                "id": f"delta:plan_expired:{plan.id}",
                                "priority": "P1",
                                "category": "PLAN_EXPIRED",
                                "symbol": sym,
                                "title": f"{sym} 交易计划已到期",
                                "summary": f"原计划入场 {plan.entry_price:.2f} / 止损 {plan.stop_loss:.2f} 已过期，需复盘归档。",
                                "target_workspace": f"/stock/{sym}?rightTab=plan&plan_id={plan.id}",
                                "read": False,
                                "as_of_date": plan.expiry_date,
                            }
                        )
                    elif cur_px is not None:
                        if str(plan.side or "BUY").upper() == "BUY" and cur_px <= float(plan.stop_loss):
                            deltas.append(
                                {
                                    "id": f"delta:plan_stop:{plan.id}",
                                    "priority": "P0",
                                    "category": "PLAN_INVALIDATION",
                                    "symbol": sym,
                                    "title": f"{sym} 跌破计划止损 ({plan.stop_loss:.2f})",
                                    "summary": f"最新收盘价 {cur_px:.2f} <= 止损位 {plan.stop_loss:.2f}，触发计划失效核验。",
                                    "target_workspace": f"/stock/{sym}?rightTab=plan&plan_id={plan.id}",
                                    "read": False,
                                    "as_of_date": None,
                                }
                            )
                        elif str(plan.side or "BUY").upper() == "BUY" and cur_px >= float(plan.target_1):
                            deltas.append(
                                {
                                    "id": f"delta:plan_tp1:{plan.id}",
                                    "priority": "P0",
                                    "category": "PLAN_TARGET_HIT",
                                    "symbol": sym,
                                    "title": f"{sym} 触及计划目标位 T1 ({plan.target_1:.2f})",
                                    "summary": f"最新收盘价 {cur_px:.2f} >= T1 {plan.target_1:.2f}，请核验兑现或移动止损。",
                                    "target_workspace": f"/stock/{sym}?rightTab=plan&plan_id={plan.id}",
                                    "read": False,
                                    "as_of_date": None,
                                }
                            )

            if "strategy_drift_events" in tables:
                from models.strategy_registry import StrategyDriftEvent

                drifts = (
                    db.query(StrategyDriftEvent)
                    .filter(StrategyDriftEvent.severity.in_(("CRITICAL_AUTO_PAUSED", "WARN")))
                    .order_by(StrategyDriftEvent.id.desc())
                    .limit(6)
                    .all()
                )
                for ev in drifts:
                    is_crit = str(ev.severity).upper() == "CRITICAL_AUTO_PAUSED"
                    deltas.append(
                        {
                            "id": f"delta:drift:{ev.id}",
                            "priority": "P0" if is_crit else "P1",
                            "category": "STRATEGY_DRIFT",
                            "symbol": str(ev.symbol or "").upper() or None,
                            "title": f"策略漂移告警 · {ev.strategy_id} ({ev.severity})",
                            "summary": str(ev.detail_zh or "前向表现偏离历史样本外基线"),
                            "target_workspace": "/strategy",
                            "read": False,
                            "as_of_date": ev.created_at.strftime("%Y-%m-%d") if ev.created_at else None,
                        }
                    )

            if "strategy_validations" in tables:
                from models.strategy_registry import StrategyValidationReport

                rejected_vals = (
                    db.query(StrategyValidationReport)
                    .filter(
                        StrategyValidationReport.overall_status.in_(
                            ("REJECTED", "HOLDOUT_CONTAMINATED")
                        )
                    )
                    .order_by(StrategyValidationReport.id.desc())
                    .limit(4)
                    .all()
                )
                for rep in rejected_vals:
                    deltas.append(
                        {
                            "id": f"delta:validation:{rep.id}",
                            "priority": "P1",
                            "category": "VALIDATION_REJECTED",
                            "symbol": str(rep.symbol or "").upper() or None,
                            "title": f"策略验证未通过 · {rep.strategy_id} ({rep.overall_status})",
                            "summary": str(rep.recommendation_zh or f"已拦截正式上线（通过阶段 {rep.passed_stages_count}/12）"),
                            "target_workspace": "/strategy",
                            "read": False,
                            "as_of_date": rep.created_at.strftime("%Y-%m-%d") if rep.created_at else None,
                        }
                    )

            if "trade_signals" in tables:
                from models.signal import TradeSignal

                t_sigs = (
                    db.query(TradeSignal)
                    .filter(TradeSignal.status == "ACTIVE")
                    .order_by(TradeSignal.id.desc())
                    .limit(6)
                    .all()
                )
                for ts in t_sigs:
                    sym = str(ts.symbol or "").upper()
                    is_exit = str(ts.signal_type or "").upper() == "RISK_EXIT"
                    deltas.append(
                        {
                            "id": f"delta:trade_signal:{ts.id}",
                            "priority": "P0" if is_exit else "P1",
                            "category": "RISK_EXIT" if is_exit else "OPPORTUNITY_SIGNAL",
                            "symbol": sym,
                            "title": str(ts.title or f"{sym} · {ts.signal_type}"),
                            "summary": str(ts.rationale or "")[:240],
                            "target_workspace": f"/stock/{sym}?rightTab=strategy",
                            "read": False,
                            "as_of_date": ts.created_at.strftime("%Y-%m-%d") if ts.created_at else None,
                        }
                    )

            if "investment_hypotheses" in tables:
                col_rows = db.execute(text("PRAGMA table_info(investment_hypotheses)")).fetchall()
                col_names = {str(r[1]) for r in col_rows}
                id_col = "hypothesis_id" if "hypothesis_id" in col_names else "id"
                thesis_col = "thesis_markdown" if "thesis_markdown" in col_names else "thesis_text"
                date_col = "expires_at_utc" if "expires_at_utc" in col_names else "created_at_utc"
                rows = db.execute(
                    text(
                        f"SELECT {id_col}, symbol, status, {thesis_col}, {date_col} "
                        "FROM investment_hypotheses "
                        "WHERE status IN ('INVALIDATED', 'WARNING', 'EXPIRED') "
                        "ORDER BY created_at_utc DESC LIMIT 6"
                    )
                ).fetchall()
                for h_id, h_sym, h_status, h_thesis, h_exp in rows:
                    sym = str(h_sym or "").upper()
                    st = str(h_status or "").upper()
                    deltas.append(
                        {
                            "id": f"delta:hypothesis:{h_id}",
                            "priority": "P0" if st == "INVALIDATED" else "P1",
                            "category": "HYPOTHESIS_ALERT",
                            "symbol": sym,
                            "title": f"{sym} 投资假设状态变更 ({st})",
                            "summary": str(h_thesis or "")[:180],
                            "target_workspace": f"/stock/{sym}?rightTab=plan&hypothesis_id={h_id}",
                            "read": False,
                            "as_of_date": str(h_exp or "")[:10] or None,
                        }
                    )
        finally:
            db.close()

        return deltas

    def get_today_brief(self) -> Dict[str, Any]:
        """Build Delta-First Morning Brief strictly from local closed bars and SQLite DB."""
        tables = self._existing_tables()
        local_manifests = self._discover_local_manifest_entries(interval="1d")

        # Combine default core watch universe + local Parquet symbols + macro probes
        probe_symbols: List[str] = list(DEFAULT_CORE_WATCH_UNIVERSE)
        for sym in sorted(local_manifests.keys()):
            if sym not in probe_symbols:
                probe_symbols.append(sym)
        for macro_sym in ("^VIX", "VIX", "^TNX", "US10Y", "^NDX"):
            if macro_sym not in probe_symbols:
                probe_symbols.append(macro_sym)

        bars_map = self._load_closed_bars_map(probe_symbols, timeframe="1d")

        # Objective market regime derived from SPY (fallback QQQ) closed bars
        market_regime: Dict[str, Any] = {
            "code": "UNAVAILABLE",
            "trend": "UNAVAILABLE",
            "volatility": "UNAVAILABLE",
            "label_zh": "本地基准数据不足（SPY/QQQ 缺失或未满 20 根收盘 K 线）",
            "benchmark_symbol": None,
            "as_of_date": None,
            "bars_used": 0,
            "evidence": {},
        }
        for bench in ("SPY", "QQQ"):
            bench_bars = bars_map.get(bench)
            if bench_bars:
                bench_stats = _analyze_closed_bars(bench_bars, symbol=bench, market="US")
                if bench_stats["regime"]["code"] != "UNAVAILABLE":
                    market_regime = dict(bench_stats["regime"])
                    market_regime["benchmark_symbol"] = bench
                    break
                if market_regime["bars_used"] == 0 and bench_stats["bars_count"] > 0:
                    market_regime = dict(bench_stats["regime"])
                    market_regime["benchmark_symbol"] = bench

        macro_pulse = self._build_macro_pulse(bars_map)

        # Analyze watched + local disk symbols for price/breakout deltas
        watch_symbols: List[str] = list(DEFAULT_CORE_WATCH_UNIVERSE)
        for sym in sorted(local_manifests.keys()):
            if sym not in watch_symbols and not sym.startswith("^"):
                watch_symbols.append(sym)

        latest_prices: Dict[str, Optional[float]] = {}
        bar_deltas: List[Dict[str, Any]] = []
        for sym in watch_symbols:
            sym_bars = bars_map.get(sym)
            if not sym_bars:
                continue
            info = _infer_instrument_info(sym)
            stats = _analyze_closed_bars(sym_bars, symbol=sym, market=info["market"])
            latest_prices[sym] = stats["price"]
            chg = stats["change_pct"]
            as_of_d = stats["as_of_date"]

            if chg is not None and chg <= -5.0:
                bar_deltas.append(
                    {
                        "id": f"delta:drawdown:{sym}:{as_of_d}",
                        "priority": "P0",
                        "category": "RISK_DRAWDOWN",
                        "symbol": sym,
                        "title": f"{sym} 单日收盘大跌 {chg:.2f}%",
                        "summary": f"收盘价 {stats['price']}，请核验持仓风控与止损条件（ATR%={stats['atr_pct']}）。",
                        "target_workspace": f"/stock/{sym}",
                        "read": False,
                        "as_of_date": as_of_d,
                    }
                )
            elif chg is not None and abs(chg) >= 3.5:
                direction_zh = "上涨" if chg > 0 else "回调"
                bar_deltas.append(
                    {
                        "id": f"delta:move:{sym}:{as_of_d}",
                        "priority": "P1",
                        "category": "PRICE_MOVE",
                        "symbol": sym,
                        "title": f"{sym} 收盘显著{direction_zh} {chg:+.2f}%",
                        "summary": f"最新收盘 {stats['price']}，体制：{stats['regime']['label_zh']}。",
                        "target_workspace": f"/stock/{sym}",
                        "read": False,
                        "as_of_date": as_of_d,
                    }
                )

            if stats["squeeze_released"] or stats["breakout_triggered"]:
                tag = "TTM 波动率挤压释放" if stats["squeeze_released"] else "突破 20D 唐奇安上轨"
                bar_deltas.append(
                    {
                        "id": f"delta:breakout:{sym}:{as_of_d}",
                        "priority": "P1",
                        "category": "BREAKOUT",
                        "symbol": sym,
                        "title": f"{sym} · {tag}",
                        "summary": f"收盘价 {stats['price']}，体制：{stats['regime']['label_zh']}，量比 {stats['volume_ratio']}x。",
                        "target_workspace": f"/stock/{sym}?rightTab=strategy",
                        "read": False,
                        "as_of_date": as_of_d,
                    }
                )
            elif stats["rsi14"] is not None and (stats["rsi14"] <= 30.0 or stats["rsi14"] >= 75.0):
                state_zh = "超卖区" if stats["rsi14"] <= 30.0 else "超买区"
                bar_deltas.append(
                    {
                        "id": f"delta:rsi_extreme:{sym}:{as_of_d}",
                        "priority": "P1",
                        "category": "MOMENTUM_EXTREME",
                        "symbol": sym,
                        "title": f"{sym} Wilder RSI14 进入{state_zh} ({stats['rsi14']:.1f})",
                        "summary": f"基于已收盘日线计算，当前体制：{stats['regime']['label_zh']}。",
                        "target_workspace": f"/stock/{sym}",
                        "read": False,
                        "as_of_date": as_of_d,
                    }
                )

        db_deltas = self._collect_db_deltas(tables, latest_prices)
        all_deltas = db_deltas + bar_deltas
        all_deltas.sort(key=lambda item: (_PRIORITY_ORDER.get(str(item.get("priority")), 9), str(item.get("id"))))

        return {
            "as_of_utc": _utc_iso_now(),
            "offline_ready": True,
            "market_regime": market_regime,
            "macro_pulse": macro_pulse,
            "deltas": all_deltas[:30],
            "ledger_summary": self._build_ledger_summary(tables),
            "strategy_health": self._build_strategy_health(tables),
        }

    # -----------------------------------------------------------------------
    # Endpoint 2: GET /api/v2/search?q=...
    # -----------------------------------------------------------------------

    def search_global(self, q: str = "", limit: int = 20) -> Dict[str, Any]:
        """Fast offline local search (<=15ms) accelerated by SQLite FTS5 + CJK hybrid matching."""
        t0 = time.perf_counter()
        raw_q = str(q or "").strip()
        ql = raw_q.lower()
        eff_limit = max(1, min(int(limit), 50))

        tables = self._existing_tables()
        local_manifests = self._discover_local_manifest_entries(interval="1d", tables=tables)

        # 1. Build symbol documents (local stored symbols prioritized, plus curated universe)
        candidate_symbols: List[str] = []
        seen_syms: set[str] = set()
        for sym in sorted(local_manifests.keys()):
            if sym not in seen_syms:
                seen_syms.add(sym)
                candidate_symbols.append(sym)
        for sym in DEFAULT_CORE_WATCH_UNIVERSE:
            if sym not in seen_syms:
                seen_syms.add(sym)
                candidate_symbols.append(sym)
        for sym in INSTRUMENT_METADATA.keys():
            if sym not in seen_syms:
                seen_syms.add(sym)
                candidate_symbols.append(sym)

        symbols_docs: List[Dict[str, Any]] = []
        for sym in candidate_symbols:
            m_entry = local_manifests.get(sym)
            info = _infer_instrument_info(sym, market_hint=m_entry["market"] if m_entry else None)
            title = f"{info['symbol']} {info['name']} {info['name_zh']}"
            subtitle = f"{info['sector']} {info['sector_zh']} {info['market']}"
            keywords = f"{info['pinyin']} {' '.join(info['themes'])}"
            symbols_docs.append(
                {
                    "entity_id": info["symbol"],
                    "title": title,
                    "subtitle": subtitle,
                    "keywords": keywords,
                    "haystack": f"{title} {subtitle} {keywords}".lower(),
                    "info": info,
                    "manifest": m_entry,
                }
            )

        # 2. Build all 9 canonical frontier theme documents (EVERY entry is_discovery_only=True)
        theme_docs: List[Dict[str, Any]] = []
        for theme in CANONICAL_FRONTIER_THEMES:
            title = f"{theme['name_zh']} {theme['name_en']}"
            subtitle = str(theme["description_zh"])
            keywords = f"{theme['slug']} {' '.join(theme['keywords'])} {' '.join(theme['symbols'])}"
            theme_docs.append(
                {
                    "entity_id": theme["slug"],
                    "title": title,
                    "subtitle": subtitle,
                    "keywords": keywords,
                    "haystack": f"{title} {subtitle} {keywords}".lower(),
                    "payload": {
                        "slug": theme["slug"],
                        "theme_id": theme["theme_id"],
                        "name_zh": theme["name_zh"],
                        "name_en": theme["name_en"],
                        "description_zh": theme["description_zh"],
                        "symbols": list(theme["symbols"]),
                        "is_discovery_only": True,
                        "discovery_only_notice_zh": DISCOVERY_ONLY_NOTICE_ZH,
                        "route": f"/market?view=themes&theme={theme['slug']}",
                    },
                }
            )

        # 3. Build 6 canonical strategy family documents
        strategy_docs: List[Dict[str, Any]] = []
        for fam in CANONICAL_STRATEGY_FAMILIES:
            title = f"{fam['name_zh']} {fam['name_en']} {fam['code']}"
            subtitle = f"{fam['representative_model']} {fam['description_zh']}"
            keywords = f"{fam['family_id']} {' '.join(fam['keywords'])}"
            strategy_docs.append(
                {
                    "entity_id": fam["family_id"],
                    "title": title,
                    "subtitle": subtitle,
                    "keywords": keywords,
                    "haystack": f"{title} {subtitle} {keywords}".lower(),
                    "payload": {
                        "family_id": fam["family_id"],
                        "code": fam["code"],
                        "name_zh": fam["name_zh"],
                        "name_en": fam["name_en"],
                        "representative_model": fam["representative_model"],
                        "holding_horizon": fam["holding_horizon"],
                        "description_zh": fam["description_zh"],
                        "route": f"/strategy?family={fam['family_id']}",
                    },
                }
            )

        # 4. Build saved hypothesis documents (from investment_hypotheses and/or rd_hypotheses)
        hypothesis_docs: List[Dict[str, Any]] = []
        if "investment_hypotheses" in tables or "rd_hypotheses" in tables:
            db = self._open_session()
            try:
                if "investment_hypotheses" in tables:
                    col_rows = db.execute(text("PRAGMA table_info(investment_hypotheses)")).fetchall()
                    col_names = {str(r[1]) for r in col_rows}
                    id_col = "hypothesis_id" if "hypothesis_id" in col_names else "id"
                    thesis_col = "thesis_markdown" if "thesis_markdown" in col_names else "thesis_text"
                    rows = db.execute(
                        text(
                            f"SELECT {id_col}, symbol, book_type, {thesis_col}, status, created_at_utc "
                            "FROM investment_hypotheses ORDER BY created_at_utc DESC LIMIT 100"
                        )
                    ).fetchall()
                    for h_id, h_sym, h_book, h_thesis, h_status, h_created in rows:
                        sym_u = str(h_sym or "").upper()
                        title_str = str(h_thesis or "")[:120]
                        subtitle_str = f"{sym_u} {h_status or 'ACTIVE'} {h_book or 'RESEARCH_ONLY'}"
                        kw_str = f"{h_id} {h_sym} {h_thesis} {h_status}"
                        hypothesis_docs.append(
                            {
                                "entity_id": f"inv:{h_id}",
                                "title": title_str,
                                "subtitle": subtitle_str,
                                "keywords": kw_str,
                                "haystack": kw_str.lower(),
                                "payload": {
                                    "hypothesis_id": str(h_id),
                                    "symbol": sym_u,
                                    "book_type": str(h_book or "RESEARCH_ONLY"),
                                    "title": title_str,
                                    "status": str(h_status or "ACTIVE"),
                                    "created_at_utc": str(h_created or ""),
                                    "source_table": "investment_hypotheses",
                                    "route": f"/stock/{sym_u}?rightTab=plan&hypothesis_id={h_id}",
                                },
                            }
                        )

                if "rd_hypotheses" in tables:
                    from models.strategy_registry import RDHypothesis

                    rd_rows = (
                        db.query(RDHypothesis)
                        .order_by(RDHypothesis.id.desc())
                        .limit(50)
                        .all()
                    )
                    for rd in rd_rows:
                        title_str = str(rd.title_zh or rd.hypothesis_uid)
                        subtitle_str = f"{rd.family or ''} {rd.verdict or 'RESEARCH'}"
                        kw_str = (
                            f"{rd.hypothesis_uid} {rd.title_zh} {rd.family} "
                            f"{rd.economic_rationale} {rd.verdict}"
                        )
                        hypothesis_docs.append(
                            {
                                "entity_id": f"rd:{rd.hypothesis_uid}",
                                "title": title_str,
                                "subtitle": subtitle_str,
                                "keywords": kw_str,
                                "haystack": kw_str.lower(),
                                "payload": {
                                    "hypothesis_id": str(rd.hypothesis_uid),
                                    "symbol": None,
                                    "book_type": "RESEARCH_ONLY",
                                    "title": title_str,
                                    "status": str(rd.verdict or "RESEARCH"),
                                    "created_at_utc": (
                                        rd.created_at.isoformat() + "Z" if rd.created_at else None
                                    ),
                                    "source_table": "rd_hypotheses",
                                    "route": f"/strategy?hypothesis={rd.hypothesis_uid}",
                                },
                            }
                        )
            finally:
                db.close()

        # 5. Build desktop navigation command documents
        command_docs: List[Dict[str, Any]] = []
        for cmd in DESKTOP_NAVIGATION_COMMANDS:
            title = str(cmd["title"])
            subtitle = f"{cmd['shortcut']} {cmd['route']} {cmd['category']}"
            keywords = f"{cmd['command_id']} {' '.join(cmd['keywords'])}"
            command_docs.append(
                {
                    "entity_id": cmd["command_id"],
                    "title": title,
                    "subtitle": subtitle,
                    "keywords": keywords,
                    "haystack": f"{cmd['command_id']} {title} {cmd['shortcut']} {cmd['route']} {' '.join(cmd['keywords'])}".lower(),
                    "payload": {
                        "command_id": cmd["command_id"],
                        "title": cmd["title"],
                        "shortcut": cmd["shortcut"],
                        "route": cmd["route"],
                        "category": cmd["category"],
                    },
                }
            )

        # 6. SQLite FTS5 sync (fingerprint-cached) & prefix MATCH query
        fts5_used = False
        fts5_scores: Dict[Tuple[str, str], float] = {}
        fts5_match_expr = _build_fts5_match_expr(raw_q) if raw_q else None
        eng = self._get_engine()
        if getattr(eng.dialect, "name", "") == "sqlite":
            fingerprint = _compute_fts5_docs_fingerprint(
                symbols_docs,
                theme_docs,
                strategy_docs,
                hypothesis_docs,
                command_docs,
            )
            eng_id = id(eng)
            fts5_limit = max(250, eff_limit * 6)
            fast_hit = (
                self._fts5_ready_engine_id == eng_id
                and self._fts5_ready_fingerprint == fingerprint
                and FTS5_TABLE_NAME in tables
            )
            if fast_hit:
                try:
                    fts5_used = True
                    if fts5_match_expr is not None:
                        with eng.connect() as conn:
                            fts5_scores = _query_fts5_matches(
                                conn, fts5_match_expr, limit=fts5_limit
                            )
                except Exception:
                    fast_hit = False
                    fts5_used = False

            if not fast_hit:
                try:
                    with eng.begin() as conn:
                        sync_res = _ensure_and_sync_fts5_index(
                            conn,
                            symbols_docs,
                            theme_docs,
                            strategy_docs,
                            hypothesis_docs,
                            command_docs,
                        )
                        if sync_res["ready"]:
                            self._fts5_ready_engine_id = eng_id
                            self._fts5_ready_fingerprint = sync_res["fingerprint"]
                            fts5_used = True
                            if fts5_match_expr is not None:
                                fts5_scores = _query_fts5_matches(
                                    conn, fts5_match_expr, limit=fts5_limit
                                )
                except Exception as exc:
                    logger.debug("SQLite FTS5 search fallback to substring scan: %s", exc)
                    fts5_used = False

        # Combine FTS5 MATCH with CJK substring matching (and fallback when query has no tokens/hits)
        has_cjk = _contains_cjk(raw_q)
        use_substring = (
            (not fts5_used)
            or has_cjk
            or (fts5_match_expr is None)
            or (bool(ql) and len(fts5_scores) == 0)
        )

        # Resolve matched symbols
        matched_symbols: List[Dict[str, Any]] = []
        for doc in symbols_docs:
            info = doc["info"]
            m_entry = doc["manifest"]
            fts_score = fts5_scores.get(("symbol", doc["entity_id"]))
            if ql:
                is_hit = (fts_score is not None) or (use_substring and ql in doc["haystack"])
                if not is_hit:
                    continue
                if info["symbol"].lower() == ql:
                    rank = 0
                elif info["symbol"].lower().startswith(ql):
                    rank = 1
                elif m_entry is not None:
                    rank = 2
                else:
                    rank = 3
            else:
                rank = 0 if m_entry is not None else 1
            matched_symbols.append(
                {
                    "_rank": rank,
                    "_bm25": fts_score if fts_score is not None else 0.0,
                    "info": info,
                    "manifest": m_entry,
                }
            )

        matched_symbols.sort(key=lambda x: (x["_rank"], x["_bm25"], x["info"]["symbol"]))
        symbol_hits: List[Dict[str, Any]] = []
        for entry in matched_symbols[:eff_limit]:
            info = entry["info"]
            m_entry = entry["manifest"]
            quote = (
                self._quick_last_price_for_symbol(info["symbol"], m_entry)
                if m_entry is not None
                else {"price": None, "change_pct": None, "as_of_date": None}
            )
            symbol_hits.append(
                {
                    "symbol": info["symbol"],
                    "name": info["name"],
                    "name_zh": info["name_zh"],
                    "market": info["market"],
                    "sector": info["sector"],
                    "themes": info["themes"],
                    "price": quote["price"],
                    "change_pct": quote["change_pct"],
                    "as_of_date": quote["as_of_date"],
                    "in_local_store": m_entry is not None,
                    "route": f"/stock/{info['symbol']}",
                }
            )

        def _collect_group(
            entity_type: str,
            docs: Sequence[Dict[str, Any]],
            *,
            cap: Optional[int] = None,
        ) -> List[Dict[str, Any]]:
            scored: List[Tuple[float, int, Dict[str, Any]]] = []
            for idx, doc in enumerate(docs):
                fts_score = fts5_scores.get((entity_type, doc["entity_id"]))
                if ql:
                    is_hit = (fts_score is not None) or (use_substring and ql in doc["haystack"])
                    if not is_hit:
                        continue
                scored.append((fts_score if fts_score is not None else 0.0, idx, doc["payload"]))
            if ql:
                scored.sort(key=lambda row: (row[0], row[1]))
            out = [row[2] for row in scored]
            return out[:cap] if cap is not None else out

        theme_hits = _collect_group("theme", theme_docs)
        strategy_hits = _collect_group("strategy", strategy_docs)
        hypothesis_hits = _collect_group("hypothesis", hypothesis_docs, cap=eff_limit)
        command_hits = _collect_group("command", command_docs)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        total_hits = (
            len(symbol_hits)
            + len(theme_hits)
            + len(strategy_hits)
            + len(hypothesis_hits)
            + len(command_hits)
        )
        return {
            "query": raw_q,
            "elapsed_ms": elapsed_ms,
            "offline_ready": True,
            "total_hits": total_hits,
            "symbols": symbol_hits,
            "themes": theme_hits,
            "strategies": strategy_hits,
            "hypotheses": hypothesis_hits,
            "commands": command_hits,
        }

    # -----------------------------------------------------------------------
    # Endpoint 3: GET /api/v2/market/discovery?market=&theme=&q=
    # -----------------------------------------------------------------------

    def get_market_discovery(
        self,
        *,
        market: Optional[str] = None,
        theme: Optional[str] = None,
        q: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Market heatmap, all 9 canonical frontier themes (is_discovery_only=True), and objective screener."""
        norm_market = _normalize_market_filter(market)
        norm_theme = str(theme or "").strip().lower() or None
        norm_q = str(q or "").strip()
        ql = norm_q.lower()

        local_manifests = self._discover_local_manifest_entries(interval="1d")

        # Build discovery universe: local stored symbols + default core watch + requested theme members
        universe_symbols: List[str] = []
        seen: set[str] = set()

        def _add_sym(s: str) -> None:
            su = str(s or "").strip().upper()
            if su and not su.startswith("^") and su not in seen:
                seen.add(su)
                universe_symbols.append(su)

        for sym in sorted(local_manifests.keys()):
            _add_sym(sym)
        for sym in DEFAULT_CORE_WATCH_UNIVERSE:
            _add_sym(sym)
        if norm_theme and norm_theme in CANONICAL_THEME_BY_SLUG:
            for sym in CANONICAL_THEME_BY_SLUG[norm_theme]["symbols"]:
                _add_sym(sym)
        if ql:
            for sym in INSTRUMENT_METADATA.keys():
                _add_sym(sym)

        # Also include all theme member symbols that exist in local_manifests for accurate theme stats
        bars_probe_set = list(universe_symbols)
        for th in CANONICAL_FRONTIER_THEMES:
            for m_sym in th["symbols"]:
                if m_sym in local_manifests and m_sym not in seen:
                    bars_probe_set.append(m_sym)

        bars_map = self._load_closed_bars_map(bars_probe_set, timeframe="1d")

        # Analyze all universe symbols once
        analyzed_by_sym: Dict[str, Dict[str, Any]] = {}
        for sym in bars_probe_set:
            m_entry = local_manifests.get(sym)
            info = _infer_instrument_info(sym, market_hint=m_entry["market"] if m_entry else None)
            stats = _analyze_closed_bars(bars_map.get(sym, ()), symbol=sym, market=info["market"])
            analyzed_by_sym[sym] = {
                "symbol": info["symbol"],
                "name": info["name"],
                "name_zh": info["name_zh"],
                "market": info["market"],
                "sector": info["sector"],
                "sector_zh": info["sector_zh"],
                "themes": info["themes"],
                "price": stats["price"],
                "change_pct": stats["change_pct"],
                "volume_ratio": stats["volume_ratio"],
                "rsi14": stats["rsi14"],
                "atr_pct": stats["atr_pct"],
                "regime": stats["regime"],
                "strategy_signals": stats["strategy_signals"],
                "sparkline": stats["sparkline"],
                "bars_count": stats["bars_count"],
                "as_of_date": stats["as_of_date"],
                "data_status": "LOCAL_CACHED" if stats["bars_count"] > 0 else "UNAVAILABLE_LOCAL",
            }

        # Filter instruments by market, theme, q
        instruments: List[Dict[str, Any]] = []
        for sym in universe_symbols:
            row = analyzed_by_sym[sym]
            if norm_market and row["market"] != norm_market:
                continue
            if norm_theme:
                if norm_theme not in CANONICAL_THEME_BY_SLUG:
                    continue
                if norm_theme not in row["themes"]:
                    continue
            if ql:
                hay = (
                    f"{row['symbol']} {row['name']} {row['name_zh']} "
                    f"{row['sector']} {row['sector_zh']} {' '.join(row['themes'])}"
                ).lower()
                if ql not in hay:
                    continue
            instruments.append(row)

        # Objective deterministic sort (cached first, then change_pct desc, then symbol asc)
        instruments.sort(
            key=lambda r: (
                0 if r["bars_count"] > 0 else 1,
                -(r["change_pct"] if r["change_pct"] is not None else -1e9),
                r["symbol"],
            )
        )

        # Group into sector heatmap from the filtered instruments
        sector_groups: Dict[str, List[Dict[str, Any]]] = {}
        for inst in instruments:
            sector_groups.setdefault(inst["sector"], []).append(inst)

        sectors: List[Dict[str, Any]] = []
        for sec_name, members in sorted(sector_groups.items()):
            changes = [m["change_pct"] for m in members if m["change_pct"] is not None]
            avg_chg = round(sum(changes) / len(changes), 2) if changes else None
            advancers = sum(1 for c in changes if c > 0.0)
            decliners = sum(1 for c in changes if c < 0.0)
            unchanged = sum(1 for c in changes if c == 0.0)
            leaders = [
                {"symbol": m["symbol"], "change_pct": m["change_pct"], "price": m["price"]}
                for m in sorted(
                    [m for m in members if m["change_pct"] is not None],
                    key=lambda item: -float(item["change_pct"]),
                )[:3]
            ]
            sectors.append(
                {
                    "sector": sec_name,
                    "sector_zh": members[0]["sector_zh"],
                    "instrument_count": len(members),
                    "priced_count": len(changes),
                    "avg_change_pct": avg_chg,
                    "advancers": advancers,
                    "decliners": decliners,
                    "unchanged": unchanged,
                    "leaders": leaders,
                    "symbols": [m["symbol"] for m in members],
                }
            )
        sectors.sort(
            key=lambda s: (
                0 if s["avg_change_pct"] is not None else 1,
                -(s["avg_change_pct"] if s["avg_change_pct"] is not None else -1e9),
                s["sector"],
            )
        )

        # Always return ALL 9 canonical frontier themes, strictly tagged is_discovery_only=True
        frontier_themes: List[Dict[str, Any]] = []
        for th in CANONICAL_FRONTIER_THEMES:
            member_syms = list(th["symbols"])
            member_changes: List[float] = []
            cached_cnt = 0
            for m_sym in member_syms:
                item = analyzed_by_sym.get(m_sym)
                if item is not None and item["bars_count"] > 0:
                    cached_cnt += 1
                    if item["change_pct"] is not None:
                        member_changes.append(float(item["change_pct"]))
            frontier_themes.append(
                {
                    "slug": th["slug"],
                    "theme_id": th["theme_id"],
                    "name_zh": th["name_zh"],
                    "name_en": th["name_en"],
                    "description_zh": th["description_zh"],
                    "is_discovery_only": True,
                    "discovery_only_notice_zh": DISCOVERY_ONLY_NOTICE_ZH,
                    "symbols": member_syms,
                    "symbol_count": len(member_syms),
                    "local_cached_count": cached_cnt,
                    "avg_change_pct": (
                        round(sum(member_changes) / len(member_changes), 2)
                        if member_changes
                        else None
                    ),
                }
            )

        return {
            "as_of_utc": _utc_iso_now(),
            "offline_ready": True,
            "filters": {
                "market": norm_market or "ALL",
                "theme": norm_theme,
                "q": norm_q,
            },
            "sectors": sectors,
            "frontier_themes": frontier_themes,
            "instruments": instruments,
            "total_instruments": len(instruments),
        }

    # -----------------------------------------------------------------------
    # Endpoint 4: GET /api/v2/data-manager/overview
    # -----------------------------------------------------------------------

    def _inspect_sqlite_storage(self) -> Dict[str, Any]:
        eng = self._get_engine()
        dialect = str(getattr(eng.dialect, "name", "") or "unknown").lower()
        db_bytes = 0
        wal_bytes = 0
        shm_bytes = 0
        journal_mode = "unknown"
        wal_enabled = False
        table_count = 0
        manifest_count = 0
        integrity_status = "UNKNOWN"

        if dialect == "sqlite":
            db_name = getattr(eng.url, "database", None)
            if db_name and db_name != ":memory:" and not str(db_name).startswith("file::memory:"):
                db_path = Path(str(db_name)).expanduser().resolve()
                if db_path.is_file():
                    db_bytes = int(db_path.stat().st_size)
                wal_path = Path(f"{db_path}-wal")
                if wal_path.is_file():
                    wal_bytes = int(wal_path.stat().st_size)
                shm_path = Path(f"{db_path}-shm")
                if shm_path.is_file():
                    shm_bytes = int(shm_path.stat().st_size)

            try:
                with eng.connect() as conn:
                    jm_row = conn.execute(text("PRAGMA journal_mode")).fetchone()
                    if jm_row and jm_row[0] is not None:
                        journal_mode = str(jm_row[0]).strip().lower()
                        wal_enabled = journal_mode == "wal"
                    tbl_row = conn.execute(
                        text("SELECT COUNT(*) FROM sqlite_master WHERE type='table'")
                    ).fetchone()
                    if tbl_row and tbl_row[0] is not None:
                        table_count = int(tbl_row[0])
                    qc_row = conn.execute(text("PRAGMA quick_check")).fetchone()
                    if qc_row and qc_row[0] is not None:
                        integrity_status = str(qc_row[0]).strip().upper()
            except Exception as exc:
                logger.warning("SQLite storage inspection error: %s", exc)
                raise
        else:
            table_count = len(self._existing_tables())

        if "parquet_snapshot_manifests" in self._existing_tables():
            db = self._open_session()
            try:
                manifest_count = int(
                    db.query(ParquetSnapshotManifest)
                    .filter(ParquetSnapshotManifest.is_latest.is_(True))
                    .count()
                )
            finally:
                db.close()

        return {
            "dialect": dialect,
            "db_bytes": db_bytes,
            "wal_bytes": wal_bytes,
            "shm_bytes": shm_bytes,
            "total_bytes": db_bytes + wal_bytes + shm_bytes,
            "journal_mode": journal_mode,
            "wal_enabled": wal_enabled,
            "table_count": table_count,
            "manifest_count": manifest_count,
            "integrity_status": integrity_status,
        }

    def _collect_storage(self) -> Dict[str, Any]:
        inventory = self._get_store().get_storage_inventory()
        if inventory.get("scan_errors"):
            raise RuntimeError("Incomplete Parquet inventory")

        partitions: List[Dict[str, Any]] = []
        for grp in inventory.get("groups") or []:
            partitions.append(
                {
                    "market": grp["market"],
                    "timeframe": grp["timeframe"],
                    "files": int(grp["file_count"]),
                    "rows": int(grp["row_count"]),
                    "bytes": int(grp["total_bytes"]),
                    "symbols": list(grp.get("symbols") or []),
                    "symbol_count": int(grp["symbol_count"]),
                    "date_range": dict(grp.get("date_range") or {"start": None, "end": None}),
                    "missing_day_gaps": list(grp.get("missing_day_gaps") or []),
                    "missing_day_gap_count": int(grp.get("missing_day_gap_count") or 0),
                    "missing_days_total": int(grp.get("missing_days_total") or 0),
                }
            )

        return {
            "parquet_storage": {
                "engine": str(inventory.get("engine") or "polars"),
                "scanned_at_utc": inventory.get("scanned_at_utc"),
                "total_files": int(inventory.get("total_file_count") or 0),
                "total_rows": int(inventory.get("total_rows") or 0),
                "total_bytes": int(inventory.get("total_bytes") or 0),
                "total_symbols": int(inventory.get("total_symbols") or 0),
                "archive_files": int(inventory.get("archive_file_count") or 0),
                "archive_bytes": int(inventory.get("archive_total_bytes") or 0),
                "missing_day_gap_count": int(inventory.get("missing_day_gap_count") or 0),
                "partitions": partitions,
            },
            "sqlite_storage": self._inspect_sqlite_storage(),
        }

    def get_data_manager_overview(self) -> Dict[str, Any]:
        """Serve the provider catalog immediately, even on the first disk scan."""
        status = self.storage_cache.get()
        storage = status.value or {}
        tier0_active: List[Dict[str, Any]] = []
        tier1_prewired: List[Dict[str, Any]] = []
        for cap in get_provider_capability_catalog().values():
            card = cap.to_dict()
            card["monthly_cost"] = "$0/月"
            if cap.active_in_tier0:
                tier0_active.append(card)
            else:
                tier1_prewired.append(card)
        return {
            "as_of_utc": _utc_iso_now(),
            "offline_ready": status.value is not None,
            "computing": status.computing,
            "last_success_at": status.last_success_at,
            "last_error": "本机存储盘点失败，请稍后重试。" if status.last_error else None,
            "parquet_storage": storage.get("parquet_storage"),
            "sqlite_storage": storage.get("sqlite_storage"),
            "tier0_active": tier0_active,
            "tier1_prewired": tier1_prewired,
            "provider_contracts": {
                "tier0_active": tier0_active,
                "tier1_prewired": tier1_prewired,
                "total_providers": len(tier0_active) + len(tier1_prewired),
            },
        }

    # -----------------------------------------------------------------------
    # Endpoints 5-7: Backfill Queue, List Jobs, Cancel Job
    # -----------------------------------------------------------------------

    @staticmethod
    def _serialize_job_row(row: LocalResearchJob) -> Dict[str, Any]:
        payload_obj: Dict[str, Any] = {}
        try:
            parsed = json.loads(row.payload_json or "{}")
            if isinstance(parsed, dict):
                payload_obj = parsed
        except Exception:
            payload_obj = {}

        result_obj: Optional[Dict[str, Any]] = None
        if row.result_json and row.status == "SUCCEEDED":
            try:
                result_obj = json.loads(row.result_json)
            except Exception:
                result_obj = None

        return {
            "job_id": row.job_id,
            "job_type": row.job_type,
            "status": row.status,
            "stage": row.stage,
            "progress_done": int(row.progress_done),
            "progress_total": int(row.progress_total),
            "frozen_input_sha256": row.frozen_input_sha256,
            "created_at_utc": row.created_at_utc,
            "idempotency_key": row.idempotency_key,
            "validation_verdict": row.validation_verdict,
            "started_at_utc": row.started_at_utc,
            "finished_at_utc": row.finished_at_utc,
            "cancelled_at_utc": row.cancelled_at_utc,
            "result": result_obj,
            "result_sha256": row.result_sha256 if row.status == "SUCCEEDED" else None,
            "error_code": row.error_code,
            "error_message": row.error_message,
            "payload_summary": {
                "symbols": payload_obj.get("symbols"),
                "timeframe": payload_obj.get("timeframe"),
                "market": payload_obj.get("market"),
                "mode": payload_obj.get("mode"),
                "offline_mode": bool(payload_obj.get("offline_mode", False)),
            },
        }

    def enqueue_backfill_job(
        self,
        *,
        symbols: Optional[Sequence[str]] = None,
        market: Optional[str] = None,
        timeframe: str = "1d",
        lookback_days: int = 365,
        offline_mode: bool = False,
        mode: str = "incremental",
        idempotency_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Enqueue a local incremental backfill/scan job (zero network calls; offline-aware)."""
        norm_iv = normalize_snapshot_interval(timeframe)
        norm_market = _normalize_market_filter(market)
        norm_mode = str(mode or "incremental").strip().lower()
        if norm_mode not in ("incremental", "gap_repair", "scan_inventory"):
            raise ValueError(f"Unsupported backfill mode: {mode!r}")

        resolved_symbols: List[str] = []
        seen: set[str] = set()
        if symbols:
            for raw_sym in symbols:
                canon = resolve_symbol_identity(str(raw_sym))["canonical"]
                if canon not in seen:
                    seen.add(canon)
                    resolved_symbols.append(canon)
        else:
            # Prefer symbols that currently have detected missing-day gaps on disk
            inv = self._get_store().get_storage_inventory()
            for grp in inv.get("groups") or []:
                if norm_market and str(grp.get("market") or "").upper() != norm_market:
                    continue
                for gap in grp.get("missing_day_gaps") or []:
                    gsym = str(gap.get("symbol") or "").upper()
                    if gsym and gsym not in seen:
                        seen.add(gsym)
                        resolved_symbols.append(gsym)
            if not resolved_symbols:
                for core_sym in DEFAULT_CORE_WATCH_UNIVERSE:
                    info = _infer_instrument_info(core_sym)
                    if norm_market and info["market"] != norm_market:
                        continue
                    if core_sym not in seen:
                        seen.add(core_sym)
                        resolved_symbols.append(core_sym)

        clean_payload: Dict[str, Any] = {
            "symbols": resolved_symbols,
            "market": norm_market or "ALL",
            "timeframe": norm_iv,
            "lookback_days": max(1, min(int(lookback_days), 3650)),
            "offline_mode": bool(offline_mode),
            "mode": norm_mode,
        }
        job_type = "data_backfill"
        frozen_sha = compute_frozen_input_sha256(job_type, clean_payload)
        idem_key = (idempotency_key or "").strip() or None

        self._ensure_jobs_table()
        db = self._open_session()
        try:
            if idem_key is not None:
                existing = (
                    db.query(LocalResearchJob)
                    .filter(LocalResearchJob.idempotency_key == idem_key)
                    .first()
                )
                if existing is not None:
                    if existing.frozen_input_sha256 != frozen_sha:
                        raise ValueError("IDEMPOTENCY_KEY_CONFLICT")
                    out = self._serialize_job_row(existing)
                    out["reused"] = True
                    out["offline_mode"] = bool(offline_mode)
                    out["network_deferred"] = existing.status == "QUEUED_OFFLINE_WAITING_NETWORK"
                    out["symbols"] = resolved_symbols
                    out["timeframe"] = norm_iv
                    return out

            job_status = (
                "QUEUED_OFFLINE_WAITING_NETWORK" if offline_mode else "QUEUED"
            )
            job_stage = (
                "QUEUED_OFFLINE_WAITING_NETWORK" if offline_mode else "QUEUED_LOCAL_BACKFILL"
            )
            job_id = f"job_{uuid.uuid4().hex[:16]}"
            now_iso = _utc_iso_now()
            rec = LocalResearchJob(
                job_id=job_id,
                job_type=job_type,
                status=job_status,
                stage=job_stage,
                progress_done=0,
                progress_total=max(1, len(resolved_symbols)),
                idempotency_key=idem_key,
                payload_json=json.dumps(clean_payload, ensure_ascii=False),
                frozen_input_sha256=frozen_sha,
                worker_run_id=PROCESS_RUN_ID,
                created_at_utc=now_iso,
            )
            db.add(rec)
            db.commit()
            db.refresh(rec)
            self.data_health.cache.invalidate()
            out = self._serialize_job_row(rec)
            out["reused"] = False
            out["offline_mode"] = bool(offline_mode)
            out["network_deferred"] = bool(offline_mode)
            out["symbols"] = resolved_symbols
            out["timeframe"] = norm_iv
            return out
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def list_jobs(
        self,
        *,
        status: Optional[str] = None,
        job_type: Optional[str] = None,
        limit: int = 50,
    ) -> Dict[str, Any]:
        """List active and recent local background jobs ordered newest-first."""
        self._ensure_jobs_table()
        db = self._open_session()
        try:
            q = db.query(LocalResearchJob)
            if status and status.strip():
                q = q.filter(LocalResearchJob.status == status.strip().upper())
            if job_type and job_type.strip():
                q = q.filter(LocalResearchJob.job_type == job_type.strip())
            total = int(q.count())
            rows = (
                q.order_by(LocalResearchJob.id.desc())
                .limit(max(1, min(int(limit), 200)))
                .all()
            )
            items = [self._serialize_job_row(r) for r in rows]

            all_rows_status = db.query(LocalResearchJob.status).all()
            counts = {
                "QUEUED": 0,
                "RUNNING": 0,
                "QUEUED_OFFLINE_WAITING_NETWORK": 0,
                "SUCCEEDED": 0,
                "FAILED": 0,
                "CANCELLED": 0,
            }
            for (st_val,) in all_rows_status:
                key = str(st_val or "").upper()
                if key in counts:
                    counts[key] += 1

            return {
                "items": items,
                "total": total,
                "count": len(items),
                "active_count": (
                    counts["QUEUED"]
                    + counts["RUNNING"]
                    + counts["QUEUED_OFFLINE_WAITING_NETWORK"]
                ),
                "queued_count": counts["QUEUED"],
                "queued_offline_count": counts["QUEUED_OFFLINE_WAITING_NETWORK"],
                "running_count": counts["RUNNING"],
                "succeeded_count": counts["SUCCEEDED"],
                "failed_count": counts["FAILED"],
                "cancelled_count": counts["CANCELLED"],
            }
        finally:
            db.close()

    def cancel_job(self, job_id: str) -> Dict[str, Any]:
        """Cancel a queued, running, or offline-deferred local background job cleanly."""
        self._ensure_jobs_table()
        jm = self._get_job_manager()
        if job_id in jm.active_job_ids() and self._session_factory is None:
            result = jm.cancel_job(job_id)
            self.data_health.cache.invalidate()
            return result

        db = self._open_session()
        try:
            row = db.query(LocalResearchJob).filter(LocalResearchJob.job_id == job_id).first()
            if row is None:
                raise LookupError("JOB_NOT_FOUND")
            if row.status == "CANCELLED":
                return {
                    "job_id": job_id,
                    "status": "CANCELLED",
                    "previous_status": "CANCELLED",
                    "cancelled_at_utc": row.cancelled_at_utc or _utc_iso_now(),
                }
            if row.status in _TERMINAL_STATUSES:
                raise ValueError("JOB_ALREADY_TERMINAL")

            prev_status = str(row.status)
            now_iso = _utc_iso_now()
            updated = (
                db.query(LocalResearchJob)
                .filter(
                    LocalResearchJob.job_id == job_id,
                    LocalResearchJob.status.in_(tuple(_CANCELLABLE_STATUSES)),
                )
                .update(
                    {
                        LocalResearchJob.status: "CANCELLED",
                        LocalResearchJob.stage: "CANCELLED",
                        LocalResearchJob.cancelled_at_utc: now_iso,
                        LocalResearchJob.finished_at_utc: now_iso,
                        LocalResearchJob.result_json: None,
                        LocalResearchJob.result_sha256: None,
                    },
                    synchronize_session=False,
                )
            )
            db.commit()
            if updated == 0:
                refreshed = db.query(LocalResearchJob).filter(LocalResearchJob.job_id == job_id).first()
                if refreshed is not None and refreshed.status == "CANCELLED":
                    return {
                        "job_id": job_id,
                        "status": "CANCELLED",
                        "previous_status": prev_status,
                        "cancelled_at_utc": refreshed.cancelled_at_utc or now_iso,
                    }
                raise ValueError("JOB_ALREADY_TERMINAL")
            self.data_health.cache.invalidate()
            return {
                "job_id": job_id,
                "status": "CANCELLED",
                "previous_status": prev_status,
                "cancelled_at_utc": now_iso,
            }
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


_default_service = V2WorkbenchService()


def get_v2_workbench_service() -> V2WorkbenchService:
    """FastAPI dependency provider for V2WorkbenchService (overridable in isolated tests)."""
    return _default_service


__all__ = [
    "CANONICAL_FRONTIER_THEMES",
    "CANONICAL_STRATEGY_FAMILIES",
    "DEFAULT_CORE_WATCH_UNIVERSE",
    "DESKTOP_NAVIGATION_COMMANDS",
    "V2WorkbenchService",
    "get_v2_workbench_service",
]
