from typing import Dict, Any, List, Optional
from datetime import datetime, timezone

from data_gateway.bar_validation import validate_bar_series
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity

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
            norm_iv = str(interval or "1d").strip().lower()
            allowed_ivs = [str(iv).strip().lower() for iv in supported_intervals if str(iv).strip()]
            if allowed_ivs and norm_iv not in allowed_ivs:
                return GateCheckResult(
                    False,
                    f"策略周期不匹配：当前选择 {norm_iv}，而策略 {strategy_name} 仅支持 {', '.join(allowed_ivs)}",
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

        try:
            ident = resolve_symbol_identity(symbol)
            market = ident["market"]
            timezone_name = ident["timezone"]
        except InvalidSymbolError:
            market = None
            timezone_name = "UTC"

        validation = validate_bar_series(
            bars,
            interval=interval,
            market=market,
            timezone_name=timezone_name,
            now_utc=datetime.now(timezone.utc),
            require_closed=False,
        )
        if validation.rejections:
            first = validation.rejections[0]
            return GateCheckResult(
                False,
                (
                    f"第 {first.index} 根 K 线非法 [{first.code}]：{first.message}；"
                    "已拒绝进入回测"
                ),
                "请从原始行情源重新获取并通过 OHLCV 校验后再回测",
                {
                    "symbol": symbol,
                    "strategy": strategy_name,
                    "bar_validation": validation.metadata(),
                    "rejection_codes": validation.rejection_codes,
                },
            )

        return GateCheckResult(
            True,
            "闸口校验通过",
            "",
            {
                "symbol": symbol,
                "strategy": strategy_name,
                "bars_count": len(bars),
                "data_range": f"{bars[0]['date']} 至 {bars[-1]['date']}",
                "initial_capital": initial_capital,
                "bar_validation": validation.metadata(),
            }
        )
