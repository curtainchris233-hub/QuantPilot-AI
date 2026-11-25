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
        from runtime_config import get_runtime_config
        test_universe = universe or get_runtime_config().get("default_universe") or settings.DEFAULT_UNIVERSE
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
        failed = []

        # 2. Evaluate all symbols in universe
        methods_seen = set()
        partial_fundamentals = []
        for sym in test_universe:
            try:
                scores = ScoreFusionEngine.evaluate_symbol(sym, save_to_db=False)
                if scores.get("data_quality", {}).get("score_status") == "UNAVAILABLE":
                    failed.append({"symbol": sym, "reason": "行情不可用"})
                    continue
                inv_prov = (scores.get("provenance") or {}).get("investment") or {}
                methods_seen.add(inv_prov.get("method") or "measured_v2")
                if inv_prov.get("unavailable_inputs"):
                    partial_fundamentals.append(sym)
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
                failed.append({"symbol": sym, "reason": type(e).__name__})
                continue

        # 3. Assemble Markdown Report.
        # INDEX LINE RULE: never fall back to 0 / 18.0. If the index quote is
        # missing we must print an explicit unavailable line, because a printed
        # "$0.00" or fabricated VIX would read as real market data.
        def index_line(label: str, quote: Dict[str, Any]) -> str:
            price = quote.get("price")
            chg = quote.get("change_percent")
            if price is None or not isinstance(price, (int, float)) or price <= 0:
                return f"- **{label}**: 行情不可用（本次未取得有效报价，请勿据此判断市场）"
            if chg is None or not isinstance(chg, (int, float)):
                return f"- **{label}**: ${price:.2f}（涨跌幅不可用）"
            return f"- **{label}**: ${price:.2f} ({chg:+.2f}%)"

        regime = overview.get("market_regime")
        md_lines = [
            f"# QuantPilot AI · 每日投研与量化晨报 ({date_str})",
            "",
            "## 📊 1. 全球市场概览与情绪基调",
            index_line("标普500 (SPY)", spy),
            index_line("纳斯达克100 (QQQ)", qqq),
            index_line("道琼斯 (DIA)", dia),
            index_line("恐慌指数 (VIX)", vix),
            (
                f"- 市场情绪状态: `{regime}`"
                if regime
                else "- 市场情绪状态: 不可用（未取得波动率数据）"
            ),
            "",
            f"## 🔴 2. L1 风险预警与止损退出 ({len(l1_signals)} 条)",
        ]
        if l1_signals:
            for s in l1_signals:
                md_lines.append(f"- **{s['symbol']}**: ${s['price']:.2f} ({s['change_pct']:+.2f}%) · 风险评分: `{s['risk_score']}` · **{s['rationale']}**")
        else:
            if failed:
                md_lines.append(f"- 本次检查有 {len(failed)} 只标的数据缺失/评估失败，因此不构成「无风险」结论。失败标的: {', '.join(f['symbol'] for f in failed)}")
            else:
                md_lines.append("- 本次检查覆盖全部标的且全部评估成功，未发现触发 L1 规则的标的。")

        md_lines.extend([
            "",
            f"## 🟠 3. L2 待复核交易计划 ({len(l2_signals)} 条)",
        ])
        if l2_signals:
            for s in l2_signals:
                md_lines.append(
                    f"- **{s['symbol']}**: ${s['price']:.2f} ({s['change_pct']:+.2f}%) | "
                    f"价值:`{s['investment_score']}` 时机:`{s['timing_score']}` 风险:`{s['risk_score']}` "
                    f"→ 规则已触发，需人工复核价格、仓位与风险预算后再决定是否生成计划。"
                )
        else:
            md_lines.append("- 今日没有标的满足 L2 触发条件。这只代表规则未触发，不代表建议买入任何标的。")

        md_lines.extend([
            "",
            f"## 🟡 4. L3 日常自选跟踪与动量异动 ({len(l3_signals)} 条)",
        ])
        for s in l3_signals[:6]:
            md_lines.append(f"- **{s['symbol']}**: ${s['price']:.2f} ({s['change_pct']:+.2f}%) | 综合评分:`{s['composite_score']}` · {s['rationale']}")

        method_str = ", ".join(sorted(methods_seen)) if methods_seen else "measured_v2"
        if partial_fundamentals:
            data_note = (
                f"三维评分采用真实财报与行情实测模型（{method_str}）；"
                f"{', '.join(partial_fundamentals)} 存在部分财报字段缺失，缺失子项已按中性 50 分降级并在个股溯源中披露。"
            )
        else:
            data_note = (
                f"三维评分采用真实财报与行情实测模型（{method_str}），所有数值均来自多源数据网关实测，"
                "缺失项已显式标注为不可用；本晨报由规则拼装，非投资建议。"
            )

        md_lines.extend([
            "",
            "## 📋 5. 今日行动指南与风控纪律",
            "1. 严格遵守单笔交易风险预算上限 (1.5% 账户权益)，禁止主观重仓。",
            "2. L2 只是「需要人工复核」的候选，不是买入指令；须先核对价格、仓位与风险收益比 (≥ 2.0:1) 才可模拟下单。",
            "3. 关注盘前宏观利率与重点财报日程发布。",
            "",
            "---",
            (
                f"*QuantPilot AI 规则化生成（非 AI 研报结论，非投资建议）· 评分口径: {method_str} · "
                "数据来源: 统一金融数据网关 · 所有数值均来自实盘接口，缺失项已显式标注为不可用*"
            ),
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
            "failed_signals": failed,
            "failed_count": len(failed),
            "markdown": full_md,
            "data_note": data_note,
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
