"""quant_core 组合目标权重契约的独立验证。

覆盖范围：

1. 四种权重方案的具体数值（等权 / 逆波动率 / 排名 / 评分），以及缺数据必须**排除**
   而不是填 0、负分与 NaN 的既定处理规则。
2. 约束链逐条命中：单标的上限、总敞口、现金缓冲、最小名义额、最小调仓阈值、
   单次换手上限、整手/最小交易单位；断言 before/after 的具体数值。
3. 多策略净额化与冲突：来源贡献可追溯；冲突比超阈值压平并写 diagnostics，
   未超阈值保留净额（不静默抵消）。
4. 换手控制：阈值内不动、超上限按比例缩放、当前账本越界时的收敛行为。
5. 确定性与边界：同输入两次结果一致、候选/提案顺序无关、空 universe、全 NaN、
   权重和 > 1、负权重拒绝、规格非法参数。
6. diagnostics.explain 回答"为什么是这个权重、被谁削减、谁因缺数据被排除"。

所有断言都对着手算的数字，不依赖实现者自证。
"""

from __future__ import annotations

import pytest

from quant_core import portfolio as pf

AS_OF = "2026-03-02"


def _build(proposals, **kwargs):
    return pf.build_portfolio_target(AS_OF, proposals, **kwargs)


def _excluded_reasons(target) -> dict[str, str]:
    return {item.symbol: item.reason for item in target.diagnostics.excluded}


def _hits(target, constraint: str) -> list[pf.ConstraintHit]:
    return [h for h in target.diagnostics.constraints if h.constraint == constraint]


# ---------------------------------------------------------------------------
# 1. 权重方案：具体数值
# ---------------------------------------------------------------------------


def test_equal_weight_exact_numbers_and_build():
    proposal = pf.equal_weight([pf.Candidate(s) for s in ("A", "B", "C", "D")], strategy_id="eq")
    assert proposal.weights == {"A": 0.25, "B": 0.25, "C": 0.25, "D": 0.25}

    target = _build([proposal])
    assert target.weight_map == {"A": 0.25, "B": 0.25, "C": 0.25, "D": 0.25}
    assert target.cash_weight == pytest.approx(0.0)
    assert target.gross_exposure == pytest.approx(1.0)


def test_equal_weight_respects_gross_target():
    proposal = pf.equal_weight([pf.Candidate("A"), pf.Candidate("B")], gross_target=0.8)
    assert proposal.weights["A"] == pytest.approx(0.4)
    assert proposal.weights["B"] == pytest.approx(0.4)

    # 默认单票上限 0.25 会把 0.4 削到 0.25，这里放开单票上限只看 gross_target
    target = _build([proposal], spec=pf.PortfolioSpec(max_symbol_weight=1.0))
    assert target.gross_exposure == pytest.approx(0.8)
    assert target.cash_weight == pytest.approx(0.2)


def test_inverse_volatility_exact_numbers():
    # 倒数 10 / 5 / 2.5，合计 17.5
    proposal = pf.inverse_volatility(
        [
            pf.Candidate("LOW", volatility=0.10),
            pf.Candidate("MID", volatility=0.20),
            pf.Candidate("HIGH", volatility=0.40),
        ],
        strategy_id="iv",
    )
    assert proposal.weights["LOW"] == pytest.approx(10.0 / 17.5)
    assert proposal.weights["MID"] == pytest.approx(5.0 / 17.5)
    assert proposal.weights["HIGH"] == pytest.approx(2.5 / 17.5)
    assert sum(proposal.weights.values()) == pytest.approx(1.0)


def test_inverse_volatility_excludes_missing_instead_of_zero_filling():
    proposal = pf.inverse_volatility(
        [
            pf.Candidate("OK", volatility=0.20),
            pf.Candidate("NONE", volatility=None),
            pf.Candidate("NAN", volatility=float("nan")),
            pf.Candidate("INF", volatility=float("inf")),
            pf.Candidate("ZERO", volatility=0.0),
            pf.Candidate("NEG", volatility=-0.1),
        ],
        strategy_id="iv",
    )
    # 只剩 OK：如果缺失被当成 0 填充，OK 的权重不会是 1.0
    assert proposal.weights == {"OK": 1.0}
    reasons = {item.symbol: item.reason for item in proposal.excluded}
    assert reasons == {
        "NONE": "missing_volatility",
        "NAN": "missing_volatility",
        "INF": "missing_volatility",
        "ZERO": "non_positive_volatility",
        "NEG": "non_positive_volatility",
    }


def test_inverse_volatility_all_missing_returns_empty_not_uniform():
    proposal = pf.inverse_volatility(
        [pf.Candidate("A", volatility=None), pf.Candidate("B", volatility=float("nan"))],
    )
    assert proposal.weights == {}
    assert len(proposal.excluded) == 2
    assert "缺少可用波动率" in proposal.notes[0]

    target = _build([proposal])
    assert target.weights == ()
    assert target.cash_weight == pytest.approx(1.0)
    assert _excluded_reasons(target) == {"A": "missing_volatility", "B": "missing_volatility"}


def test_inverse_volatility_uses_returns_when_volatility_missing():
    # A 的收益序列总体标准差 = 0.01；B 直接给 0.02 → 倒数 100 : 50 → 2/3 : 1/3
    proposal = pf.inverse_volatility(
        [
            pf.Candidate("A", returns=[0.01, -0.01, 0.01, -0.01]),
            pf.Candidate("B", volatility=0.02),
        ],
        strategy_id="iv",
    )
    assert proposal.weights["A"] == pytest.approx(2.0 / 3.0)
    assert proposal.weights["B"] == pytest.approx(1.0 / 3.0)


def test_inverse_volatility_returns_edge_cases_are_excluded():
    proposal = pf.inverse_volatility(
        [
            pf.Candidate("OK", volatility=0.2),
            pf.Candidate("SHORT", returns=[0.01]),                 # 1 个点
            pf.Candidate("BAD", returns=[0.01, float("nan")]),      # 含 NaN
            pf.Candidate("FLAT", returns=[0.01, 0.01, 0.01]),       # 恒定
        ],
    )
    assert proposal.weights == {"OK": 1.0}
    reasons = {item.symbol: item.reason for item in proposal.excluded}
    assert reasons == {
        "SHORT": "insufficient_returns",
        "BAD": "invalid_returns",
        "FLAT": "non_positive_volatility",
    }


def test_inverse_volatility_prefers_explicit_volatility_over_returns():
    # 显式 volatility=0.4 优先于 returns 隐含的 0.01
    proposal = pf.inverse_volatility(
        [pf.Candidate("A", volatility=0.4, returns=[0.01, -0.01])],
    )
    assert proposal.weights == {"A": 1.0}
    assert proposal.excluded == ()


def test_rank_proportional_exact_numbers_and_tiebreak():
    # 9, 7, 7, 1 → 名次 A, B, C, D（同分按 symbol 升序）→ 4,3,2,1 份 / 10
    proposal = pf.rank_proportional(
        [
            pf.Candidate("A", score=9.0),
            pf.Candidate("B", score=7.0),
            pf.Candidate("C", score=7.0),
            pf.Candidate("D", score=1.0),
        ],
        strategy_id="rank",
    )
    assert proposal.weights["A"] == pytest.approx(0.4)
    assert proposal.weights["B"] == pytest.approx(0.3)
    assert proposal.weights["C"] == pytest.approx(0.2)
    assert proposal.weights["D"] == pytest.approx(0.1)


def test_rank_proportional_excludes_missing_score():
    proposal = pf.rank_proportional(
        [
            pf.Candidate("A", score=2.0),
            pf.Candidate("B", score=float("nan")),
            pf.Candidate("C", score=None),
        ],
    )
    assert proposal.weights == {"A": 1.0}
    assert [item.reason for item in proposal.excluded] == ["missing_score", "missing_score"]


def test_score_proportional_negative_and_nan_rules():
    # 正分 3 和 1 → 0.75 / 0.25；负分、0、NaN 一律不参与
    proposal = pf.score_proportional(
        [
            pf.Candidate("A", score=3.0),
            pf.Candidate("B", score=1.0),
            pf.Candidate("C", score=-2.0),
            pf.Candidate("D", score=float("nan")),
            pf.Candidate("E", score=0.0),
        ],
        strategy_id="score",
    )
    assert proposal.weights["A"] == pytest.approx(0.75)
    assert proposal.weights["B"] == pytest.approx(0.25)
    assert set(proposal.weights) == {"A", "B"}
    reasons = {item.symbol: item.reason for item in proposal.excluded}
    assert reasons == {
        "C": "non_positive_score",
        "D": "missing_score",
        "E": "non_positive_score",
    }


def test_score_proportional_all_non_positive_is_empty():
    proposal = pf.score_proportional([pf.Candidate("A", score=-1.0), pf.Candidate("B", score=0.0)])
    assert proposal.weights == {}
    assert "没有正分候选" in proposal.notes[0]


def test_duplicate_candidate_symbol_rejected():
    with pytest.raises(ValueError, match="重复 symbol"):
        pf.equal_weight([pf.Candidate("A"), pf.Candidate("A")])


# ---------------------------------------------------------------------------
# 2. 单条约束：具体数值
# ---------------------------------------------------------------------------


def test_max_symbol_weight_clip_and_explain():
    proposal = pf.WeightProposal("s", "manual", {"A": 0.6})
    target = _build([proposal], spec=pf.PortfolioSpec(max_symbol_weight=0.25))

    assert target.weight_map["A"] == pytest.approx(0.25)
    hit = target.diagnostics.constraint_log("A")[0]
    assert hit.constraint == "max_symbol_weight"
    assert hit.before == pytest.approx(0.6)
    assert hit.after == pytest.approx(0.25)

    text = target.explain("A")
    assert "0.250000" in text and "max_symbol_weight" in text and "0.600000" in text


def test_gross_exposure_scaling_numbers():
    # A 0.6 被单票上限削到 0.5，B 0.4 → 毛敞口 0.9 → 按 0.6 上限缩放 2/3
    proposal = pf.WeightProposal("s", "manual", {"A": 0.6, "B": 0.4})
    target = _build(
        [proposal],
        spec=pf.PortfolioSpec(max_symbol_weight=0.5, max_gross_exposure=0.6),
    )
    assert target.weight_map["A"] == pytest.approx(1.0 / 3.0)
    assert target.weight_map["B"] == pytest.approx(4.0 / 15.0)
    assert target.gross_exposure == pytest.approx(0.6)
    assert target.cash_weight == pytest.approx(0.4)

    hit = _hits(target, "max_gross_exposure")[0]
    assert hit.scope == pf.BOOK_SCOPE
    assert hit.before == pytest.approx(0.9)
    assert hit.after == pytest.approx(0.6)


def test_cash_buffer_is_the_tighter_cap():
    proposal = pf.WeightProposal("s", "manual", {"A": 0.5, "B": 0.5})
    target = _build(
        [proposal],
        spec=pf.PortfolioSpec(max_symbol_weight=1.0, max_gross_exposure=1.0, cash_buffer=0.3),
    )
    assert target.weight_map["A"] == pytest.approx(0.35)
    assert target.weight_map["B"] == pytest.approx(0.35)
    assert target.cash_weight == pytest.approx(0.3)

    hits = _hits(target, "cash_buffer")
    assert len(hits) == 1
    assert hits[0].before == pytest.approx(1.0)
    assert hits[0].after == pytest.approx(0.7)


def test_min_notional_drops_small_position():
    # equity 10 万：A 0.01 → 1000 元 < 5000；B 0.2 → 20000 元 保留
    proposal = pf.WeightProposal("s", "manual", {"A": 0.01, "B": 0.2})
    target = _build(
        [proposal],
        spec=pf.PortfolioSpec(
            max_symbol_weight=1.0,
            equity=100_000.0,
            prices={"A": 10.0, "B": 1000.0},
            min_notional=5_000.0,
        ),
    )
    assert target.weight_map["B"] == pytest.approx(0.2)
    assert "A" not in target.weight_map
    assert _excluded_reasons(target)["A"] == "below_min_notional"
    assert [h.constraint for h in target.diagnostics.constraint_log("A")] == ["min_notional"]


def test_a_share_lot_rounding():
    # 0.1234 × 100000 / 10 = 1234 股 → 按 100 股整手向下取整为 1200 股 → 权重 0.12
    proposal = pf.WeightProposal("s", "manual", {"A": 0.1234})
    target = _build(
        [proposal],
        spec=pf.PortfolioSpec(
            max_symbol_weight=1.0,
            equity=100_000.0,
            prices={"A": 10.0},
            lot_size=100.0,   # A 股一手 100 股：不传 qty_step，由 lot_size 决定步长
            min_qty=100.0,
        ),
    )
    assert target.weight_map["A"] == pytest.approx(0.12)
    hit = target.diagnostics.constraint_log("A")[-1]
    assert hit.constraint == "trading_unit"
    assert hit.before == pytest.approx(0.1234)
    assert hit.after == pytest.approx(0.12)


def test_crypto_qty_step_rounding():
    # 0.5 × 100000 / 30000 = 1.6666… BTC → step 0.001 向下取整 1.666 → 0.4998
    proposal = pf.WeightProposal("s", "manual", {"BTC": 0.5})
    target = _build(
        [proposal],
        spec=pf.PortfolioSpec(
            max_symbol_weight=1.0,
            equity=100_000.0,
            prices={"BTC": 30_000.0},
            qty_step=0.001,
            min_qty=0.001,
        ),
    )
    assert target.weight_map["BTC"] == pytest.approx(0.4998)


def test_below_min_qty_is_dropped_not_kept_as_dust():
    # 0.001 × 100000 / 1000 = 0.1 股 → 按 step=1 取整为 0 → 本 bar 不下单
    proposal = pf.WeightProposal("s", "manual", {"A": 0.001})
    target = _build(
        [proposal],
        spec=pf.PortfolioSpec(
            max_symbol_weight=1.0,
            equity=100_000.0,
            prices={"A": 1000.0},
            qty_step=1.0,
            min_qty=1.0,
        ),
    )
    assert target.weight_map == {}
    assert target.cash_weight == pytest.approx(1.0)
    assert _excluded_reasons(target)["A"] == "below_trading_unit"


# ---------------------------------------------------------------------------
# 3. 多策略净额化与冲突
# ---------------------------------------------------------------------------


def test_multi_strategy_netting_keeps_every_source():
    momentum = pf.WeightProposal("momentum", "manual", {"AAPL": 0.6, "MSFT": 0.4})
    value = pf.WeightProposal("value", "manual", {"AAPL": 0.4, "MSFT": 0.6})
    target = _build(
        [momentum, value],
        strategy_slices={"momentum": 0.6, "value": 0.4},
        spec=pf.PortfolioSpec(max_symbol_weight=1.0),
    )
    # AAPL = 0.6×0.6 + 0.4×0.4 = 0.52；MSFT = 0.6×0.4 + 0.4×0.6 = 0.48
    assert target.weight_map["AAPL"] == pytest.approx(0.52)
    assert target.weight_map["MSFT"] == pytest.approx(0.48)

    contrib = {(c.symbol, c.strategy_id): c.netted_weight for c in target.diagnostics.contributions}
    assert contrib[("AAPL", "momentum")] == pytest.approx(0.36)
    assert contrib[("AAPL", "value")] == pytest.approx(0.16)
    assert contrib[("MSFT", "momentum")] == pytest.approx(0.24)


def test_strategy_slices_are_normalized():
    a = pf.WeightProposal("a", "manual", {"X": 1.0})
    b = pf.WeightProposal("b", "manual", {"X": 1.0})
    target = _build(
        [a, b],
        strategy_slices={"a": 2.0, "b": 1.0},
        spec=pf.PortfolioSpec(max_symbol_weight=1.0),
    )
    # 2/3 × 1 + 1/3 × 1 = 1.0
    assert target.weight_map["X"] == pytest.approx(1.0)
    contrib = {c.strategy_id: c.slice_weight for c in target.diagnostics.contributions}
    assert contrib["a"] == pytest.approx(2.0 / 3.0)
    assert contrib["b"] == pytest.approx(1.0 / 3.0)


def test_zero_slice_strategy_contributes_nothing():
    a = pf.WeightProposal("a", "manual", {"X": 1.0})
    b = pf.WeightProposal("b", "manual", {"X": 1.0})
    target = _build(
        [a, b],
        strategy_slices={"a": 0.0, "b": 1.0},
        spec=pf.PortfolioSpec(max_symbol_weight=1.0),
    )
    assert target.weight_map["X"] == pytest.approx(1.0)
    zero = [c for c in target.diagnostics.contributions if c.strategy_id == "a"]
    assert zero and zero[0].netted_weight == pytest.approx(0.0)


def test_conflict_above_threshold_is_flattened_and_recorded():
    long_side = pf.WeightProposal("long", "manual", {"X": 0.6})
    short_side = pf.WeightProposal("short", "manual", {"X": -0.2})
    target = _build(
        [long_side, short_side],
        strategy_slices={"long": 0.5, "short": 0.5},
        spec=pf.PortfolioSpec(allow_short=True, max_symbol_weight=1.0),
        conflict_threshold=0.4,
    )
    # 多 0.30 / 空 0.10 → 冲突比 2×0.1/0.4 = 0.5 > 0.4 → 压平
    assert target.weight_map == {}
    report = target.diagnostics.conflicts[0]
    assert report.symbol == "X"
    assert report.long_weight == pytest.approx(0.3)
    assert report.short_weight == pytest.approx(0.1)
    assert report.conflict_ratio == pytest.approx(0.5)
    assert report.resolution == "flattened"
    assert _excluded_reasons(target)["X"] == "conflict_unresolved"
    assert "conflict_unresolved" in target.explain("X")

    hit = _hits(target, "strategy_conflict")[0]
    assert hit.before == pytest.approx(0.2) and hit.after == pytest.approx(0.0)


def test_conflict_below_threshold_keeps_net_without_hiding_it():
    long_side = pf.WeightProposal("long", "manual", {"X": 0.6})
    short_side = pf.WeightProposal("short", "manual", {"X": -0.2})
    target = _build(
        [long_side, short_side],
        strategy_slices={"long": 0.5, "short": 0.5},
        spec=pf.PortfolioSpec(allow_short=True, max_symbol_weight=1.0),
        conflict_threshold=0.6,
    )
    assert target.weight_map["X"] == pytest.approx(0.2)
    report = target.diagnostics.conflicts[0]
    assert report.resolution == "netted"
    assert report.conflict_ratio == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# 4. 换手控制
# ---------------------------------------------------------------------------


def test_min_trade_threshold_holds_position():
    proposal = pf.WeightProposal("s", "manual", {"A": 0.25})
    target = _build(
        [proposal],
        spec=pf.PortfolioSpec(max_symbol_weight=1.0, min_trade_threshold=0.06),
        current_weights={"A": 0.2},
    )
    # |0.25 - 0.20| = 0.05 < 0.06 → 不动
    assert target.weight_map["A"] == pytest.approx(0.2)
    turnover = target.diagnostics.turnover
    assert turnover is not None
    assert turnover.held == ("A",)
    assert turnover.one_way_turnover == pytest.approx(0.0)
    assert any(h.constraint == "min_trade_threshold" for h in target.diagnostics.constraints)


def test_max_turnover_scales_deltas():
    proposal = pf.WeightProposal("s", "manual", {"A": 0.5, "B": 0.5})
    target = _build(
        [proposal],
        spec=pf.PortfolioSpec(max_symbol_weight=1.0, max_turnover=0.2),
        current_weights={},
    )
    # 原始单边换手 (0.5+0.5)/2 = 0.5 → 缩到 0.2（因子 0.4）
    assert target.weight_map["A"] == pytest.approx(0.2)
    assert target.weight_map["B"] == pytest.approx(0.2)
    turnover = target.diagnostics.turnover
    assert turnover.raw_one_way_turnover == pytest.approx(0.5)
    assert turnover.one_way_turnover == pytest.approx(0.2)
    assert turnover.scaled is True
    hit = _hits(target, "max_turnover")[0]
    assert hit.before == pytest.approx(0.5) and hit.after == pytest.approx(0.2)


def test_current_book_over_limit_converges_slowly_and_says_so():
    proposal = pf.WeightProposal("s", "manual", {"A": 0.25})
    target = _build(
        [proposal],
        spec=pf.PortfolioSpec(max_symbol_weight=0.25, max_turnover=0.05),
        current_weights={"A": 0.6},
    )
    # 差额 -0.35，单边 0.175 → 按 0.05 缩放 2/7 → 只减 0.10 → 0.50，仍超单票上限
    assert target.weight_map["A"] == pytest.approx(0.5)
    assert any(h.constraint == "max_turnover" for h in target.diagnostics.constraints)
    assert any("仍超出 max_symbol_weight" in note for note in target.diagnostics.notes)


# ---------------------------------------------------------------------------
# 5. 边界与确定性
# ---------------------------------------------------------------------------


def test_empty_universe_and_no_proposals():
    assert pf.equal_weight([]).weights == {}
    target = _build([])
    assert target.weights == ()
    assert target.cash_weight == pytest.approx(1.0)
    assert "没有策略提案" in target.diagnostics.notes[0]


def test_weight_sum_over_one_is_rejected():
    with pytest.raises(ValueError, match="超过 gross_target"):
        pf.WeightProposal("s", "manual", {"A": 0.7, "B": 0.6})


def test_negative_weight_rejected_when_short_disabled():
    proposal = pf.WeightProposal("s", "manual", {"A": -0.2})
    with pytest.raises(ValueError, match="负权重拒绝"):
        _build([proposal])


def test_negative_weight_kept_when_short_enabled():
    proposal = pf.WeightProposal("s", "manual", {"A": -0.2})
    target = _build([proposal], spec=pf.PortfolioSpec(allow_short=True, max_symbol_weight=1.0))
    assert target.weight_map["A"] == pytest.approx(-0.2)
    # 净投入为负使现金权重 1.2 → 截断为 1，并留 note
    assert target.cash_weight == pytest.approx(1.0)
    assert any("空头净敞口" in note for note in target.diagnostics.notes)


def test_duplicate_strategy_ids_rejected():
    a = pf.WeightProposal("same", "manual", {"X": 0.5})
    b = pf.WeightProposal("same", "manual", {"Y": 0.5})
    with pytest.raises(ValueError, match="策略 id 重复"):
        _build([a, b])


def test_all_zero_slices_rejected():
    a = pf.WeightProposal("a", "manual", {"X": 0.5})
    with pytest.raises(ValueError, match="切片权重之和"):
        _build([a], strategy_slices={"a": 0.0})


def test_unknown_slice_key_is_noted_not_fatal():
    a = pf.WeightProposal("a", "manual", {"X": 0.5})
    target = _build([a], strategy_slices={"a": 1.0, "ghost": 1.0}, spec=pf.PortfolioSpec(max_symbol_weight=1.0))
    assert target.weight_map["X"] == pytest.approx(0.5)
    assert any("多余" in note for note in target.diagnostics.notes)


def test_invalid_spec_and_inputs_rejected():
    with pytest.raises(ValueError):
        pf.PortfolioSpec(max_symbol_weight=0.0)
    with pytest.raises(ValueError):
        pf.PortfolioSpec(cash_buffer=1.0)
    with pytest.raises(ValueError):
        pf.PortfolioSpec(prices={"A": 0.0})
    proposal = pf.WeightProposal("s", "manual", {"A": 0.5})
    with pytest.raises(ValueError, match="as_of"):
        pf.build_portfolio_target("", [proposal])
    with pytest.raises(ValueError, match="on_conflict"):
        _build([proposal], on_conflict="ignore")


def test_determinism_same_inputs_and_dict_order():
    first = pf.WeightProposal("m", "manual", {"A": 0.4, "B": 0.6})
    second = pf.WeightProposal("m", "manual", {"B": 0.6, "A": 0.4})
    left = _build([first], spec=pf.PortfolioSpec(max_symbol_weight=1.0)).to_dict()
    right = _build([second], spec=pf.PortfolioSpec(max_symbol_weight=1.0)).to_dict()
    assert left == right
    # 同一输入连续两次，逐字段完全一致
    assert _build([first]).to_dict() == _build([first]).to_dict()


def test_proposal_order_does_not_change_result():
    momentum = pf.WeightProposal("momentum", "manual", {"AAPL": 0.6, "MSFT": 0.4})
    value = pf.WeightProposal("value", "manual", {"AAPL": 0.4, "MSFT": 0.6})
    slices = {"momentum": 0.6, "value": 0.4}
    a = _build([momentum, value], strategy_slices=slices, spec=pf.PortfolioSpec(max_symbol_weight=1.0))
    b = _build([value, momentum], strategy_slices=slices, spec=pf.PortfolioSpec(max_symbol_weight=1.0))
    assert a.to_dict() == b.to_dict()


def test_as_of_and_bar_are_stamped_not_invented():
    proposal = pf.WeightProposal("s", "manual", {"A": 0.5})
    target = _build([proposal], as_of_bar=42)
    assert target.as_of == AS_OF
    assert all(item.as_of_bar == 42 for item in target.weights)
    assert target.diagnostics.as_of == AS_OF


# ---------------------------------------------------------------------------
# 6. diagnostics.explain 的三个必答问题
# ---------------------------------------------------------------------------


def test_explain_answers_weight_source_and_exclusion():
    proposal = pf.inverse_volatility(
        [
            pf.Candidate("OK", volatility=0.20),
            pf.Candidate("MISS", volatility=None),
        ],
        strategy_id="iv",
    )
    target = _build([proposal], spec=pf.PortfolioSpec(max_symbol_weight=1.0))

    assert "1.000000" in target.explain("OK")
    assert "iv" in target.explain("OK")
    assert "missing_volatility" in target.explain("MISS")
    assert "不在本次任何策略候选" in target.explain("UNKNOWN")


def test_explain_names_the_constraint_that_cut_the_weight():
    proposal = pf.WeightProposal("s", "manual", {"A": 0.6})
    target = _build([proposal], spec=pf.PortfolioSpec(max_symbol_weight=0.2))
    text = target.explain("A")
    assert "max_symbol_weight" in text
    assert "0.600000" in text and "0.200000" in text


def test_inputs_are_not_mutated():
    """纯函数：调用方传入的列表/字典在调用后必须原样不动。"""
    proposal = pf.WeightProposal("s", "manual", {"A": 0.5, "B": 0.3})
    proposals = [proposal]
    current = {"A": 0.1}
    before_weights = dict(proposal.weights)
    before_current = dict(current)

    _build(proposals, current_weights=current, spec=pf.PortfolioSpec(max_symbol_weight=1.0))

    assert dict(proposal.weights) == before_weights
    assert dict(current) == before_current
    assert proposals == [proposal]


def test_candidate_order_does_not_change_scheme_weights():
    items = [
        pf.Candidate("LOW", volatility=0.10),
        pf.Candidate("MID", volatility=0.20),
        pf.Candidate("HIGH", volatility=0.40),
    ]
    forward = pf.inverse_volatility(items, strategy_id="iv")
    backward = pf.inverse_volatility(list(reversed(items)), strategy_id="iv")
    assert set(forward.weights) == set(backward.weights)
    for symbol, weight in forward.weights.items():
        assert backward.weights[symbol] == pytest.approx(weight)


def test_as_of_only_stamps_and_never_changes_weights():
    proposal = pf.WeightProposal("s", "manual", {"A": 0.4})
    one = pf.build_portfolio_target("2026-03-02", [proposal], spec=pf.PortfolioSpec(max_symbol_weight=1.0))
    two = pf.build_portfolio_target("2027-01-04", [proposal], spec=pf.PortfolioSpec(max_symbol_weight=1.0))
    assert one.weight_map == two.weight_map
    assert one.as_of == "2026-03-02" and two.as_of == "2027-01-04"


def test_on_conflict_net_keeps_position_and_marks_resolution():
    long_side = pf.WeightProposal("long", "manual", {"X": 0.6})
    short_side = pf.WeightProposal("short", "manual", {"X": -0.2})
    target = _build(
        [long_side, short_side],
        strategy_slices={"long": 0.5, "short": 0.5},
        spec=pf.PortfolioSpec(allow_short=True, max_symbol_weight=1.0),
        conflict_threshold=0.4,
        on_conflict="net",
    )
    assert target.weight_map["X"] == pytest.approx(0.2)
    report = target.diagnostics.conflicts[0]
    assert report.resolution == "netted"
    assert report.flattened is False


def test_equity_without_prices_is_noted_not_faked():
    proposal = pf.WeightProposal("s", "manual", {"A": 0.3})
    target = _build(
        [proposal],
        spec=pf.PortfolioSpec(max_symbol_weight=1.0, equity=100_000.0, min_notional=1_000.0),
    )
    assert any("缺少 prices" in note for note in target.diagnostics.notes)
    assert target.weight_map["A"] == pytest.approx(0.3)
    assert _hits(target, "trading_unit") == []


def test_target_dict_roundtrip_has_all_diagnostic_fields():
    proposal = pf.WeightProposal("s", "manual", {"A": 0.3})
    payload = _build([proposal]).to_dict()
    for key in ("as_of", "weights", "cash_weight", "gross_exposure", "diagnostics"):
        assert key in payload
    for key in ("raw_net_weights", "final_weights", "contributions", "conflicts",
                "constraints", "excluded", "turnover", "notes"):
        assert key in payload["diagnostics"]
    assert payload["weights"][0]["strategy_id"] == "s"
    assert payload["weights"][0]["reason"]

# ---------------------------------------------------------------------------
# normalize_and_cap_weights：策略权重 → 组合权重的规范化原语
# ---------------------------------------------------------------------------

def _legacy_apply_weight_cap(raw_weights, max_single_weight):
    """迁移前的实现（engine.portfolio_backtester 里的旧函数体），逐位等价对照用。"""
    import math as _math

    clean = {k: float(v) for k, v in raw_weights.items() if _math.isfinite(float(v)) and float(v) > 1e-6}
    if not clean:
        return {}
    total = sum(clean.values())
    if total <= 0:
        return {}
    weights = {k: v / total for k, v in clean.items()}

    cap = min(1.0, max(0.05, float(max_single_weight or 1.0)))
    if len(weights) == 1 or cap >= 1.0:
        return {k: min(cap, v) for k, v in weights.items()}
    if len(weights) * cap < 1.0 - 1e-9:
        return {k: min(cap, v) for k, v in weights.items()}
    for _ in range(12):
        over = {k: v - cap for k, v in weights.items() if v > cap + 1e-9}
        if not over:
            break
        excess = sum(over.values())
        for k in over:
            weights[k] = cap
        under = [k for k, v in weights.items() if v < cap - 1e-9]
        if not under:
            break
        under_sum = sum(weights[k] for k in under)
        if under_sum <= 1e-12:
            share = excess / len(under)
            for k in under:
                weights[k] += share
        else:
            for k in under:
                weights[k] += excess * (weights[k] / under_sum)
    return {k: round(v, 6) for k, v in weights.items() if v > 1e-6}


@pytest.mark.parametrize(
    ("raw", "cap"),
    [
        ({}, 0.35),
        ({"A": 1.0}, 0.35),
        ({"A": 1.0}, 1.0),
        ({"A": 0.8, "B": 0.1, "C": 0.1}, 0.35),
        ({"A": 0.6, "B": 0.3, "C": 0.1}, 0.4),
        ({"A": 0.5, "B": 0.5}, 0.3),
        ({"A": 0.9, "B": 0.05, "C": 0.05}, 0.05),
        ({"A": 0.0, "B": -1.0, "C": float("nan"), "D": 0.7}, 0.5),
        ({"A": 3.0, "B": 1.0}, 0.25),
    ],
)
def test_normalize_and_cap_matches_the_legacy_engine_implementation(raw, cap):
    assert pf.normalize_and_cap_weights(raw, cap) == _legacy_apply_weight_cap(raw, cap)


def test_normalize_and_cap_invariants_hold_on_random_inputs():
    import random

    rng = random.Random(20261208)
    for _ in range(300):
        n = rng.randint(1, 8)
        raw = {f"S{i}": rng.uniform(0.0, 5.0) for i in range(n)}
        cap = rng.choice([0.05, 0.1, 0.2, 0.3, 0.35, 0.5, 1.0, 1.5])
        got = pf.normalize_and_cap_weights(raw, cap)
        effective_cap = min(1.0, max(0.05, cap))
        assert all(value > 0 for value in got.values())
        assert all(value <= effective_cap + 1e-6 for value in got.values()), (raw, cap, got)
        # 6 位小数四舍五入最多让总和多出 n * 5e-7。
        assert sum(got.values()) <= 1.0 + 1e-5
        assert got == _legacy_apply_weight_cap(raw, cap)


def test_normalize_and_cap_filters_zero_negative_nan_and_text():
    got = pf.normalize_and_cap_weights(
        {"A": 0.0, "B": -0.5, "C": float("inf"), "D": "n/a", "E": 0.5},
        1.0,
    )
    assert got == {"E": 1.0}
