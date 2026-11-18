import json
from datetime import datetime, timezone
from typing import Dict, Any, List
from database import SessionLocal
from models.signal import DailyBrief, TradeSignal
from data_gateway.gateway import gateway
from scoring.fusion import ScoreFusionEngine
from decision.matrix import DecisionMatrixEngine

class DailyBriefGenerator:
    """
    Generates professional Daily Research Brief (08:00 AM BJT) adhering to US market sessions.
    Triages L1 Risk Exits, L2 Trade Setups, and L3 Watchlist Momentum.
    """

    @classmethod
    def generate(cls, universe: List[str] = None) -> Dict[str, Any]:
        from config import settings
        test_universe = universe or settings.DEFAULT_UNIVERSE
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        
        # 1. Fetch Market Overview
        overview = gateway.get_market_overview()
        indices = overview.get("indices", {})
        spy = indices.get("SPY", {})
        qqq = indices.get("QQQ", {})
        dia = indices.get("DIA", {})
        vix = indices.get("^VIX", {})

        l1_signals = []
        l2_signals = []
        l3_signals = []

        # 2. Evaluate all symbols in universe
        for sym in test_universe:
            try:
                scores = ScoreFusionEngine.evaluate_symbol(sym, save_to_db=False)
                decision = DecisionMatrixEngine.evaluate(sym, scores)
                item = {
                    "symbol": sym,
                    "price": scores["price"],
                    "change_pct": scores["change_percent"],
                    "investment_score": scores["investment_score"],
                    "timing_score": scores["timing_score"],
                    "risk_score": scores["risk_score"],
                    "composite_score": scores["composite_score"],
                    "title": decision["title"],
                    "rationale": decision["rationale"],
                    "action": decision["action_required"]
                }
                if decision["level"] == "L1":
                    l1_signals.append(item)
                elif decision["level"] == "L2":
                    l2_signals.append(item)
                else:
                    l3_signals.append(item)
            except Exception as e:
                continue

        # 3. Assemble Markdown Report
        md_lines = [
            f"# QuantPilot AI · 每日投研与量化晨报 ({date_str})",
            "",
            "## 📊 1. 全球市场概览与情绪基调",
            f"- **标普500 (SPY)**: ${spy.get('price', 0):.2f} ({spy.get('change_percent', 0):+.2f}%)",
            f"- **纳斯达克100 (QQQ)**: ${qqq.get('price', 0):.2f} ({qqq.get('change_percent', 0):+.2f}%)",
            f"- **道琼斯 (DIA)**: ${dia.get('price', 0):.2f} ({dia.get('change_percent', 0):+.2f}%)",
            f"- **恐慌指数 (VIX)**: {vix.get('price', 18.0):.2f} | 市场情绪状态: `{overview.get('market_regime', 'NORMAL')}`",
            "",
            f"## 🔴 2. L1 风险预警与止损退出 ({len(l1_signals)} 条)",
        ]
        if l1_signals:
            for s in l1_signals:
                md_lines.append(f"- **{s['symbol']}**: ${s['price']:.2f} ({s['change_pct']:+.2f}%) · 风险评分: `{s['risk_score']}` · **{s['rationale']}**")
        else:
            md_lines.append("- 当前核心股票池未触发 L1 强制止损/高风险退出警报。")

        md_lines.extend([
            "",
            f"## 🟢 3. L2 正式量化交易机会 ({len(l2_signals)} 条)",
        ])
        if l2_signals:
            for s in l2_signals:
                md_lines.append(f"- **{s['symbol']}**: ${s['price']:.2f} ({s['change_pct']:+.2f}%) | 价值:`{s['investment_score']}` 时机:`{s['timing_score']}` 风险:`{s['risk_score']}` → **建议生成入场计划**。")
        else:
            md_lines.append("- 今日未触发强信号 L2 买入机会，维持纪律等待右侧结构。")

        md_lines.extend([
            "",
            f"## 🟡 4. L3 日常自选跟踪与动量异动 ({len(l3_signals)} 条)",
        ])
        for s in l3_signals[:6]:
            md_lines.append(f"- **{s['symbol']}**: ${s['price']:.2f} ({s['change_pct']:+.2f}%) | 综合评分:`{s['composite_score']}` · {s['rationale']}")

        md_lines.extend([
            "",
            "## 📋 5. 今日行动指南与风控纪律",
            "1. 严格遵守单笔交易风险预算上限 (1.5% 账户权益)，禁止主观重仓。",
            "2. 所有 L2 信号订单需在交易中心经人工复核风险收益比 (≥ 2.0:1) 后执行模拟下单。",
            "3. 关注盘前宏观利率与重点财报日程发布。",
            "",
            "---",
            "*QuantPilot AI 自动生成 · 数据来源: 统一金融数据网关 · 严禁使用虚假/合成数据*"
        ])

        full_md = "\n".join(md_lines)

        result = {
            "date": date_str,
            "market_overview": overview,
            "l1_count": len(l1_signals),
            "l2_count": len(l2_signals),
            "l3_count": len(l3_signals),
            "l1_signals": l1_signals,
            "l2_signals": l2_signals,
            "l3_signals": l3_signals,
            "markdown": full_md
        }

        # Persist to database
        db = SessionLocal()
        try:
            record = db.query(DailyBrief).filter_by(date_str=date_str).first()
            if not record:
                record = DailyBrief(date_str=date_str)
                db.add(record)
            record.market_overview_json = json.dumps(overview)
            record.l1_count = len(l1_signals)
            record.l2_count = len(l2_signals)
            record.l3_count = len(l3_signals)
            record.full_markdown = full_md
            db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()

        return result
