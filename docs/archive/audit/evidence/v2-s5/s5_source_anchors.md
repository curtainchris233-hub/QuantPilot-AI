# S5 baseline source anchors (read-only)

All paths relative to repo root; line numbers are current as of 2026-12-12.

## S5-01 AI research evidence

| Claim | Anchor |
|---|---|
| Evidence anchors `[E1]..[En]`, strict facts/inferences/falsification separation | `backend/research/service.py:1-16` |
| LLM synthesis constrained to evidence IDs; fallback deterministic | `backend/research/service.py:103-233` |
| 10-dimension brief, falsification conditions | `backend/research/service.py:720-844` |
| Output blocks `facts`, `inferences`, `falsification_conditions`, `ai_interpretation` | `backend/research/service.py:1007-1034` |
| Six research roles incl. event uncertainty | `backend/research/roles.py` (derive_research_roles) |
| Counterarguments / Devil's Advocate + pre-mortem | `backend/trading/ai_veto.py:798` (`run_thesis_stress_test`), prompt at 204 |
| API | `backend/api/research.py` `GET /api/research/{symbol}`, `POST /{symbol}/stress-test` |
| Schemas | `backend/schemas/research.py` ResearchBriefResponse / ThesisStressTestResponse |

## S5-02 Multi-factor research

| Claim | Anchor |
|---|---|
| 20 transparent cross-market factor catalog, families, PIT flags | `backend/engine/factors/catalog.py:1-...`; `FACTOR_CATALOG` |
| Spearman Rank IC / ICIR / t-stat / positive rate / decay 1/5/10/20 | `backend/engine/factors/analyzer.py:669-832` |
| Quantile Q1..QK + 1x/2x cost stress | `analyzer.py:364-558`; `_simulate_quantile_portfolios` |
| Cross-factor correlation/redundancy `|corr|>=0.70` | `analyzer.py:839-...` |
| PIT fundamentals gate (`PIT_DATA_REQUIRED`) | `analyzer.py:650-666` |
| Append-only trial ledger + holdout unseal pollution | `analyzer.py:66-165`; `EngineResearchTrial` |
| API | `backend/api/engine.py` `/factors/catalog`, `/factors/evaluate`, `/factors/studies` |
| Tests | `tests/test_v52_factor_lab_and_c01_c18_contracts.py`, `tests/test_v42_factors_and_strategy_families.py` |

**Gap:** no industry/sector exposure or sector-neutralization in analyzer/backtester (grep `industry|sector` in `engine/factors`/`engine/portfolio_backtester.py` only catalog rationale). No rolling OOS split or regime-adaptation report for factors (single full-sample IC/decay; strategy verifier has regime split, factor lab does not).

## S5-03 Six candidate directions

| Direction | Implemented | Validation / gap |
|---|---|---|
| Multi-period trend (1d direction, 4h structure, 1h trigger) | `backend/trend/service.py:51 build_multi_timeframe_resonance` (1wk+1d+60m, fallback 1mo+1wk+1d); `trend/planner.py:170 synthesize_multi_timeframe` | Analysis/replay only; tests `test_trend_workbench.py`, `test_v2_w1_timeframes.py`; no tradeable multi-timeframe strategy in `backtest/strategies.py` and no 12-stage run for it. **Gap.** |
| Volatility contraction breakout | `backtest/strategies.py:324 VolatilitySqueezeBreakoutStrategy`, registered `squeeze_volatility_breakout` | Causality/2D plateau tested (`test_v42`); shadow benchmark `autopilot_us_vol_squeeze_v1` PASS (OOS +19.49%, 2x +29.92%, plateau 100%). Implemented. |
| Liquidity sweep reversal | No explicit "sweep" implementation (grep `sweep|扫荡|stop hunt` in backtest/engine/trend → only param sweeps/expiry_sweep) | Closest: `rsi_reversion` (mean reversion) and `crypto_funding_liquidity` (order-flow); no key-level sweep-and-reclaim candidate. **Gap.** |
| Trend pullback | `engine/signals/signal_registry.py` `pullback_ma20_stabilize`; `engine/ai_strategy_copilot.py:144 pullback_trend` DSL template; `library/strategies/04_rsi_pullback_uptrend.py` standalone | Not a canonical `backtest/strategies.py` strategy; no 12-stage/shadow benchmark entry. **Partial/gap.** |
| Adaptive momentum | `backtest/strategies.py:90 TimeSeriesMomentumVolTargetStrategy` (`tsmom_vol_target`); deployment regime scaling (`deployment_runner.py` regime_scale) | Causality/plateau tested; shadow benchmark `autopilot_us_core_trend_v1` PASS (OOS +12.61%, 2x +10.00%, plateau 75%); crypto trend PASS. Implemented/partial (no explicit parameter regime adaptation beyond vol-target/regime scale). |
| Multi-factor stock selection | `backtest/strategies.py:171 MultiFactorAlphaRotationStrategy`; factor lab 20 factors | Validated: `test_v42` causality/plateau; shadow benchmark PASS; factor lab IC/quantile/2x/corr. Implemented. |

## S5-04 Unified validation flow

| Stage | Evidence |
|---|---|
| Hypothesis / economic thesis / invalidation | `backtest/strategies.py:1-13`, `STRATEGY_FAMILY_CATALOG` at 803; each spec has `economic_rationale`, `execution_conditions`, `invalidation_conditions` |
| Historical backtest + benchmark | `backtest/engine.py`; `backtest/metrics.py` benchmark/excess/Sharpe/DSR; `shadow_fleet_benchmarks.json` `metrics_full_1x` includes benchmark QQQ/510300 etc. |
| Future-data check | `strategy_lab/verifier.py:run_lookahead_and_stability_audit`; `scripts/verify_factor_causality.py`; `tests/test_phase0_strategy_causality.py`, `test_v41...` |
| Rolling OOS | `backtest/validator.py:139 run_walk_forward_validation`; 12-stage Stage 5; `tests/test_strategy_validation.py::test_walk_forward_and_ledoit_wolf_risk_parity` |
| Cost stress | 12-stage Stage 8 (`1x/2x/3x`, 2% ADV); factor quantile 2x; `test_v41...` |
| Parameter stability | `backtest/robustness.py:253 run_2d_param_heatmap` (plateau/spike); 12-stage Stage 6 |
| Independent recompute | `scripts/verify_backtest_independent.py` PASS; `scripts/verify_factor_causality.py` PASS; **not wired in CI** (grep `.github/workflows` no reference) → gap |
| Cloud forward simulation | deployment VIRTUAL_PAPER fleet + `strategy_lab/verifier.py` Stage 11; real DB 10 deployments / 5 days / shadow_sessions 0 → gap (see S5-05) |

12-stage verifier: `backend/strategy_lab/verifier.py:1-16` (stage list), `run_12_stage_validation` at 199; Stage 11 at 843; Stage 12 at 865. Thresholds `strategy_lab/registry.py:35-48` (min_shadow_days=14, min_shadow_trades=10).

## S5-05 Forward simulation

| Claim | Evidence |
|---|---|
| 10 default VIRTUAL_PAPER deployments | real DB `engine_deployments` = 10, all RUNNING; created 2026-12-07 |
| Forward activity | 129 FILLED virtual orders; last watermark 2026-12-08/09; only ~5 calendar days |
| StrategyVersion state | 17 versions: 15 RESEARCH, 1 VALIDATED (`rsi_reversion` id14), 1 RETIRED; deployments link versions 1..10 (all RESEARCH) |
| Shadow gate | `shadow_sessions`=0, `shadow_trades`=0; Stage 11 requires ≥14 days & ≥10 closed trades → no PASS |
| Historical vs forward | `shadow_fleet_benchmarks.json` is 2y historical (2025-05..2026-12-02), not forward; 7 PASS/3 WARN/0 REJECT |
| Forward parity replay | `tests/test_v71_strategy_matrix_and_shadow_parity.py` 7 passed (plus 6 V60) |
| Autopilot cycle/status | `engine/autopilot.py:746 ensure_default_shadow_fleet`, 1063 status, 1276 cycle; `api/engine.py` shadow endpoints |
