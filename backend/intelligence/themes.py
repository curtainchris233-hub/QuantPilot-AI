"""Versioned Investment Themes & Constituent Overlap Master Data (`v4.6.0` · I03).

Provides curated, version-controlled thematic baskets with explicit constituent evidence,
market tags, plain-Chinese descriptions, and duplicate-exposure detection so investors
can spot when multiple watchlist/portfolio holdings actually bet on the exact same theme.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

THEME_VERSION = "2026.04.v1"
THEME_EFFECTIVE_FROM_UTC = "2026-04-01T00:00:00Z"


def _c(
    symbol: str,
    name_zh: str,
    role_zh: str,
    evidence_zh: str,
    market: str = "US",
    weight_hint: float = 1.0,
) -> Dict[str, Any]:
    return {
        "symbol": symbol.upper(),
        "name_zh": name_zh,
        "role_zh": role_zh,
        "evidence_zh": evidence_zh,
        "market": market,
        "weight_hint": float(weight_hint),
    }


VERSIONED_THEMES: Dict[str, Dict[str, Any]] = {
    "ai_infra": {
        "theme_id": "ai_infra",
        "name_zh": "AI 算力与云基础设施",
        "short_name_zh": "AI 算力",
        "version": THEME_VERSION,
        "effective_from_utc": THEME_EFFECTIVE_FROM_UTC,
        "benchmark_symbol": "SPY",
        "plain_desc_zh": "为大模型训练和推理提供算力芯片、服务器和云计算底座的核心公司。",
        "constituents": [
            _c("NVDA", "英伟达", "算力芯片龙头", "全球数据中心 AI GPU 核心供应商", "US", 2.0),
            _c("AVGO", "博通", "定制芯片与网络", "AI ASIC 定制芯片与高速交换芯片主力", "US", 1.6),
            _c("MSFT", "微软", "云算力平台", "Azure 云基础设施与 OpenAI 核心算力方", "US", 1.5),
            _c("GOOGL", "谷歌", "自研算力与云", "TPU 自研集群与 Google Cloud 底座", "US", 1.4),
            _c("AMZN", "亚马逊", "全球云底座", "AWS 全球云基础设施与自研 Trainium 芯片", "US", 1.4),
            _c("META", "Meta", "大模型资本开支大户", "持续大规模投入 AI 训练集群建设", "US", 1.3),
            _c("ORCL", "甲骨文", "云算力集群", "OCI 大规模 GPU 云集群快速扩张", "US", 1.1),
            _c("SMCI", "超微电脑", "AI 服务器集成", "液冷与高密度 GPU 服务器核心集成商", "US", 0.9),
            _c("0700.HK", "腾讯控股", "中国云与大模型", "腾讯云与混元大模型算力投入", "HK", 1.0),
            _c("9988.HK", "阿里巴巴", "中国云底座", "阿里云基础设施与通义大模型", "HK", 1.0),
        ],
    },
    "semiconductor": {
        "theme_id": "semiconductor",
        "name_zh": "半导体制造与设备",
        "short_name_zh": "半导体芯片",
        "version": THEME_VERSION,
        "effective_from_utc": THEME_EFFECTIVE_FROM_UTC,
        "benchmark_symbol": "SPY",
        "plain_desc_zh": "涵盖芯片设计、晶圆代工、光刻与刻蚀设备等半导体核心环节。",
        "constituents": [
            _c("NVDA", "英伟达", "芯片设计龙头", "高端加速芯片设计龙头", "US", 2.0),
            _c("TSM", "台积电", "先进制程代工", "全球先进制程与 CoWoS 封装绝对主力", "US", 1.9),
            _c("ASML", "阿斯麦", "光刻机独占", "EUV 极紫外光刻机唯一供应商", "US", 1.6),
            _c("AVGO", "博通", "高端芯片设计", "数据中心网络与定制芯片龙头", "US", 1.5),
            _c("AMD", "超威半导体", "CPU/GPU 双核", "数据中心处理器与 AI 加速卡重要竞争者", "US", 1.3),
            _c("AMAT", "应用材料", "晶圆制造设备", "全球领先半导体工艺设备制造商", "US", 1.1),
            _c("QCOM", "高通", "端侧芯片", "手机与端侧 AI 处理器核心厂商", "US", 1.0),
            _c("TXN", "德州仪器", "模拟芯片", "工业与汽车模拟芯片龙头", "US", 1.0),
            _c("0981.HK", "中芯国际", "本土晶圆代工", "中国大陆领先晶圆代工企业", "HK", 0.9),
            _c("688981.SH", "中芯国际(A)", "本土晶圆代工", "A 股半导体制造核心标的", "CN", 0.9),
        ],
    },
    "storage": {
        "theme_id": "storage",
        "name_zh": "存储芯片与高带宽内存",
        "short_name_zh": "存储/HBM",
        "version": THEME_VERSION,
        "effective_from_utc": THEME_EFFECTIVE_FROM_UTC,
        "benchmark_symbol": "SPY",
        "plain_desc_zh": "围绕 AI 服务器必备的 HBM 高带宽内存、DRAM 内存条与企业级固态硬盘。",
        "constituents": [
            _c("MU", "美光科技", "HBM/DRAM 龙头", "美股核心 HBM3E 与 DRAM/NAND 制造商", "US", 2.0),
            _c("WDC", "西部数据", "企业级存储", "数据中心大容量硬盘与闪存核心厂商", "US", 1.3),
            _c("STX", "希捷科技", "海量冷热存储", "数据中心近线大容量硬盘龙头", "US", 1.3),
            _c("NTAP", "NetApp", "企业存储系统", "云与企业级全闪存存储方案商", "US", 1.0),
            _c("PSTG", "Pure Storage", "全闪存阵列", "面向 AI 数据湖的高速全闪存储厂商", "US", 1.0),
            _c("603986.SH", "兆易创新", "利基存储芯片", "中国领先 NOR Flash 与存储芯片设计商", "CN", 0.9),
            _c("688525.SH", "佰维存储", "存储封测模组", "企业级与端侧存储模组及先进封测", "CN", 0.8),
        ],
    },
    "optical": {
        "theme_id": "optical",
        "name_zh": "光通信与高速互联",
        "short_name_zh": "光通信",
        "version": THEME_VERSION,
        "effective_from_utc": THEME_EFFECTIVE_FROM_UTC,
        "benchmark_symbol": "SPY",
        "plain_desc_zh": "让成千上万张算力卡高速“对话”的光模块、交换机和光纤组件。",
        "constituents": [
            _c("ANET", "Arista Networks", "高速交换机龙头", "云数据中心 400G/800G 以太网交换机主力", "US", 1.8),
            _c("COHR", "Coherent", "光模块与激光器", "800G/1.6T 高速光收发模块核心供应商", "US", 1.5),
            _c("LITE", "Lumentum", "光芯片与器件", "高速数据中心光通信激光器核心厂商", "US", 1.2),
            _c("CIEN", "Ciena", "长距光传输", "骨干网与数据中心互联光传输龙头", "US", 1.1),
            _c("GLW", "康宁", "光纤光缆", "数据中心高密度光纤连接核心供应商", "US", 1.1),
            _c("300308.SZ", "中际旭创", "高速光模块龙头", "全球 800G/1.6T 数通光模块出货主力", "CN", 1.4),
            _c("300502.SZ", "新易盛", "数通光模块", "海外云厂商高速光模块核心供应商", "CN", 1.1),
        ],
    },
    "liquid_cooling": {
        "theme_id": "liquid_cooling",
        "name_zh": "数据中心液冷与电源温控",
        "short_name_zh": "液冷散热",
        "version": THEME_VERSION,
        "effective_from_utc": THEME_EFFECTIVE_FROM_UTC,
        "benchmark_symbol": "SPY",
        "plain_desc_zh": "新一代高功率 AI 机柜发热量极大，带动液冷散热和机房供配电设备需求。",
        "constituents": [
            _c("VRT", "维谛技术", "液冷与电源龙头", "数据中心制冷、液冷 CDU 与不间断电源核心厂商", "US", 2.0),
            _c("ETN", "伊顿", "机房配电基建", "数据中心中低压配电与变压器核心供应商", "US", 1.6),
            _c("MOD", "摩丁制造", "热管理系统", "数据中心液冷与精密热管理业务高增长", "US", 1.2),
            _c("TT", "特灵科技", "商用制冷", "大型数据中心冷水机组核心厂商", "US", 1.1),
            _c("JCI", "江森自控", "楼宇与机房温控", "数据中心热管理与环境控制系统", "US", 1.0),
            _c("002837.SZ", "英维克", "本土液冷龙头", "中国数据中心精密温控与液冷方案核心厂商", "CN", 1.0),
        ],
    },
    "power": {
        "theme_id": "power",
        "name_zh": "电力电网与核能基荷",
        "short_name_zh": "电力核能",
        "version": THEME_VERSION,
        "effective_from_utc": THEME_EFFECTIVE_FROM_UTC,
        "benchmark_symbol": "SPY",
        "plain_desc_zh": "AI 数据中心是“用电大户”，带动稳定核电、燃气轮机和电网升级需求。",
        "constituents": [
            _c("CEG", "Constellation Energy", "美国核电龙头", "美国最大无碳核电运营商，受益数据中心购电协议", "US", 1.9),
            _c("VST", "Vistra", "独立发电巨头", "核电与天然气调峰发电核心运营商", "US", 1.7),
            _c("GEV", "GE Vernova", "电网与燃机设备", "大型燃气轮机与高压电网设备核心制造方", "US", 1.6),
            _c("NRG", "NRG Energy", "电力零售与发电", "北美综合电力供应与数据中心用电受益方", "US", 1.2),
            _c("NEE", "NextEra Energy", "清洁能源巨头", "北美大型风光储与公用事业龙头", "US", 1.2),
            _c("600900.SH", "长江电力", "稳定水电现金流", "中国大型清洁基荷水电龙头", "CN", 1.1),
            _c("601985.SH", "中国核电", "中国核电运营", "A 股核电基荷发电核心标的", "CN", 1.0),
        ],
    },
    "commercial_space": {
        "theme_id": "commercial_space",
        "name_zh": "商业航天与卫星通信",
        "short_name_zh": "商业航天",
        "version": THEME_VERSION,
        "effective_from_utc": THEME_EFFECTIVE_FROM_UTC,
        "benchmark_symbol": "SPY",
        "plain_desc_zh": "低轨卫星通信、火箭发射与航天国防产业链（注意：波动较大，宜控制仓位）。",
        "constituents": [
            _c("RKLB", "Rocket Lab", "商业火箭发射", "小中型商业运载火箭与卫星制造核心上市公司", "US", 1.8),
            _c("ASTS", "AST SpaceMobile", "手机直连卫星", "低轨宽带手机直连卫星通信探索者", "US", 1.4),
            _c("PL", "Planet Labs", "遥感卫星数据", "商业对地观测卫星星座运营商", "US", 1.1),
            _c("LMT", "洛克希德马丁", "航天国防巨头", "深空与防务卫星及发射合资主力", "US", 1.3),
            _c("LHX", "L3Harris", "航天传感通信", "火箭发动机与卫星通信载荷供应商", "US", 1.2),
            _c("NOC", "诺斯罗普格鲁曼", "航天系统", "空间系统与推进器核心制造商", "US", 1.2),
        ],
    },
}


# Standard US Sector ETFs (SPDR) for side-by-side broad sector comparison
STANDARD_US_SECTORS: List[Dict[str, str]] = [
    {"symbol": "XLK", "name_zh": "科技板块", "short_name_zh": "科技"},
    {"symbol": "XLF", "name_zh": "金融板块", "short_name_zh": "金融"},
    {"symbol": "XLV", "name_zh": "医疗健康", "short_name_zh": "医疗"},
    {"symbol": "XLE", "name_zh": "传统能源", "short_name_zh": "能源"},
    {"symbol": "XLI", "name_zh": "工业制造", "short_name_zh": "工业"},
    {"symbol": "XLY", "name_zh": "可选消费", "short_name_zh": "可选消费"},
    {"symbol": "XLP", "name_zh": "日常消费", "short_name_zh": "必选消费"},
    {"symbol": "XLU", "name_zh": "公用事业", "short_name_zh": "公用事业"},
    {"symbol": "XLC", "name_zh": "通信服务", "short_name_zh": "通信"},
    {"symbol": "XLB", "name_zh": "基础材料", "short_name_zh": "材料"},
    {"symbol": "XLRE", "name_zh": "房地产", "short_name_zh": "地产"},
]


def list_versioned_themes() -> List[Dict[str, Any]]:
    """Return all versioned themes with constituent counts and plain-Chinese descriptions."""
    out: List[Dict[str, Any]] = []
    for t in VERSIONED_THEMES.values():
        out.append(
            {
                "theme_id": t["theme_id"],
                "name_zh": t["name_zh"],
                "short_name_zh": t["short_name_zh"],
                "version": t["version"],
                "effective_from_utc": t["effective_from_utc"],
                "benchmark_symbol": t["benchmark_symbol"],
                "plain_desc_zh": t["plain_desc_zh"],
                "constituent_count": len(t["constituents"]),
                "constituents": list(t["constituents"]),
            }
        )
    return out


def get_symbol_themes(symbol: str) -> List[Dict[str, str]]:
    """Return all themes that contain `symbol` along with its role and inclusion evidence."""
    canon = (symbol or "").strip().upper()
    if not canon:
        return []
    hits: List[Dict[str, str]] = []
    for t in VERSIONED_THEMES.values():
        for c in t["constituents"]:
            if c["symbol"] == canon:
                hits.append(
                    {
                        "theme_id": t["theme_id"],
                        "name_zh": t["name_zh"],
                        "short_name_zh": t["short_name_zh"],
                        "version": t["version"],
                        "role_zh": c["role_zh"],
                        "evidence_zh": c["evidence_zh"],
                    }
                )
                break
    return hits


def compute_theme_overlap_warnings(symbols: Sequence[str]) -> List[Dict[str, Any]]:
    """Detect concentrated duplicate theme exposure across a watchlist or portfolio (`A52`)."""
    norm_syms: List[str] = []
    seen = set()
    for s in symbols:
        c = str(s or "").strip().upper()
        if c and c not in seen:
            seen.add(c)
            norm_syms.append(c)

    if len(norm_syms) < 2:
        return []

    warnings: List[Dict[str, Any]] = []
    for t in VERSIONED_THEMES.values():
        member_set = {c["symbol"] for c in t["constituents"]}
        matched = [s for s in norm_syms if s in member_set]
        if len(matched) >= 2:
            share_pct = round(100.0 * len(matched) / len(norm_syms), 1)
            severity = "HIGH" if len(matched) >= 3 or share_pct >= 50.0 else "MODERATE"
            warnings.append(
                {
                    "theme_id": t["theme_id"],
                    "theme_name_zh": t["name_zh"],
                    "matched_symbols": matched,
                    "matched_count": len(matched),
                    "portfolio_share_pct": share_pct,
                    "severity": severity,
                    "plain_warning_zh": (
                        f"你有 {len(matched)} 只标的（{'、'.join(matched)}）都属于「{t['name_zh']}」主线，"
                        f"占比 {share_pct:.0f}%，遇到行业回调时容易一起波动。"
                    ),
                }
            )
    warnings.sort(key=lambda w: (-w["matched_count"], -w["portfolio_share_pct"]))
    return warnings
