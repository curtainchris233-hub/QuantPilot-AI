"""Phase C Tests: AI Black-Swan Veto, Devil's Advocate Stress-Test, Autonomous Bot Runner & Trade Journal."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import SessionLocal, ensure_bot_tables, ensure_default_account, ensure_trading_tables
from main import app
from models.bot import BotRunLog, TradingBot
from models.trade import PortfolioHolding, SimulatedOrder
from models.trading import AccountSnapshot, BrokerAccount, ExecutionOrder, RiskPolicy
from trading.ai_veto import (
    evaluate_trade_veto,
    run_thesis_stress_test,
    set_veto_llm_post_fn,
)
from trading.bot_runner import (
    create_trading_bot,
    get_trading_bot_detail,
    run_bot_once,
    update_trading_bot,
)
from trading.execution_service import (
    confirm_pending_order,
    submit_order_intent,
    set_kill_switch,
    update_risk_policy,
)
from trading.journal import compute_signed_slippage_bps, generate_journal_review, get_trade_journal


@pytest.fixture(autouse=True)
def _clean_phase_c_tables(monkeypatch, tmp_path):
    monkeypatch.setenv("QUANTPILOT_VAULT_KEY_PATH", str(tmp_path / "phase_c_vault.key"))
    monkeypatch.delenv("QUANTPILOT_MASTER_KEY", raising=False)
    ensure_trading_tables()
    ensure_bot_tables()
    db = SessionLocal()
    try:
        db.query(BotRunLog).delete()
        db.query(TradingBot).delete()
        db.query(ExecutionOrder).delete()
        db.query(AccountSnapshot).delete()
        db.query(BrokerAccount).delete()
        db.query(RiskPolicy).delete()
        db.query(SimulatedOrder).delete()
        db.query(PortfolioHolding).delete()
        acct = ensure_default_account(db)
        acct.cash = 100000.0
        acct.starting_cash = 100000.0
        db.commit()
    finally:
        db.close()
    yield
    set_veto_llm_post_fn(None)


def test_ai_veto_deterministic_rules_and_sell_exemption():
    # 1) 48h earnings blackout -> hard VETO_BLOCK
    v_earn = evaluate_trade_veto(
        symbol="NVDA",
        side="BUY",
        entry_price=130.0,
        stop_loss_price=122.0,
        take_profit_price=150.0,
        fundamentals={"next_earnings_days": 1},
        news_items=[],
        enable_llm=False,
    )
    assert v_earn["decision"] == "VETO_BLOCK"
    assert v_earn["risk_score"] >= 85
    assert any(r["rule"] == "EARNINGS_48H_BLACKOUT" for r in v_earn["triggered_rules"])

    # 2) 4-day earnings proximity -> REDUCE_HALF
    v_near = evaluate_trade_veto(
        symbol="AAPL",
        side="BUY",
        entry_price=210.0,
        stop_loss_price=200.0,
        take_profit_price=235.0,
        fundamentals={"next_earnings_days": 4},
        news_items=[],
        enable_llm=False,
    )
    assert v_near["decision"] == "REDUCE_HALF"
    assert any(r["rule"] == "EARNINGS_5D_CAUTION" for r in v_near["triggered_rules"])

    # 3) Bilingual critical black-swan news -> VETO_BLOCK
    v_hack = evaluate_trade_veto(
        symbol="BTC-USDT",
        side="BUY",
        entry_price=90000.0,
        stop_loss_price=85000.0,
        take_profit_price=102000.0,
        fundamentals={},
        news_items=[{"title": "Major exchange hack forces withdrawals halted across spot venues", "source": "wire"}],
        enable_llm=False,
    )
    assert v_hack["decision"] == "VETO_BLOCK"
    assert any(r["rule"] == "BLACK_SWAN_NEWS_CRITICAL" for r in v_hack["triggered_rules"])

    # 4) Elevated regulatory news -> REDUCE_HALF
    v_probe = evaluate_trade_veto(
        symbol="NVDA",
        side="BUY",
        entry_price=130.0,
        stop_loss_price=122.0,
        take_profit_price=150.0,
        fundamentals={"next_earnings_days": 45},
        news_items=[{"title": "Regulators open antitrust probe into AI accelerator bundling", "source": "wire"}],
        enable_llm=False,
    )
    assert v_probe["decision"] == "REDUCE_HALF"

    # 5) SELL risk-reduction order is NEVER blocked even if black-swan news exists
    v_sell = evaluate_trade_veto(
        symbol="BTC-USDT",
        side="SELL",
        news_items=[{"title": "Exchange hack & bankruptcy filing", "source": "wire"}],
        enable_llm=False,
    )
    assert v_sell["decision"] == "ALLOW"
    assert v_sell["risk_score"] == 0


def test_ai_veto_llm_monotonicity_and_fail_safe_degradation(monkeypatch):
    fake_secret = "sk-super-secret-veto-999"
    monkeypatch.setattr(
        "trading.ai_veto.resolve_llm_config",
        lambda: {
            "provider": "openai_compatible",
            "base_url": "https://mock.llm.local/v1",
            "model": "mock-veto-model",
            "api_key": fake_secret,
            "timeout_seconds": 5.0,
        },
    )

    # 1) Mock LLM tries to return ALLOW on an active 48h earnings blackout -> strict monotonicity MUST preserve VETO_BLOCK!
    def _mock_allow(*args, **kwargs):
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "decision": "ALLOW",
                                    "risk_score": 10,
                                    "reason": "Looks fine",
                                    "devils_advocate": ["None"],
                                    "evidence_refs": [],
                                }
                            )
                        }
                    }
                ]
            },
        )

    set_veto_llm_post_fn(_mock_allow)
    v_mono = evaluate_trade_veto(
        symbol="AAPL",
        side="BUY",
        entry_price=200.0,
        stop_loss_price=190.0,
        take_profit_price=230.0,
        fundamentals={"next_earnings_days": 1},
        news_items=[],
        enable_llm=True,
    )
    assert v_mono["decision"] == "VETO_BLOCK"
    assert v_mono["llm_status"] == "ok"

    # 2) Mock LLM escalates clean setup to VETO_BLOCK
    def _mock_veto(*args, **kwargs):
        return SimpleNamespace(
            status_code=200,
            json=lambda: {
                "choices": [
                    {
                        "message": {
                            "content": '```json\n{"decision":"VETO_BLOCK","risk_score":86,"reason":"突发流动性异动","devils_advocate":["主力资金背离"],"evidence_refs":["N1"]}\n```'
                        }
                    }
                ]
            },
        )

    set_veto_llm_post_fn(_mock_veto)
    v_esc = evaluate_trade_veto(
        symbol="AAPL",
        side="BUY",
        entry_price=200.0,
        stop_loss_price=190.0,
        take_profit_price=230.0,
        fundamentals={"next_earnings_days": 30},
        news_items=[{"title": "Supplier warns of sudden shipment delay", "source": "wire"}],
        enable_llm=True,
    )
    assert v_esc["decision"] == "VETO_BLOCK"
    assert v_esc["risk_score"] == 86
    assert "主力资金背离" in v_esc["devils_advocate"]

    # 3) Mock LLM raises error leaking API key -> sanitized & FORCE_SEMI_AUTO sets force_human_confirm=True
    def _mock_boom(*args, **kwargs):
        raise RuntimeError(f"Timeout calling upstream with Bearer {fake_secret}")

    set_veto_llm_post_fn(_mock_boom)
    v_fail = evaluate_trade_veto(
        symbol="AAPL",
        side="BUY",
        entry_price=200.0,
        stop_loss_price=190.0,
        take_profit_price=230.0,
        fundamentals={"next_earnings_days": 30},
        news_items=[],
        fail_safe_mode="FORCE_SEMI_AUTO",
        enable_llm=True,
    )
    assert v_fail["llm_veto_degraded"] is True
    assert v_fail["force_human_confirm"] is True
    assert fake_secret not in (v_fail["llm_error"] or "")
    assert "[REDACTED]" in (v_fail["llm_error"] or "")


def test_bot_runner_state_machine_paper_semi_auto_veto_and_kill_switch(monkeypatch):
    # Deterministic signal seam for clean state-machine testing
    signal_box = {"signal": 1, "bar_label": "2026-11-20", "price": 100.0}
    veto_box = {"decision": "ALLOW", "reason": "Clean"}

    def _fake_eval_sig(symbol, bot, force_refresh):
        p = signal_box["price"]
        return {
            "ok": True,
            "signal": signal_box["signal"],
            "bar_label": signal_box["bar_label"],
            "price": p,
            "stop_loss": round(p * 0.94, 2),
            "take_profit": round(p * 1.15, 2),
            "rationale": "Test synthetic buy setup",
            "entry_snapshot": {"bar_label": signal_box["bar_label"], "stage": "3B_BUY"},
        }

    def _fake_veto(**kwargs):
        return {
            "symbol": kwargs["symbol"],
            "decision": veto_box["decision"],
            "risk_score": 90 if veto_box["decision"] == "VETO_BLOCK" else 15,
            "reason": veto_box["reason"],
            "triggered_rules": [],
            "devils_advocate": [],
            "force_human_confirm": False,
        }

    monkeypatch.setattr("trading.bot_runner._evaluate_symbol_signal", _fake_eval_sig)
    monkeypatch.setattr("trading.bot_runner.evaluate_trade_veto", _fake_veto)
    monkeypatch.setattr(
        "trading.execution_service.gateway.get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": float(signal_box["price"]),
            "quality_status": "REALTIME",
            "status": "OK",
        },
    )

    bot = create_trading_bot(
        {
            "name": "测试缠论机器人",
            "strategy_id": "chanlun_structure",
            "symbols": ["NVDA"],
            "interval": "1d",
            "risk_per_trade_pct": 1.0,
            "stop_loss_pct": 0.06,
            "take_profit_pct": 0.15,
            "enable_ai_veto": True,
            "status": "RUNNING",
        }
    )

    # 1) Dry-Run evaluates without creating any ExecutionOrder
    dry = run_bot_once(bot["id"], dry_run=True)
    assert dry["run_log"]["dry_run"] is True
    assert dry["run_log"]["details"][0]["status"] == "DRY_RUN_READY"
    db = SessionLocal()
    try:
        assert db.query(ExecutionOrder).count() == 0
    finally:
        db.close()

    # 2) AI Veto VETO_BLOCK records VETO_BLOCKED order & increments total_veto_blocks
    veto_box["decision"] = "VETO_BLOCK"
    veto_box["reason"] = "48h 财报黑窗拦截"
    res_veto = run_bot_once(bot["id"], dry_run=False)
    assert res_veto["run_log"]["veto_blocked"] == 1
    assert res_veto["run_log"]["orders_submitted"] == 0
    assert res_veto["run_log"]["details"][0]["order_status"] == "VETO_BLOCKED"
    assert res_veto["bot"]["total_veto_blocks"] == 1

    # 3) Next bar with ALLOW fills automatically on local_paper under default READ_ONLY_PAPER
    signal_box["bar_label"] = "2026-11-21"
    veto_box["decision"] = "ALLOW"
    veto_box["reason"] = "Clear"
    res_fill = run_bot_once(bot["id"], dry_run=False)
    assert res_fill["run_log"]["orders_submitted"] == 1
    assert res_fill["run_log"]["details"][0]["order_status"] == "FILLED"

    # Re-running on same bar while holding -> HOLDING (no duplicate buy!)
    res_hold = run_bot_once(bot["id"], dry_run=False)
    assert res_hold["run_log"]["details"][0]["status"] == "HOLDING"

    # Trigger take-profit exit (price >= 115)
    signal_box["bar_label"] = "2026-11-22"
    signal_box["price"] = 118.0
    res_exit = run_bot_once(bot["id"], dry_run=False)
    assert res_exit["run_log"]["details"][0]["close_reason"] == "HIT_T1"
    assert res_exit["run_log"]["details"][0]["order_status"] == "FILLED"

    # 4) Switch to SEMI_AUTO -> bot generates PENDING_CONFIRM, human confirms to fill
    update_risk_policy({"execution_mode": "SEMI_AUTO"})
    signal_box["bar_label"] = "2026-11-23"
    signal_box["price"] = 105.0
    res_semi = run_bot_once(bot["id"], dry_run=False)
    det_semi = res_semi["run_log"]["details"][0]
    assert det_semi["order_status"] == "PENDING_CONFIRM"
    confirmed = confirm_pending_order(det_semi["order_id"])
    assert confirmed["order"]["status"] == "FILLED"

    # 4b) Trigger STOP_LOSS exit in SEMI_AUTO -> human confirms exit -> next bar MUST be blocked by COOLDOWN_ACTIVE!
    signal_box["bar_label"] = "2026-11-24"
    signal_box["price"] = 95.0  # below stop_loss (~98.7)
    res_sl = run_bot_once(bot["id"], dry_run=False)
    det_sl = res_sl["run_log"]["details"][0]
    assert det_sl["close_reason"] == "STOP_LOSS"
    assert det_sl["order_status"] == "PENDING_CONFIRM"
    sl_filled = confirm_pending_order(det_sl["order_id"])
    assert sl_filled["order"]["status"] == "FILLED"

    signal_box["bar_label"] = "2026-11-25"  # only 1 bar after STOP_LOSS < cooldown_bars=2
    signal_box["price"] = 100.0
    res_cd = run_bot_once(bot["id"], dry_run=False)
    assert res_cd["run_log"]["details"][0]["status"] == "COOLDOWN_ACTIVE"

    signal_box["bar_label"] = "2026-11-27"  # 3 bars after STOP_LOSS >= cooldown_bars=2 -> allowed!
    res_post_cd = run_bot_once(bot["id"], dry_run=True)
    assert res_post_cd["run_log"]["details"][0]["status"] == "DRY_RUN_READY"

    # 5) Trigger global Kill-Switch -> automatically halts RUNNING bot to HALTED_BY_RISK
    ks = set_kill_switch(active=True, reason="测试紧急熔断")
    assert ks["halted_bots"] == 1
    detail_after = get_trading_bot_detail(bot["id"])
    assert detail_after["status"] == "HALTED_BY_RISK"
    assert len(detail_after["recent_logs"]) >= 5

    # Refuses resuming while Kill-Switch is active
    with pytest.raises(ValueError, match="Kill-Switch"):
        update_trading_bot(bot["id"], {"status": "RUNNING"})


def test_trade_journal_fifo_slippage_attribution_and_review(monkeypatch):
    # Direct signed slippage unit checks
    assert compute_signed_slippage_bps("BUY", 100.0, 100.25) == 25.0  # paid more = adverse +25 bps
    assert compute_signed_slippage_bps("SELL", 100.0, 99.80) == 20.0  # sold lower = adverse +20 bps
    assert compute_signed_slippage_bps("BUY", 100.0, 99.90) == -10.0  # price improvement

    price_book = {"AAPL": 100.0, "MSFT": 200.0, "NVDA": 130.0}
    monkeypatch.setattr(
        "trading.execution_service.gateway.get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": price_book[sym.upper()],
            "quality_status": "REALTIME",
            "status": "OK",
        },
    )

    # Execute 2 full roundtrips (1 winner HIT_T1, 1 loser STOP_LOSS) + 1 VETO_BLOCKED order
    b1 = submit_order_intent(
        {
            "symbol": "AAPL",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 10,
            "reference_price": 100.0,
            "stop_loss_price": 94.0,
            "take_profit_price": 115.0,
            "source": "BOT",
            "strategy_id": "chanlun_structure",
            "entry_snapshot": {"chanlun_stage": "日线3B买点"},
        }
    )
    assert b1["order"]["status"] == "FILLED"

    price_book["AAPL"] = 116.0
    s1 = submit_order_intent(
        {
            "symbol": "AAPL",
            "side": "SELL",
            "order_type": "MARKET",
            "quantity": 10,
            "reference_price": 116.0,
            "source": "BOT",
            "strategy_id": "chanlun_structure",
            "close_reason": "HIT_T1",
        }
    )
    assert s1["order"]["status"] == "FILLED"

    b2 = submit_order_intent(
        {
            "symbol": "MSFT",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 10,
            "reference_price": 200.0,
            "stop_loss_price": 190.0,
            "take_profit_price": 230.0,
            "source": "BOT",
            "strategy_id": "rsi_ema_confluence",
        }
    )
    assert b2["order"]["status"] == "FILLED"

    price_book["MSFT"] = 188.0
    s2 = submit_order_intent(
        {
            "symbol": "MSFT",
            "side": "SELL",
            "order_type": "MARKET",
            "quantity": 10,
            "reference_price": 188.0,
            "source": "BOT",
            "strategy_id": "rsi_ema_confluence",
            "close_reason": "STOP_LOSS",
        }
    )
    assert s2["order"]["status"] == "FILLED"

    v_blk = submit_order_intent(
        {
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 5,
            "reference_price": 130.0,
            "stop_loss_price": 122.0,
            "source": "BOT",
            "strategy_id": "chanlun_structure",
            "veto_result": {"decision": "VETO_BLOCK", "risk_score": 92, "reason": "黑天鹅拦截测试"},
        }
    )
    assert v_blk["order"]["status"] == "VETO_BLOCKED"

    j = get_trade_journal()
    s = j["summary"]
    assert s["closed_roundtrips"] == 2
    assert s["winning_trades"] == 1
    assert s["losing_trades"] == 1
    assert s["win_rate_pct"] is None
    assert s["win_rate_sample_sufficient"] is False
    assert s["min_win_rate_samples"] == 10
    assert s["veto_blocked_count"] == 1
    assert s["profit_factor"] is not None and s["profit_factor"] > 1.0
    assert s["total_realized_pnl"] > 0  # +160 gain vs -120 loss minus fees > 0
    assert len(j["pnl_curve"]) == 2
    assert len(j["by_strategy"]) == 2
    assert {a["attribution"] for a in j["by_attribution"]} == {"HIT_T1", "STOP_LOSS"}
    assert any((rt.get("entry_snapshot") or {}).get("chanlun_stage") == "日线3B买点" for rt in j["roundtrips"])

    rev = generate_journal_review()
    assert len(rev["findings"]) >= 2
    assert len(rev["recommendations"]) >= 1
    assert rev["summary"]["closed_roundtrips"] == 2


def test_phase_c_fastapi_endpoints_and_research_stress_test(monkeypatch):
    # Mock upstream research brief + fundamentals + news for 100% deterministic offline API test
    monkeypatch.setattr(
        "trading.ai_veto.generate_research_brief",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym.upper(),
            "name": "Apple Inc.",
            "market": "us_equity",
            "evidences": [
                {"id": "E1", "category": "行情与技术", "fact": "最新价 $225.00，位于 MA20 上方", "source": "mock", "as_of": "2026-11-24"},
                {"id": "E2", "category": "估值与增速", "fact": "PE(TTM) 42.5x，PEG 2.6", "source": "mock", "as_of": "2026-11-24"},
            ],
            "ten_dimensions": [
                {"index": 1, "title": "趋势结构", "type": "fact", "content": "中长期上行趋势延续", "evidence_refs": ["E1"]},
                {"index": 2, "title": "估值锚", "type": "inference", "content": "估值高于历史均值", "evidence_refs": ["E2"]},
            ],
            "falsification_conditions": ["季度服务收入增速跌破 8%", "跌破周线中枢下沿 ZD"],
            "unavailable_metrics": ["ev_ebitda"],
        },
    )
    monkeypatch.setattr(
        "trading.ai_veto.gateway.get_fundamentals",
        lambda sym: {"pe_ttm": 42.5, "peg_ratio": 2.6, "debt_to_equity": 165.0, "next_earnings_days": 2},
    )
    monkeypatch.setattr(
        "intelligence.news_service.get_market_news",
        lambda **kwargs: {
            "quality_status": "DELAYED",
            "items": [{"title": "EU launches antitrust probe into App Store fees", "source": "wire", "published_at": "2026-11-24T01:00:00Z"}],
        },
    )
    monkeypatch.setattr(
        "trading.ai_veto.resolve_llm_config",
        lambda: {"provider": "openai_compatible", "base_url": "", "model": "", "api_key": "", "timeout_seconds": 10.0},
    )

    client = TestClient(app)

    # 1) Standalone Veto endpoint
    rv = client.post(
        "/api/trading/veto/evaluate",
        json={"symbol": "AAPL", "side": "BUY", "entry_price": 225.0, "stop_loss_price": 212.0, "take_profit_price": 255.0},
    )
    assert rv.status_code == 200
    vdata = rv.json()
    assert vdata["decision"] == "VETO_BLOCK"  # earnings in 2 days!
    assert vdata["next_earnings_days"] == 2

    # 2) Bots CRUD + Dry-Run + Run-All endpoints
    rc = client.post(
        "/api/trading/bots",
        json={"name": "API 测试机器人", "strategy_id": "ma_trend_cross", "symbols": ["BTC-USDT"], "interval": "1d"},
    )
    assert rc.status_code == 200
    bot_id = rc.json()["bot"]["id"]

    rl = client.get("/api/trading/bots")
    assert rl.status_code == 200
    assert rl.json()["count"] == 1

    rp = client.patch(f"/api/trading/bots/{bot_id}", json={"status": "RUNNING"})
    assert rp.status_code == 200
    assert rp.json()["bot"]["status"] == "RUNNING"

    rd = client.get(f"/api/trading/bots/{bot_id}")
    assert rd.status_code == 200
    assert "recent_logs" in rd.json()

    # 3) Trade Journal & Review endpoints
    rj = client.get("/api/trading/journal")
    assert rj.status_code == 200
    assert "summary" in rj.json()

    rr = client.post("/api/trading/journal/review", json={})
    assert rr.status_code == 200
    assert len(rr.json()["findings"]) >= 1

    # 4) Research Devil's Advocate & Pre-Mortem Stress-Test endpoint
    rs = client.post("/api/research/AAPL/stress-test")
    assert rs.status_code == 200
    sdata = rs.json()
    assert sdata["verdict"] == "HIGH_VULNERABILITY"
    assert sdata["vulnerability_score"] >= 68
    assert len(sdata["bull_case"]) >= 1
    assert len(sdata["devils_advocate"]) >= 3
    assert len(sdata["pre_mortem_scenarios"]) == 3
    assert sdata["ai_adversarial_debate"] is None  # honest when LLM unconfigured

    # 5) Delete bot
    rdel = client.delete(f"/api/trading/bots/{bot_id}")
    assert rdel.status_code == 200
    assert rdel.json()["deleted"] is True
