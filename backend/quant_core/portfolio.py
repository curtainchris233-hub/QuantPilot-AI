"""组合目标权重契约（quant_core v1.0.0）· 策略决策 → 可执行目标仓位

本模块是平台内**唯一**的「策略观点 → 组合目标权重」实现。回测、扫描、模拟交易
都必须经由这里得到目标仓位，禁止在各自入口里另写一套权重归一、约束裁剪或换手控制。

设计约定（与 quant_core 其它模块一致）：

1. **纯函数、确定性**：不读时间、不读全局状态、不用随机数。同样的输入（含字典顺序
   不同的候选）必须给出逐位相同的结果。调用方传入 `as_of` / `as_of_bar`，模块只做
   盖章，不自行推断"现在"。
2. **严格因果**：本模块只消费调用方给的、截至 `as_of` 已可用的数据（波动率、评分、
   当前持仓）。未来数据的拦截在 `quant_core.causality` 与数据层完成，这里不做第二次。
3. **缺数据必须排除，不得填 0**：波动率缺失 / 非有限 / ≤0、评分缺失（NaN/None）的标的
   一律进入 `diagnostics.excluded`，绝不按 0 权重参与归一后再悄悄放大其它标的。
4. **约束只减不增**：所有约束按固定顺序执行，每一步只会降低敞口或保持不动；
   每次削减都写一条 `ConstraintHit`（约束名、范围、before、after、原因），
   因此任何权重都能回答"为什么是 X、被谁削减"。
5. **市场规则不复制**：本模块只认识抽象的「最小交易单位」（`lot_size` / `qty_step` /
   `min_qty`），具体数值由调用方从既有真源注入，例如 A 股 100 股（`lot_size=100`）、
   美股 1 股（默认 `qty_step=1`）、港股按每手、加密按交易所 step。整手与最小变动
   取更严格的一个：`step = max(qty_step, lot_size)`（`lot_size=0` 表示不要求整手）。市场规则的真源在 `backtest.execution_model`
   （`resolve_market_execution_spec`）与 `trading.quantizer`，本模块**不内置市场表**，
   避免出现第二份会漂移的口径。
6. **多策略冲突不静默抵消**：同一标的被多个策略给出相反方向时，先记录每个来源的
   贡献（`StrategyContribution`）与多空占比（`ConflictReport`）；冲突比超过阈值时
   默认把该标的压到 0 并在 diagnostics 里写明，而不是让两个策略互相"吃掉"后无人知道。

典型用法::

    from quant_core import portfolio as pf

    momentum = pf.inverse_volatility(
        [pf.Candidate("AAPL", volatility=0.22), pf.Candidate("MSFT", volatility=0.18)],
        strategy_id="momentum",
    )
    value = pf.score_proportional(
        [pf.Candidate("AAPL", score=2.5), pf.Candidate("MSFT", score=1.0)],
        strategy_id="value",
    )
    target = pf.build_portfolio_target(
        as_of="2026-03-02",
        proposals=[momentum, value],
        strategy_slices={"momentum": 0.6, "value": 0.4},
        spec=pf.PortfolioSpec(max_symbol_weight=0.25, cash_buffer=0.05,
                              equity=100_000.0, prices={"AAPL": 210.0, "MSFT": 420.0}),
        current_weights={"AAPL": 0.10},
    )
    print(target.weight_map, target.cash_weight)
    print(target.explain("AAPL"))      # 为什么是 0.25、被哪条约束削减、来源各多少
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

_EPS = 1e-12

#: 内置权重方案的规范名。`WeightProposal.scheme` 允许自定义字符串（例如 "manual"），
#: 但推荐使用下列名字，便于日志与诊断统一。
SCHEMES: tuple[str, ...] = (
    "equal_weight",
    "inverse_volatility",
    "rank_proportional",
    "score_proportional",
)

#: 约束执行顺序（诊断与文档共用，避免"顺序靠记忆"）。见 `build_portfolio_target`。
CONSTRAINT_ORDER: tuple[str, ...] = (
    "strategy_conflict",     # 多空冲突压平
    "short_disallowed",      # 只做多模式裁掉负敞口
    "max_symbol_weight",     # 单标的上限
    "max_gross_exposure",    # 总敞口上限
    "cash_buffer",           # 现金缓冲（与总敞口取更紧的一条）
    "min_notional",          # 最小名义额
    "min_trade_threshold",   # 最小调仓阈值（避免抖动）
    "max_turnover",          # 单次换手上限
    "trading_unit",          # 整手 / 最小交易单位（最后执行，只会向下取整）
)

BOOK_SCOPE = "__portfolio__"

#: 组合目标模型标识。回测、部署预览与模拟下单统一走 `build_portfolio_target`，
#: 每条信号把该标识与上限写进 detail_json，事后可以回答"这个仓位是按哪套口径算的"。
#: 换算法必须同时改这个版本号，否则历史信号会被错误归因。
NORMALIZATION_MODEL = "build_portfolio_target.v1"


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def _finite(value: Any) -> float | None:
    """把任意输入转成有限 float；None / NaN / inf / 非数字统一返回 None。"""
    if value is None:
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _require_range(
    value: Any,
    name: str,
    *,
    low: float | None = None,
    high: float | None = None,
    low_open: bool = False,
    high_open: bool = False,
) -> float:
    out = _finite(value)
    if out is None:
        raise ValueError(f"{name} 必须是有限数，收到 {value!r}")
    if low is not None and (out < low or (low_open and out == low)):
        raise ValueError(f"{name} 必须 {'>' if low_open else '>='} {low}，收到 {out}")
    if high is not None and (out > high or (high_open and out == high)):
        raise ValueError(f"{name} 必须 {'<' if high_open else '<='} {high}，收到 {out}")
    return out


# ---------------------------------------------------------------------------
# 输入：候选与单策略提案
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    """一个策略对单个标的的输入。

    `score`：越大越看好的打分（rank_proportional / score_proportional 使用）。
    `volatility`：该标的的波动率（inverse_volatility 使用），必须 > 0。
    `returns`：可选的收益序列；`volatility` 为空时用它算总体标准差（ddof=0）。
    三者都可以是 None —— 缺失数据由方案函数**明确排除**，不做 0 填充。
    """

    symbol: str
    score: float | None = None
    volatility: float | None = None
    returns: Sequence[float] | None = None
    reason: str = ""

    def __post_init__(self) -> None:
        if not str(self.symbol or "").strip():
            raise ValueError("Candidate.symbol 不能为空")

    @property
    def key(self) -> str:
        return str(self.symbol).strip()


@dataclass(frozen=True)
class ExcludedSymbol:
    """被排除的标的及原因；`reason` 是稳定的机器可读码，`detail` 给人看。"""

    symbol: str
    reason: str
    detail: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"symbol": self.symbol, "reason": self.reason, "detail": self.detail}


@dataclass(frozen=True)
class WeightProposal:
    """单个策略给出的权重（未乘资金切片、未做组合约束）。

    `weights` 允许负数（做空策略）；是否允许负敞口由 `PortfolioSpec.allow_short`
    在组合层决定，组合层会显式拒绝或显式裁剪并记录，不会静默处理。
    `weights` 的绝对值之和不得超过 `gross_target`（默认 1.0），否则直接报错 ——
    "权重和 > 1" 属于上游 bug，不应被悄悄归一到 1。
    """

    strategy_id: str
    scheme: str
    weights: Mapping[str, float]
    gross_target: float = 1.0
    excluded: tuple[ExcludedSymbol, ...] = ()
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not str(self.strategy_id or "").strip():
            raise ValueError("WeightProposal.strategy_id 不能为空")
        if not str(self.scheme or "").strip():
            raise ValueError(f"{self.strategy_id}: scheme 不能为空")
        target = _require_range(self.gross_target, "gross_target", low=0.0, low_open=True)
        total = 0.0
        for symbol, weight in self.weights.items():
            if not str(symbol or "").strip():
                raise ValueError(f"{self.strategy_id}: 权重里出现空 symbol")
            value = _finite(weight)
            if value is None:
                raise ValueError(f"{self.strategy_id}: {symbol} 的权重必须是有限数，收到 {weight!r}")
            total += abs(value)
        if total > target + 1e-9:
            raise ValueError(
                f"{self.strategy_id}: 权重绝对值之和 {total:.6f} 超过 gross_target {target:.6f}；"
                "请先归一化，不要依赖组合层悄悄裁剪"
            )

    @property
    def gross(self) -> float:
        return sum(abs(float(v)) for v in self.weights.values())

    def weight_of(self, symbol: str) -> float:
        return float(self.weights.get(str(symbol), 0.0))

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_id": self.strategy_id,
            "scheme": self.scheme,
            "weights": {str(k): float(v) for k, v in self.weights.items()},
            "gross_target": float(self.gross_target),
            "excluded": [e.to_dict() for e in self.excluded],
            "notes": list(self.notes),
        }


def _unique_symbols(candidates: Sequence[Candidate]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in candidates:
        if not isinstance(item, Candidate):
            raise TypeError(f"候选必须是 Candidate，收到 {type(item)!r}")
        key = item.key
        if key in seen:
            raise ValueError(f"候选里出现重复 symbol：{key}")
        seen.add(key)
        out.append(key)
    return out


def _volatility_from_returns(returns: Sequence[float]) -> tuple[float | None, str | None]:
    """由收益序列算总体标准差（ddof=0），并区分"缺数据"的几种原因。

    返回 `(volatility, None)` 或 `(None, reason)`：
    - `invalid_returns`：序列里有非数字 / NaN / inf（脏数据整条排除，不静默跳过某个点）；
    - `insufficient_returns`：有效点少于 2 个，无法算波动；
    - `non_positive_volatility`：序列恒定，标准差为 0（无法取倒数，不能当"低波动"归一）。
    """
    values: list[float] = []
    for item in returns:
        value = _finite(item)
        if value is None:
            return None, "invalid_returns"
        values.append(value)
    if len(values) < 2:
        return None, "insufficient_returns"
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    vol = math.sqrt(variance)
    if vol <= 0:
        return None, "non_positive_volatility"
    return vol, None


def _empty_proposal(
    strategy_id: str,
    scheme: str,
    gross_target: float,
    excluded: Sequence[ExcludedSymbol],
    note: str,
) -> WeightProposal:
    return WeightProposal(
        strategy_id=strategy_id,
        scheme=scheme,
        weights={},
        gross_target=gross_target,
        excluded=tuple(excluded),
        notes=(note,),
    )


# ---------------------------------------------------------------------------
# 权重方案（单策略内部）
# ---------------------------------------------------------------------------


def equal_weight(
    candidates: Sequence[Candidate],
    *,
    strategy_id: str = "default",
    gross_target: float = 1.0,
) -> WeightProposal:
    """等权：每个候选 `gross_target / n`。不需要 score / volatility。"""
    target = _require_range(gross_target, "gross_target", low=0.0, low_open=True)
    symbols = _unique_symbols(candidates)
    if not symbols:
        return _empty_proposal(strategy_id, "equal_weight", target, (), "空候选：未生成任何目标")
    weight = target / len(symbols)
    return WeightProposal(strategy_id, "equal_weight", {s: weight for s in symbols}, target)


def inverse_volatility(
    candidates: Sequence[Candidate],
    *,
    strategy_id: str = "default",
    gross_target: float = 1.0,
) -> WeightProposal:
    """逆波动率：`w_i ∝ 1/σ_i`，归一后乘 `gross_target`。

    波动率来源：优先用 `volatility`；为空时用 `returns` 算总体标准差（ddof=0）。
    缺数据的处理（**排除而不是填 0**）：
    - `volatility` 为 None / NaN / inf / 非数字且没有可用 `returns` → 排除，
      reason=`missing_volatility`；
    - `returns` 含非有限值 → `invalid_returns`；少于 2 个点 → `insufficient_returns`；
    - `volatility ≤ 0` → 排除，reason=`non_positive_volatility`（0 波动无法取倒数，
      负波动是脏数据，都不能当成"很小的波动"参与归一）。
    若全部被排除，返回空提案并在 notes 说明，由调用方决定是否空仓。
    """
    target = _require_range(gross_target, "gross_target", low=0.0, low_open=True)
    _unique_symbols(candidates)
    included: list[tuple[str, float]] = []
    excluded: list[ExcludedSymbol] = []
    for item in candidates:
        key = item.key
        vol = _finite(item.volatility)
        if vol is None and item.returns is not None:
            vol, why = _volatility_from_returns(item.returns)
            if vol is None:
                excluded.append(ExcludedSymbol(key, why or "missing_volatility",
                                               f"收益序列无法给出有效波动率（{why}）"))
                continue
        if vol is None:
            excluded.append(ExcludedSymbol(key, "missing_volatility",
                                           f"波动率为空或非有限数：{item.volatility!r}"))
            continue
        if vol <= 0:
            excluded.append(ExcludedSymbol(key, "non_positive_volatility",
                                           f"波动率必须 > 0，收到 {vol!r}"))
            continue
        included.append((key, vol))
    if not included:
        return _empty_proposal(strategy_id, "inverse_volatility", target, excluded,
                               "全部候选缺少可用波动率，未生成任何目标")
    inverse = {key: 1.0 / vol for key, vol in included}
    total = sum(inverse.values())
    return WeightProposal(
        strategy_id,
        "inverse_volatility",
        {key: target * value / total for key, value in inverse.items()},
        target,
        tuple(excluded),
        (),
    )


def rank_proportional(
    candidates: Sequence[Candidate],
    *,
    strategy_id: str = "default",
    gross_target: float = 1.0,
) -> WeightProposal:
    """排名加权：按 score 降序，权重 ∝ (n - 位次)，即第 1 名 n 份、最后一名 1 份。

    口径写死以便复算：
    - score 缺失（None/NaN/inf）→ 排除，reason=`missing_score`，不参与排名；
    - 同分按 symbol 字典序升序，保证确定性；
    - 权重分母 `n(n+1)/2`，第 i 名（0 起）权重 `gross_target * (n-i) / (n(n+1)/2)`。
    """
    target = _require_range(gross_target, "gross_target", low=0.0, low_open=True)
    _unique_symbols(candidates)
    scored: list[tuple[str, float]] = []
    excluded: list[ExcludedSymbol] = []
    for item in candidates:
        key = item.key
        score = _finite(item.score)
        if score is None:
            excluded.append(ExcludedSymbol(key, "missing_score", f"评分为空或非有限数：{item.score!r}"))
            continue
        scored.append((key, score))
    if not scored:
        return _empty_proposal(strategy_id, "rank_proportional", target, excluded,
                               "全部候选缺少可用评分，未生成任何目标")
    scored.sort(key=lambda pair: (-pair[1], pair[0]))
    n = len(scored)
    denom = n * (n + 1) / 2.0
    weights = {key: target * (n - i) / denom for i, (key, _score) in enumerate(scored)}
    return WeightProposal(strategy_id, "rank_proportional", weights, target, tuple(excluded), ())


def score_proportional(
    candidates: Sequence[Candidate],
    *,
    strategy_id: str = "default",
    gross_target: float = 1.0,
) -> WeightProposal:
    """评分加权：`w_i ∝ max(score_i, 0)`，归一后乘 `gross_target`。

    负分 / NaN 处理规则（全平台统一）：
    - NaN / inf / None → 排除，reason=`missing_score`（缺数据，不是"看空"）；
    - `score ≤ 0` → 排除，reason=`non_positive_score`（本方案只表达做多强度；
      看空请用带符号的权重与 `PortfolioSpec(allow_short=True)`，不要用负分对冲）；
    - 全部非正或缺失 → 返回空提案（空仓），不抛错，也不把权重平摊给剩余标的。
    """
    target = _require_range(gross_target, "gross_target", low=0.0, low_open=True)
    _unique_symbols(candidates)
    positive: dict[str, float] = {}
    excluded: list[ExcludedSymbol] = []
    for item in candidates:
        key = item.key
        score = _finite(item.score)
        if score is None:
            excluded.append(ExcludedSymbol(key, "missing_score", f"评分为空或非有限数：{item.score!r}"))
            continue
        if score <= 0:
            excluded.append(ExcludedSymbol(key, "non_positive_score", f"评分 {score!r} ≤ 0，不参与做多权重"))
            continue
        positive[key] = score
    if not positive:
        return _empty_proposal(strategy_id, "score_proportional", target, excluded,
                               "没有正分候选，未生成任何目标")
    total = sum(positive.values())
    weights = {key: target * value / total for key, value in positive.items()}
    return WeightProposal(strategy_id, "score_proportional", weights, target, tuple(excluded), ())


def normalize_and_cap_weights(
    raw_weights: Mapping[str, Any],
    max_symbol_weight: float,
    *,
    min_weight: float = 1e-6,
    max_iterations: int = 12,
) -> dict[str, float]:
    """把策略给出的原始权重归一化，并把单标的上限裁到 max_symbol_weight。

    这是"策略权重 → 组合权重"的规范化原语，过去写在
    engine.portfolio_backtester._apply_weight_cap 里；现在唯一实现在 quant_core，
    回测与部署模拟盘都调用这里，禁止再各写一份归一/裁剪。

    规则（与历史实现逐位一致，迁移期不改变任何回测数字）：

    1. 只接受有限且 > min_weight 的正权重；其余丢弃（不做 0 填充或均值填充）。
    2. 按总和归一。
    3. 上限 cap = min(1, max(0.05, max_symbol_weight or 1))。
    4. 只有一个标的、或 cap >= 1、或 n * cap < 1（保留现金缓冲）时，
       直接按 cap 裁剪，不再分配。
    5. 其余情况把超限部分按"未达上限标的的权重大小"等比回补，最多迭代
       max_iterations 轮；每轮只会把权重从超限标的移出，不会新增标的。
    6. 结果四舍五入到 6 位并丢弃 <= min_weight 的项。

    注意：这里的"回补"是历史行为；build_portfolio_target 的
    max_symbol_weight 约束遵循"只减不增"，不做回补。两者用途不同：
    本函数用于已有策略权重的规范化，目标仓位链用于多策略合成。
    """
    clean: dict[str, float] = {}
    for key, value in (raw_weights or {}).items():
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number) and number > float(min_weight):
            clean[str(key)] = number
    if not clean:
        return {}
    total = sum(clean.values())
    if total <= 0:
        return {}
    weights = {symbol: value / total for symbol, value in clean.items()}

    cap = min(1.0, max(0.05, float(max_symbol_weight or 1.0)))
    if len(weights) == 1 or cap >= 1.0:
        return {symbol: min(cap, value) for symbol, value in weights.items()}
    if len(weights) * cap < 1.0 - 1e-9:
        return {symbol: min(cap, value) for symbol, value in weights.items()}

    for _ in range(max(1, int(max_iterations))):
        over = {symbol: value - cap for symbol, value in weights.items() if value > cap + 1e-9}
        if not over:
            break
        excess = sum(over.values())
        for symbol in over:
            weights[symbol] = cap
        under = [symbol for symbol, value in weights.items() if value < cap - 1e-9]
        if not under:
            break
        under_sum = sum(weights[symbol] for symbol in under)
        if under_sum <= 1e-12:
            share = excess / len(under)
            for symbol in under:
                weights[symbol] += share
        else:
            for symbol in under:
                weights[symbol] += excess * (weights[symbol] / under_sum)
    return {
        symbol: round(value, 6)
        for symbol, value in weights.items()
        if value > float(min_weight)
    }


# ---------------------------------------------------------------------------
# 组合规格、诊断记录
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PortfolioSpec:
    """组合层规格：约束阈值与交易单位。

    交易单位由调用方注入（本模块不内置市场表）：A 股 `lot_size=100`、美股 1 股、
    港股按每手、加密按交易所 `qty_step`。实际取整步长 `step = max(qty_step, lot_size)`；
    `lot_size=0`（默认）表示不要求整手，此时只按 `qty_step` 取整。
    `equity` 与 `prices` 都给出时才会执行最小名义额与整手换算；缺少时跳过并在
    diagnostics.notes 里写明，不伪造。
    """

    max_symbol_weight: float = 0.25
    max_gross_exposure: float = 1.0
    cash_buffer: float = 0.0
    min_notional: float = 0.0
    min_trade_threshold: float = 0.0
    max_turnover: float | None = None
    allow_short: bool = False
    lot_size: float = 0.0
    qty_step: float = 1.0
    min_qty: float = 0.0
    equity: float | None = None
    prices: Mapping[str, float] | None = None

    def __post_init__(self) -> None:
        _require_range(self.max_symbol_weight, "max_symbol_weight", low=0.0, high=1.0, low_open=True)
        _require_range(self.max_gross_exposure, "max_gross_exposure", low=0.0, low_open=True)
        _require_range(self.cash_buffer, "cash_buffer", low=0.0, high=1.0, high_open=True)
        _require_range(self.min_notional, "min_notional", low=0.0)
        _require_range(self.min_trade_threshold, "min_trade_threshold", low=0.0, high=1.0, high_open=True)
        if self.max_turnover is not None:
            _require_range(self.max_turnover, "max_turnover", low=0.0, low_open=True)
        _require_range(self.lot_size, "lot_size", low=0.0)
        _require_range(self.qty_step, "qty_step", low=0.0, low_open=True)
        _require_range(self.min_qty, "min_qty", low=0.0)
        if self.equity is not None:
            _require_range(self.equity, "equity", low=0.0, low_open=True)
        if self.prices is not None:
            for symbol, price in self.prices.items():
                if not str(symbol or "").strip():
                    raise ValueError("prices 里出现空 symbol")
                _require_range(price, f"prices[{symbol}]", low=0.0, low_open=True)


@dataclass(frozen=True)
class ConstraintHit:
    """一次约束削减：谁、在哪、从多少到多少、为什么。"""

    constraint: str
    scope: str
    before: float
    after: float
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "constraint": self.constraint,
            "scope": self.scope,
            "before": float(self.before),
            "after": float(self.after),
            "detail": self.detail,
        }


@dataclass(frozen=True)
class StrategyContribution:
    """单个策略对单个标的的原始贡献与按切片分摊后的贡献（追溯用）。"""

    symbol: str
    strategy_id: str
    raw_weight: float
    slice_weight: float
    netted_weight: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "strategy_id": self.strategy_id,
            "raw_weight": float(self.raw_weight),
            "slice_weight": float(self.slice_weight),
            "netted_weight": float(self.netted_weight),
        }


@dataclass(frozen=True)
class ConflictReport:
    """同一标的上的多空来源对比。

    `conflict_ratio = 2 * min(多头合计, 空头合计) / (多头合计 + 空头合计)`，取值 0..1：
    0 表示只有一边，1 表示多空完全对冲。超过阈值时按 `resolution` 处理：
    `flattened`（压到 0，默认）或 `netted`（保留净额）。
    """

    symbol: str
    long_weight: float
    short_weight: float
    conflict_ratio: float
    threshold: float
    resolution: str

    @property
    def flattened(self) -> bool:
        """是否因冲突超阈值被压平（而不是保留净额）。"""
        return self.resolution == "flattened"

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "long_weight": float(self.long_weight),
            "short_weight": float(self.short_weight),
            "conflict_ratio": float(self.conflict_ratio),
            "threshold": float(self.threshold),
            "resolution": self.resolution,
        }


@dataclass(frozen=True)
class TurnoverReport:
    """换手控制结果：调仓前后、差额、被阈值挡住的标的、单边换手。"""

    current_weights: Mapping[str, float]
    pre_turnover_weights: Mapping[str, float]
    deltas: Mapping[str, float]
    held: tuple[str, ...]
    raw_one_way_turnover: float
    one_way_turnover: float
    cap: float | None
    scaled: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "current_weights": {k: float(v) for k, v in self.current_weights.items()},
            "pre_turnover_weights": {k: float(v) for k, v in self.pre_turnover_weights.items()},
            "deltas": {k: float(v) for k, v in self.deltas.items()},
            "held": list(self.held),
            "raw_one_way_turnover": float(self.raw_one_way_turnover),
            "one_way_turnover": float(self.one_way_turnover),
            "cap": None if self.cap is None else float(self.cap),
            "scaled": bool(self.scaled),
        }


@dataclass(frozen=True)
class PortfolioDiagnostics:
    """一次组合目标的全量解释材料。`explain(symbol)` 回答"为什么是这个权重"。"""

    as_of: str
    universe: tuple[str, ...]
    raw_net_weights: Mapping[str, float]
    final_weights: Mapping[str, float]
    cash_weight: float
    contributions: tuple[StrategyContribution, ...] = ()
    conflicts: tuple[ConflictReport, ...] = ()
    constraints: tuple[ConstraintHit, ...] = ()
    excluded: tuple[ExcludedSymbol, ...] = ()
    turnover: TurnoverReport | None = None
    notes: tuple[str, ...] = ()

    def constraint_log(self, symbol: str | None = None) -> tuple[ConstraintHit, ...]:
        if symbol is None:
            return self.constraints
        key = str(symbol)
        return tuple(h for h in self.constraints if h.scope == key)

    def explain(self, symbol: str) -> str:
        """用一句话回答：这个标的最终权重是多少、来源是谁、被哪条约束削减过。"""
        key = str(symbol or "").strip()
        weight = self.final_weights.get(key)
        if weight is None:
            for item in self.excluded:
                if item.symbol == key:
                    detail = item.detail or "见 diagnostics"
                    return f"{key} 未进入目标：{item.reason}（{detail}）"
            if key in self.raw_net_weights:
                return (
                    f"{key} 在候选内但最终权重为 0：原始净额 "
                    f"{self.raw_net_weights.get(key, 0.0):+.6f}，见约束记录"
                )
            return f"{key} 不在本次任何策略候选中"

        parts = [
            f"{key} 目标权重 {float(weight):.6f}"
            f"（原始净额 {float(self.raw_net_weights.get(key, 0.0)):+.6f}，组合现金 {self.cash_weight:.6f}）"
        ]
        sources = [c for c in self.contributions if c.symbol == key]
        if sources:
            parts.append("来源：" + "、".join(
                f"{c.strategy_id} 权重 {c.raw_weight:+.6f} × 切片 {c.slice_weight:.6f} = {c.netted_weight:+.6f}"
                for c in sources))
        hits = [h for h in self.constraints if h.scope == key]
        if hits:
            parts.append("该标的被约束：" + "；".join(
                f"{h.constraint} {h.before:.6f}→{h.after:.6f}" + (f"（{h.detail}）" if h.detail else "")
                for h in hits))
        book_hits = [h for h in self.constraints if h.scope == BOOK_SCOPE]
        if book_hits:
            parts.append("全组合约束：" + "；".join(
                f"{h.constraint} {h.before:.6f}→{h.after:.6f}" for h in book_hits))
        conflicts = [c for c in self.conflicts if c.symbol == key]
        if conflicts:
            parts.append("多空冲突：" + "、".join(
                f"多 {c.long_weight:.6f} vs 空 {c.short_weight:.6f}，比值 {c.conflict_ratio:.6f}"
                f" → {c.resolution}" for c in conflicts))
        if self.turnover is not None and key in self.turnover.held:
            parts.append("因低于最小调仓阈值而保持当前持仓")
        return "；".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "as_of": self.as_of,
            "universe": list(self.universe),
            "raw_net_weights": {k: float(v) for k, v in self.raw_net_weights.items()},
            "final_weights": {k: float(v) for k, v in self.final_weights.items()},
            "cash_weight": float(self.cash_weight),
            "contributions": [c.to_dict() for c in self.contributions],
            "conflicts": [c.to_dict() for c in self.conflicts],
            "constraints": [h.to_dict() for h in self.constraints],
            "excluded": [e.to_dict() for e in self.excluded],
            "turnover": None if self.turnover is None else self.turnover.to_dict(),
            "notes": list(self.notes),
        }


# ---------------------------------------------------------------------------
# 输出：目标权重
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TargetWeight:
    """组合最终给到单个标的的目标权重（已过全部约束）。"""

    symbol: str
    weight: float
    reason: str = ""
    strategy_id: str = "net"
    as_of_bar: int | None = None

    def __post_init__(self) -> None:
        if not str(self.symbol or "").strip():
            raise ValueError("TargetWeight.symbol 不能为空")
        value = _finite(self.weight)
        if value is None:
            raise ValueError(f"{self.symbol}: 目标权重必须是有限数，收到 {self.weight!r}")
        if self.as_of_bar is not None and int(self.as_of_bar) < 0:
            raise ValueError(f"{self.symbol}: as_of_bar 不能为负")

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "weight": float(self.weight),
            "reason": self.reason,
            "strategy_id": self.strategy_id,
            "as_of_bar": self.as_of_bar,
        }


@dataclass(frozen=True)
class PortfolioTarget:
    """组合目标：`weights` 是最终可执行权重，`cash_weight` 是剩余现金。"""

    as_of: str
    weights: tuple[TargetWeight, ...]
    cash_weight: float
    diagnostics: PortfolioDiagnostics

    def __post_init__(self) -> None:
        if not str(self.as_of or "").strip():
            raise ValueError("PortfolioTarget.as_of 不能为空")
        symbols = [w.symbol for w in self.weights]
        if len(set(symbols)) != len(symbols):
            raise ValueError(f"PortfolioTarget.weights 里 symbol 重复：{sorted(symbols)}")

    @property
    def weight_map(self) -> dict[str, float]:
        return {w.symbol: float(w.weight) for w in self.weights}

    @property
    def symbols(self) -> tuple[str, ...]:
        return tuple(w.symbol for w in self.weights)

    @property
    def gross_exposure(self) -> float:
        return sum(abs(float(w.weight)) for w in self.weights)

    def weight_of(self, symbol: str, default: float = 0.0) -> float:
        key = str(symbol)
        for item in self.weights:
            if item.symbol == key:
                return float(item.weight)
        return float(default)

    def explain(self, symbol: str) -> str:
        return self.diagnostics.explain(symbol)

    def to_dict(self) -> dict[str, Any]:
        return {
            "as_of": self.as_of,
            "weights": [w.to_dict() for w in self.weights],
            "cash_weight": float(self.cash_weight),
            "gross_exposure": float(self.gross_exposure),
            "diagnostics": self.diagnostics.to_dict(),
        }


# ---------------------------------------------------------------------------
# 组合层：净额化 + 约束 + 换手
# ---------------------------------------------------------------------------


def _normalized_slices(
    strategy_ids: Sequence[str],
    strategy_slices: Mapping[str, float] | None,
    notes: list[str],
) -> dict[str, float]:
    """把策略资金切片归一成和为 1；缺省等权。未匹配的 key 记 note，不报错。"""
    if not strategy_ids:
        return {}
    if strategy_slices is None:
        equal = 1.0 / len(strategy_ids)
        return {sid: equal for sid in strategy_ids}
    unknown = sorted(set(strategy_slices) - set(strategy_ids))
    if unknown:
        notes.append(f"strategy_slices 里有多余的策略（已忽略）：{unknown}")
    raw: dict[str, float] = {}
    for sid in strategy_ids:
        value = _finite(strategy_slices.get(sid, 0.0))
        if value is None or value < 0:
            raise ValueError(
                f"策略 {sid} 的切片权重必须是非负有限数，收到 {strategy_slices.get(sid)!r}"
            )
        raw[sid] = value
    total = sum(raw.values())
    if total <= _EPS:
        raise ValueError(f"策略切片权重之和必须 > 0，收到 {total}")
    return {sid: value / total for sid, value in raw.items()}


def build_portfolio_target(
    as_of: str,
    proposals: Sequence[WeightProposal],
    *,
    spec: PortfolioSpec | None = None,
    strategy_slices: Mapping[str, float] | None = None,
    current_weights: Mapping[str, float] | None = None,
    conflict_threshold: float = 0.5,
    on_conflict: str = "flatten",
    as_of_bar: int | None = None,
) -> PortfolioTarget:
    """把多个策略提案合成一个组合目标。纯函数：同样输入必然得到同样输出。

    执行顺序（与 `CONSTRAINT_ORDER` 一致，每一步只减不增）：

    1. `strategy_conflict`：逐标的比较多空来源；冲突比 > `conflict_threshold` 时，
       默认把该标的压到 0（`on_conflict="flatten"`），或保留净额（`"net"`）。两种情况
       都写 `ConflictReport`，并保留每个来源的 `StrategyContribution`。
    2. `short_disallowed`：`allow_short=False` 时把负净额裁到 0（记 hit，不静默丢弃）；
       若上游提案本身含负权重，直接 `ValueError`（负权重拒绝）。
    3. `max_symbol_weight`：逐标的按符号裁剪到上限。
    4. `max_gross_exposure` / `cash_buffer`：取更紧的一条，全组合按同一比例缩放。
    5. `min_notional`：`|w| * equity < min_notional` 的标的清零（需 equity）。
    6. `min_trade_threshold`：与当前持仓差额小于阈值的标的不动，避免每根 bar 抖动。
    7. `max_turnover`：单边换手 `Σ|Δ|/2` 超过上限时，把差额按比例缩小（限额优先）。
    8. `trading_unit`：`equity` 与 `prices` 都给出时，把权重换成股数后按
       `qty_step` / `min_qty` 向下取整再换回权重 —— 放在最后，保证取整只会降低敞口，
       不会把前面的限额重新突破。

    `current_weights` 为 None 表示"从零建仓"，此时不做换手控制。
    """
    spec = spec if spec is not None else PortfolioSpec()
    if not isinstance(spec, PortfolioSpec):
        raise TypeError(f"spec 必须是 PortfolioSpec，收到 {type(spec)!r}")
    if not str(as_of or "").strip():
        raise ValueError("as_of 不能为空")
    if on_conflict not in ("flatten", "net"):
        raise ValueError(f"on_conflict 只能是 'flatten' 或 'net'，收到 {on_conflict!r}")
    if not 0.0 <= float(conflict_threshold) <= 1.0:
        raise ValueError(f"conflict_threshold 必须在 [0, 1]，收到 {conflict_threshold!r}")

    proposal_list = list(proposals)
    notes: list[str] = []
    if not proposal_list:
        diagnostics = PortfolioDiagnostics(
            as_of=str(as_of),
            universe=(),
            raw_net_weights={},
            final_weights={},
            cash_weight=1.0,
            notes=("没有策略提案：保持全现金",),
        )
        return PortfolioTarget(as_of=str(as_of), weights=(), cash_weight=1.0, diagnostics=diagnostics)

    strategy_ids = [p.strategy_id for p in proposal_list]
    if len(set(strategy_ids)) != len(strategy_ids):
        raise ValueError(f"策略 id 重复：{sorted(strategy_ids)}")
    slices = _normalized_slices(strategy_ids, strategy_slices, notes)

    hits: list[ConstraintHit] = []
    excluded: list[ExcludedSymbol] = [
        item for proposal in proposal_list for item in proposal.excluded
    ]

    # 负权重拒绝：只做多模式下，上游给出负权重属于口径错误，直接报错。
    for proposal in proposal_list:
        for symbol, weight in proposal.weights.items():
            value = float(weight)
            if value < -_EPS and not spec.allow_short:
                raise ValueError(
                    f"负权重拒绝：策略 {proposal.strategy_id} 给 {symbol} 的权重 {value:.6f} 为负，"
                    "而 PortfolioSpec.allow_short=False"
                )

    # 1) 逐标的净额化 + 保留来源贡献（按 strategy_id 排序，保证与提案传入顺序无关）
    net: dict[str, float] = {}
    contributions: list[StrategyContribution] = []
    for proposal in sorted(proposal_list, key=lambda p: p.strategy_id):
        slice_weight = slices[proposal.strategy_id]
        for symbol in sorted(proposal.weights):
            raw = float(proposal.weights[symbol])
            if abs(raw) <= _EPS:
                continue
            netted = slice_weight * raw
            net[symbol] = net.get(symbol, 0.0) + netted
            contributions.append(StrategyContribution(
                symbol=str(symbol),
                strategy_id=proposal.strategy_id,
                raw_weight=raw,
                slice_weight=slice_weight,
                netted_weight=netted,
            ))
    raw_net = {symbol: net[symbol] for symbol in sorted(net)}

    # 2) 多空冲突（按来源分别合计，而不是先相减）
    long_by: dict[str, float] = {}
    short_by: dict[str, float] = {}
    for item in contributions:
        if item.netted_weight > _EPS:
            long_by[item.symbol] = long_by.get(item.symbol, 0.0) + item.netted_weight
        elif item.netted_weight < -_EPS:
            short_by[item.symbol] = short_by.get(item.symbol, 0.0) - item.netted_weight
    conflicts: list[ConflictReport] = []
    for symbol in sorted(set(long_by) | set(short_by)):
        long_side = long_by.get(symbol, 0.0)
        short_side = short_by.get(symbol, 0.0)
        total_side = long_side + short_side
        if long_side <= _EPS or short_side <= _EPS or total_side <= _EPS:
            continue
        ratio = 2.0 * min(long_side, short_side) / total_side
        resolution = "netted"
        if ratio > float(conflict_threshold) + _EPS:
            if on_conflict == "flatten":
                before = net.get(symbol, 0.0)
                net[symbol] = 0.0
                hits.append(ConstraintHit(
                    constraint="strategy_conflict",
                    scope=symbol,
                    before=before,
                    after=0.0,
                    detail=(
                        f"多空冲突比 {ratio:.4f} > 阈值 {float(conflict_threshold):.4f}"
                        f"（多 {long_side:.6f} / 空 {short_side:.6f}），按 flatten 压到 0"
                    ),
                ))
                excluded.append(ExcludedSymbol(
                    symbol,
                    "conflict_unresolved",
                    f"多空来源冲突比 {ratio:.4f} 超过阈值 {float(conflict_threshold):.4f}，已压平待人工裁定",
                ))
                resolution = "flattened"
        conflicts.append(ConflictReport(
            symbol=symbol,
            long_weight=long_side,
            short_weight=short_side,
            conflict_ratio=ratio,
            threshold=float(conflict_threshold),
            resolution=resolution,
        ))

    # 3) 只做多：负净额裁到 0（记 hit）
    if not spec.allow_short:
        for symbol in sorted(net):
            if net[symbol] < -_EPS:
                hits.append(ConstraintHit(
                    constraint="short_disallowed",
                    scope=symbol,
                    before=net[symbol],
                    after=0.0,
                    detail="allow_short=False，空头敞口裁掉",
                ))
                net[symbol] = 0.0

    # 4) 单标的上限
    for symbol in sorted(net):
        weight = net[symbol]
        cap = float(spec.max_symbol_weight)
        if abs(weight) > cap + _EPS:
            clipped = cap if weight > 0 else -cap
            hits.append(ConstraintHit(
                constraint="max_symbol_weight",
                scope=symbol,
                before=weight,
                after=clipped,
                detail=f"|{weight:.6f}| > 上限 {cap:.6f}",
            ))
            net[symbol] = clipped

    # 5) 总敞口 / 现金缓冲：取更紧的一条，按比例缩放
    gross_cap = float(spec.max_gross_exposure)
    cash_cap = 1.0 - float(spec.cash_buffer)
    cap = min(gross_cap, cash_cap)
    cap_name = "max_gross_exposure" if gross_cap <= cash_cap else "cash_buffer"
    gross = sum(abs(w) for w in net.values())
    if gross > cap + 1e-9:
        scale = cap / gross
        for symbol in net:
            net[symbol] *= scale
        hits.append(ConstraintHit(
            constraint=cap_name,
            scope=BOOK_SCOPE,
            before=gross,
            after=cap,
            detail=(
                f"全组合按 {scale:.6f} 等比缩放"
                f"（总敞口上限 {gross_cap:.6f}，现金缓冲上限 {cash_cap:.6f}）"
            ),
        ))

    # 6) 最小名义额（需要 equity）
    if spec.min_notional > 0:
        if spec.equity is None:
            notes.append("min_notional 已配置但缺少 equity，跳过最小名义额约束")
        else:
            equity = float(spec.equity)
            for symbol in sorted(net):
                weight = net[symbol]
                notional = abs(weight) * equity
                if _EPS < notional < float(spec.min_notional) - 1e-9:
                    hits.append(ConstraintHit(
                        constraint="min_notional",
                        scope=symbol,
                        before=weight,
                        after=0.0,
                        detail=(
                            f"名义额 {notional:.2f} < 最小 {float(spec.min_notional):.2f}"
                            f"（equity={equity:.2f}）"
                        ),
                    ))
                    excluded.append(ExcludedSymbol(
                        symbol,
                        "below_min_notional",
                        f"名义额 {notional:.2f} 小于下限 {float(spec.min_notional):.2f}",
                    ))
                    net[symbol] = 0.0

    # 7) 换手控制
    turnover: TurnoverReport | None = None
    current: dict[str, float] = {}
    if current_weights is not None:
        for symbol, weight in current_weights.items():
            key = str(symbol)
            value = _finite(weight)
            if value is None:
                raise ValueError(f"current_weights[{key}] 必须是有限数，收到 {weight!r}")
            if value < -_EPS and not spec.allow_short:
                raise ValueError(
                    f"负权重拒绝：当前持仓 {key} 权重 {value:.6f} 为负，但 allow_short=False"
                )
            if abs(value) > _EPS:
                current[key] = value

        pre_turnover = {symbol: net[symbol] for symbol in sorted(net)}
        symbols = sorted(set(net) | set(current))
        deltas: dict[str, float] = {}
        held: list[str] = []
        threshold = float(spec.min_trade_threshold)
        for symbol in symbols:
            target_w = net.get(symbol, 0.0)
            current_w = current.get(symbol, 0.0)
            delta = target_w - current_w
            if threshold > 0 and 0.0 < abs(delta) < threshold - 1e-12:
                held.append(symbol)
                hits.append(ConstraintHit(
                    constraint="min_trade_threshold",
                    scope=symbol,
                    before=target_w,
                    after=current_w,
                    detail=f"|Δ|={abs(delta):.6f} < 阈值 {threshold:.6f}，保持当前持仓",
                ))
                deltas[symbol] = 0.0
            else:
                deltas[symbol] = delta

        raw_one_way = sum(abs(d) for d in deltas.values()) / 2.0
        factor = 1.0
        if spec.max_turnover is not None and raw_one_way > float(spec.max_turnover) + 1e-12:
            factor = float(spec.max_turnover) / raw_one_way
            hits.append(ConstraintHit(
                constraint="max_turnover",
                scope=BOOK_SCOPE,
                before=raw_one_way,
                after=float(spec.max_turnover),
                detail=(
                    f"单边换手 {raw_one_way:.6f} > 上限 {float(spec.max_turnover):.6f}，"
                    f"差额按 {factor:.6f} 缩放"
                ),
            ))
        net = {symbol: current.get(symbol, 0.0) + deltas[symbol] * factor for symbol in symbols}
        turnover = TurnoverReport(
            current_weights=dict(current),
            pre_turnover_weights=pre_turnover,
            deltas={symbol: deltas[symbol] * factor for symbol in symbols},
            held=tuple(held),
            raw_one_way_turnover=raw_one_way,
            one_way_turnover=raw_one_way * factor,
            cap=None if spec.max_turnover is None else float(spec.max_turnover),
            scaled=factor < 1.0,
        )

        # 限额优先于换手：当前账本本身越界时，换手缩放无法回到限额，再按硬限额缩一次。
        gross = sum(abs(w) for w in net.values())
        if gross > cap + 1e-9:
            scale = cap / gross
            for symbol in net:
                net[symbol] *= scale
            hits.append(ConstraintHit(
                constraint=cap_name,
                scope=BOOK_SCOPE,
                before=gross,
                after=cap,
                detail="换手缩放后复检仍越界（限额优先于换手），再次等比缩放",
            ))
            notes.append("当前账本在换手上限内无法回到限额，已按限额再缩放")
        for symbol in sorted(net):
            if abs(net[symbol]) > float(spec.max_symbol_weight) + 1e-9:
                notes.append(
                    f"{symbol} 仍超出 max_symbol_weight（当前持仓 + 换手上限所致），需后续 bar 继续收敛"
                )

    # 8) 整手 / 最小交易单位（最后执行，只会向下取整）
    if spec.equity is not None and spec.prices is not None:
        equity = float(spec.equity)
        for symbol in sorted(net):
            weight = net[symbol]
            if abs(weight) <= _EPS:
                continue
            price = _finite(spec.prices.get(symbol))
            if price is None or price <= 0:
                notes.append(f"trading_unit 跳过 {symbol}：缺少有效价格")
                continue
            # 有效步长取更严格的一个：qty_step 是交易所最小变动，lot_size 是一手数量
            step = max(float(spec.qty_step), float(spec.lot_size))
            raw_shares = weight * equity / price
            sign = 1.0 if raw_shares >= 0 else -1.0
            qty_abs = math.floor(abs(raw_shares) / step + 1e-9) * step
            if qty_abs < float(spec.min_qty):
                qty_abs = 0.0
            qty = sign * qty_abs
            adjusted = qty * price / equity
            if abs(adjusted - weight) > 1e-12:
                hits.append(ConstraintHit(
                    constraint="trading_unit",
                    scope=symbol,
                    before=weight,
                    after=adjusted,
                    detail=(
                        f"目标 {raw_shares:.6f} 股按 step={step:g} 向下取整为 "
                        f"{qty:.6f} 股（qty_step={float(spec.qty_step):g}, lot={float(spec.lot_size):g}, "
                        f"min_qty={float(spec.min_qty):g}）"
                    ),
                ))
                net[symbol] = adjusted
            if qty_abs <= 0 and abs(weight) > _EPS:
                excluded.append(ExcludedSymbol(
                    symbol,
                    "below_trading_unit",
                    f"取整后不足最小交易单位（step={max(float(spec.qty_step), float(spec.lot_size)):g} 股），"
                    "本 bar 不下单",
                ))
    else:
        if spec.prices is not None and spec.equity is None:
            notes.append("已给 prices 但缺少 equity，跳过整手换算与最小名义额")
        if spec.equity is not None and spec.prices is None:
            notes.append("已给 equity 但缺少 prices，跳过整手换算")

    # 汇总
    final_weights = {symbol: net[symbol] for symbol in sorted(net) if abs(net[symbol]) > _EPS}
    cash_weight = 1.0 - sum(final_weights.values())
    if cash_weight < 0.0:
        notes.append(f"净投入 {sum(final_weights.values()):.6f} 超过 1，cash_weight 记为 0")
        cash_weight = 0.0
    if cash_weight > 1.0 + 1e-9:
        notes.append("空头净敞口使现金权重超过 1，已截断为 1")
        cash_weight = 1.0

    # 去重并排序（确定性）
    deduped: dict[tuple[str, str], ExcludedSymbol] = {}
    for item in excluded:
        deduped.setdefault((item.symbol, item.reason), item)
    excluded_sorted = tuple(deduped[key] for key in sorted(deduped))

    contributions.sort(key=lambda item: (item.symbol, item.strategy_id))
    universe = tuple(sorted(set(raw_net) | {item.symbol for item in excluded_sorted}))
    target_reasons = _build_reasons(final_weights, raw_net, contributions, hits)

    weights = tuple(
        TargetWeight(
            symbol=symbol,
            weight=float(final_weights[symbol]),
            reason=target_reasons.get(symbol, ""),
            strategy_id="net" if len(proposal_list) > 1 else proposal_list[0].strategy_id,
            as_of_bar=None if as_of_bar is None else int(as_of_bar),
        )
        for symbol in sorted(final_weights)
    )
    diagnostics = PortfolioDiagnostics(
        as_of=str(as_of),
        universe=universe,
        raw_net_weights=raw_net,
        final_weights=final_weights,
        cash_weight=float(cash_weight),
        contributions=tuple(contributions),
        conflicts=tuple(conflicts),
        constraints=tuple(hits),
        excluded=excluded_sorted,
        turnover=turnover,
        notes=tuple(notes),
    )
    return PortfolioTarget(
        as_of=str(as_of), weights=weights, cash_weight=float(cash_weight), diagnostics=diagnostics
    )


def _build_reasons(
    final_weights: Mapping[str, float],
    raw_net: Mapping[str, float],
    contributions: Sequence[StrategyContribution],
    hits: Sequence[ConstraintHit],
) -> dict[str, str]:
    """给每个最终权重生成一句可读理由（来源 + 被削减的约束）。"""
    reasons: dict[str, str] = {}
    for symbol in final_weights:
        sources = [c for c in contributions if c.symbol == symbol]
        src_text = "、".join(f"{c.strategy_id} {c.netted_weight:+.6f}" for c in sources) or "无来源记录"
        applied = [h for h in hits if h.scope == symbol]
        hit_text = (
            "；削减：" + "、".join(f"{h.constraint} {h.before:.6f}→{h.after:.6f}" for h in applied)
            if applied else ""
        )
        reasons[symbol] = f"净额 {float(raw_net.get(symbol, 0.0)):+.6f}（{src_text}）{hit_text}"
    return reasons


def build_target_from_weights(
    as_of: str,
    weights: Mapping[str, Any],
    *,
    spec: PortfolioSpec | None = None,
    current_weights: Mapping[str, float] | None = None,
    strategy_id: str = "strategy",
    scheme: str = "manual",
) -> PortfolioTarget:
    """Run absolute strategy weights through the canonical portfolio constraint chain.

    Input weights are treated as target weights rather than ratios that must consume
    the full account. This keeps unused capital in cash and makes backtests, previews,
    and virtual execution share the same behavior when a single-symbol cap is hit.
    """
    clean: dict[str, float] = {}
    for raw_symbol, raw_weight in (weights or {}).items():
        symbol = str(raw_symbol or "").strip()
        if not symbol:
            raise ValueError("权重里出现空 symbol")
        if symbol in clean:
            raise ValueError(f"权重里 symbol 重复：{symbol}")
        value = _finite(raw_weight)
        if value is None:
            raise ValueError(f"{symbol} 的权重必须是有限数，收到 {raw_weight!r}")
        if abs(value) > _EPS:
            clean[symbol] = value

    if not clean:
        return build_portfolio_target(
            as_of,
            [],
            spec=spec,
            current_weights=current_weights,
        )

    gross = sum(abs(value) for value in clean.values())
    proposal = WeightProposal(
        strategy_id=strategy_id,
        scheme=scheme,
        weights=clean,
        gross_target=max(1.0, gross),
    )
    return build_portfolio_target(
        as_of,
        [proposal],
        spec=spec,
        current_weights=current_weights,
    )


__all__ = [
    "SCHEMES",
    "CONSTRAINT_ORDER",
    "BOOK_SCOPE",
    "Candidate",
    "ExcludedSymbol",
    "WeightProposal",
    "PortfolioSpec",
    "ConstraintHit",
    "StrategyContribution",
    "ConflictReport",
    "TurnoverReport",
    "PortfolioDiagnostics",
    "TargetWeight",
    "PortfolioTarget",
    "equal_weight",
    "inverse_volatility",
    "rank_proportional",
    "score_proportional",
    "normalize_and_cap_weights",
    "NORMALIZATION_MODEL",
    "build_portfolio_target",
    "build_target_from_weights",
]
