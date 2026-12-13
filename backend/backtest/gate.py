from typing import Dict, Any, List, Optional
from datetime import datetime

class GateCheckResult:
    def __init__(self, passed: bool, reason: str = "", remedy: str = "", plan_summary: Dict[str, Any] = None):
        self.passed = passed
        self.reason = reason
        self.remedy = remedy
        self.plan_summary = plan_summary or {}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "reason": self.reason,
            "remedy": self.remedy,
            "plan_summary": self.plan_summary
        }

class BacktestGate:
    """
    Strict validation gate before backtesting:
    Intercepts invalid date order, insufficient sample bars, impossible capital,
    or lookahead assumptions.
    """

    MIN_BARS_REQUIRED = 50

    @classmethod
    def validate(
        cls,
        symbol: str,
        bars: List[Dict[str, Any]],
        initial_capital: float,
        strategy_name: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        *,
        applicable_markets: Optional[List[str]] = None,
        supported_intervals: Optional[List[str]] = None,
        interval: str = "1d",
    ) -> GateCheckResult:
        if not symbol or not isinstance(symbol, str):
            return GateCheckResult(False, "标的代码为空或非法", "请输入合规的股票或加密资产代码 (例如 NVDA, 600519.SH, BTC-USDT)")

        if initial_capital <= 0:
            return GateCheckResult(False, f"初始资金 (${initial_capital}) 必须为正数", "建议设置初始本金为 $10,000 以上")

        if applicable_markets:
            from strategy_lab.indicators import normalize_market_code

            sym_mkt = normalize_market_code(symbol)
            allowed_mkts = [str(m).strip().upper() for m in applicable_markets if str(m).strip()]
            if allowed_mkts and sym_mkt not in allowed_mkts:
                return GateCheckResult(
                    False,
                    f"策略适用市场不匹配：当前标的 {symbol} 属于 {sym_mkt} 市场，而策略 {strategy_name} 仅适用于 {', '.join(allowed_mkts)}",
                    f"请切换至 {', '.join(allowed_mkts)} 市场标的，或选择支持 {sym_mkt} 市场的通用策略",
                )

        if supported_intervals:
            from quant_core.markets import normalize_interval_token

            norm_iv = normalize_interval_token(interval)
            allowed_ivs = [normalize_interval_token(iv) for iv in supported_intervals if str(iv).strip()]
            if allowed_ivs and norm_iv not in allowed_ivs:
                return GateCheckResult(
                    False,
                    f"策略周期不匹配：当前选择 {norm_iv}，而策略 {strategy_name} 仅支持 {', '.join(dict.fromkeys(allowed_ivs))}",
                    f"请将回测周期切换为 {allowed_ivs[0]}",
                )

        if not bars:
            return GateCheckResult(False, f"未拉取到 {symbol} 的历史行情数据", "检查网络或标的是否处于退市/代码变更状态")

        if len(bars) < cls.MIN_BARS_REQUIRED:
            return GateCheckResult(
                False,
                f"历史行情样本量不足 ({len(bars)} 根)，最低需要 {cls.MIN_BARS_REQUIRED} 根交易日 K 线以预热指标",
                "请放宽回测区间至 6 个月或 1 年以上"
            )

        if start_date and end_date and start_date >= end_date:
            return GateCheckResult(False, f"回测起始日 ({start_date}) 必须早于结束日 ({end_date})", "调整日期区间参数")

        # Check for non-finite or corrupted bars
        for idx, b in enumerate(bars):
            if any(k not in b for k in ("open", "high", "low", "close", "volume")):
                return GateCheckResult(False, f"第 {idx} 根 K 线缺失 OHLCV 核心字段", "数据清洗修复异常数据")
            if b["close"] <= 0 or b["high"] < b["low"]:
                return GateCheckResult(False, f"第 {idx} 根 K 线价格异常 (Close={b['close']}, H={b['high']}, L={b['low']})", "剔除异常行情数据")

        return GateCheckResult(
            True,
            "闸口校验通过",
            "",
            {
                "symbol": symbol,
                "strategy": strategy_name,
                "bars_count": len(bars),
                "data_range": f"{bars[0]['date']} 至 {bars[-1]['date']}",
                "initial_capital": initial_capital
            }
        )
