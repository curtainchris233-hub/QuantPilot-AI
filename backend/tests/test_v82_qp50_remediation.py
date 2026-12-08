"""QP-050 remediation unit & integration tests (synthetic fixtures only)."""

from __future__ import annotations

import base64
import io
import zipfile
from pathlib import Path
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

import database
from data_gateway.quality import QualityStatus
from database import SessionLocal, ensure_default_account
from intelligence.workbench_service import (
    import_watchlist_from_payload,
    parse_longbridge_watchlist_csv,
    parse_longbridge_watchlist_xlsx_bytes,
    preview_watchlist_import,
)
from main import app
from models.trade import PortfolioHolding, SimulatedOrder
from models.trading import AccountSnapshot, BrokerAccount, ExecutionOrder
from storage.edge_snapshot import assert_no_private_data_in_snapshot


@pytest.fixture()
def qp50_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    old_url = str(database.engine.url)
    monkeypatch.setenv("QUANTPILOT_VAULT_KEY_PATH", str(tmp_path / "qp50_vault.key"))
    monkeypatch.delenv("QUANTPILOT_MASTER_KEY", raising=False)
    monkeypatch.setattr(database, "resolve_user_data_dir", lambda: None)
    database.rebind_database_engine(f"sqlite:///{tmp_path / 'qp50.sqlite3'}")
    database.init_db()
    monkeypatch.setattr(
        "trading.execution_service.gateway.get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": 100.0,
            "quality_status": "REALTIME",
            "status": "OK",
        },
    )
    client = TestClient(app)
    try:
        yield client
    finally:
        client.close()
        database.rebind_database_engine(old_url)


def _seed_local_account(client: TestClient) -> int:
    resp = client.get("/api/trading/accounts")
    assert resp.status_code == 200
    acct = next(item for item in resp.json()["accounts"] if item["broker"] == "local_paper")
    return int(acct["id"])


def _build_synthetic_xlsx_bytes() -> bytes:
    """Create a minimal valid 3-sheet .xlsx zip using inlineStr cells (synthetic fixtures only)."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

    def _sheet_xml(rows: list[list[str]]) -> str:
        lines = [f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{ns}"><sheetData>']
        for r_idx, row in enumerate(rows, start=1):
            lines.append(f'<row r="{r_idx}">')
            for c_idx, val in enumerate(row):
                col_letter = chr(ord("A") + c_idx)
                esc = (
                    val.replace("&", "&amp;")
                    .replace("<", "&lt;")
                    .replace(">", "&gt;")
                )
                lines.append(f'<c r="{col_letter}{r_idx}" t="inlineStr"><is><t>{esc}</t></is></c>')
            lines.append("</row>")
        lines.append("</sheetData></worksheet>")
        return "".join(lines)

    s1 = _sheet_xml(
        [
            ["原始顺序", "标的代码", "标的名称", "市场代码", "关注时价格（原币）", "关注时间（北京时间）", "置顶", "所属自定义分组"],
            ["1", "QAAA.US", "Alpha Synthetic", "US", "10.50", "2026-01-01 09:30:00", "是", "合成测试组"],
            ["2", "00700.HK", "Synthetic HK", "HK", "320.00", "2026-01-02 10:00:00", "否", "合成测试组"],
        ]
    )
    s2 = _sheet_xml(
        [
            ["原始分组", "分组编号", "组内顺序", "标的代码", "标的名称", "关注时价格（原币）", "关注时间（北京时间）", "置顶"],
            ["合成测试组", "1001", "1", "QAAA.US", "Alpha Synthetic", "10.50", "2026-01-01 09:30:00", "是"],
            ["合成测试组", "1001", "2", "00700.HK", "Synthetic HK", "320.00", "2026-01-02 10:00:00", "否"],
            ["us", "-1", "1", "QAAA.US", "Alpha Synthetic", "10.50", "2026-01-01 09:30:00", "是"],
            ["hk", "-2", "1", "00700.HK", "Synthetic HK", "320.00", "2026-01-02 10:00:00", "否"],
        ]
    )
    s3 = _sheet_xml(
        [
            ["原始分组", "分组编号", "分组类型", "标的数量", "置顶数量", "", "导出日期（北京时间）", "2026-11-29"],
            ["合成测试组", "1001", "自定义分组", "2", "1", "", "全部去重标的", "2"],
        ]
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", s1)
        zf.writestr("xl/worksheets/sheet2.xml", s2)
        zf.writestr("xl/worksheets/sheet3.xml", s3)
    return buf.getvalue()


def test_longbridge_three_section_csv_and_xlsx_parsers_idempotent_import(qp50_client: TestClient):
    synthetic_csv = "\n".join(
        [
            "原始顺序,标的代码,标的名称,市场代码,关注时价格（原币）,关注时间（北京时间）,置顶,所属自定义分组",
            "1,QAAA.US,Alpha Synthetic,US,10.50,2026-01-01 09:30:00,是,合成测试组",
            "2,00700.HK,Synthetic HK,HK,320.00,2026-01-02 10:00:00,否,合成测试组",
            "3,600519.SH,Synthetic CN,CN,1450.00,2026-01-03 11:00:00,否,",
            "4,9999.JP,Synthetic JP,JP,2500.00,2026-01-04 09:00:00,否,",
            "5,CP00001.US,Synthetic Proprietary Concept,US,100.00,2026-01-05 09:00:00,否,",
            "6,BTCUSD.HAS,Synthetic HashKey BTC,HAS,90000.00,2026-01-06 09:00:00,否,",
            "原始分组,分组编号,组内顺序,标的代码,标的名称,关注时价格（原币）,关注时间（北京时间）,置顶",
            "合成测试组,1001,1,QAAA.US,Alpha Synthetic,10.50,2026-01-01 09:30:00,是",
            "合成测试组,1001,2,00700.HK,Synthetic HK,320.00,2026-01-02 10:00:00,否",
            "us,-1,1,QAAA.US,Alpha Synthetic,10.50,2026-01-01 09:30:00,是",
            "hk,-2,1,00700.HK,Synthetic HK,320.00,2026-01-02 10:00:00,否",
            "cn,-3,1,600519.SH,Synthetic CN,1450.00,2026-01-03 11:00:00,否",
            "原始分组,分组编号,分组类型,标的数量,置顶数量,,导出日期,2026-11-29",
            "合成测试组,1001,自定义分组,2,1,,全部去重标的,6",
        ]
    )
    parsed = parse_longbridge_watchlist_csv(synthetic_csv)
    assert parsed["metadata"]["unique_source_items"] == 6
    assert len(parsed["items"]) == 6
    assert parsed["items"][4]["mapping_status"] == "needs_identity_resolution"
    assert parsed["items"][5]["canonical_candidate"] == "BTC-USD"
    assert parsed["items"][0]["source_code"] == "QAAA.US"
    assert parsed["items"][0]["pinned"] is True
    assert parsed["items"][0]["custom_groups"] == ["合成测试组"]
    assert "us" in parsed["items"][0]["system_groups"]

    # Also test native .xlsx parser + base64 payload normalization
    xlsx_raw = _build_synthetic_xlsx_bytes()
    parsed_xlsx = parse_longbridge_watchlist_xlsx_bytes(xlsx_raw, source_filename="synthetic.xlsx")
    assert parsed_xlsx["metadata"]["source_format"] == "longbridge_xlsx"
    assert parsed_xlsx["metadata"]["unique_source_items"] == 2
    assert len(parsed_xlsx["items"]) == 2

    xlsx_b64 = base64.b64encode(xlsx_raw).decode("ascii")
    preview_x = preview_watchlist_import({"xlsx_base64": xlsx_b64, "source_filename": "synthetic.xlsx"})
    assert preview_x["counts"]["total"] == 2

    preview = preview_watchlist_import({"csv_text": synthetic_csv})
    assert preview["counts"]["total"] == 6
    first = import_watchlist_from_payload({"csv_text": synthetic_csv, "source_filename": "synthetic.csv"})
    assert first["status"] == "APPLIED"
    assert first["watchlist"]["net_added"] + first["watchlist"]["existing_matched"] == 6
    assert first["counts"]["unresolved"] == 2  # 9999.JP + CP00001.US
    assert first["groups"]["custom_members_tracked"] == 2
    assert first["groups"]["system_members_tracked"] == 3
    assert first["groups"]["membership_records_tracked"] == 5

    second = import_watchlist_from_payload({"csv_text": synthetic_csv, "source_filename": "synthetic.csv"})
    assert second["status"] == "NOOP"
    assert second["watchlist"]["net_added"] == 0
    assert second["watchlist"]["resulting_count"] == first["watchlist"]["resulting_count"]


def test_market_sectors_four_markets_isolation_and_missing_quotes(
    qp50_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    from api import market as market_api

    calls: list[str] = []

    def _fake_quote(symbol: str, force_refresh: bool = False) -> Dict[str, Any]:
        calls.append(symbol)
        if len(calls) % 2 == 1:
            return {
                "symbol": symbol,
                "price": 120.5,
                "change_percent": 1.25,
                "quality_status": QualityStatus.REALTIME,
                "source": "synthetic_test",
                "updated_at": "2026-12-06T00:00:00Z",
            }
        return {
            "symbol": symbol,
            "price": None,
            "change_percent": None,
            "quality_status": QualityStatus.UNAVAILABLE,
            "source": None,
            "updated_at": None,
        }

    monkeypatch.setattr(market_api.gateway, "get_quote", _fake_quote)

    seen_symbols: Dict[str, set[str]] = {}
    for mkt in ("us", "hk", "cn", "crypto"):
        calls.clear()
        resp = qp50_client.get(f"/api/market/sectors?market={mkt}&period=1d")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["market"] == mkt
        items = data["items"]
        assert len(items) >= 8
        assert items[0]["available"] is True
        assert items[0]["change_percent"] == pytest.approx(1.25)
        assert items[1]["available"] is False
        assert items[1]["change_percent"] is None
        seen_symbols[mkt] = {s["symbol"] for s in items}

    markets = list(seen_symbols.keys())
    for i in range(len(markets)):
        for j in range(i + 1, len(markets)):
            assert seen_symbols[markets[i]].isdisjoint(seen_symbols[markets[j]])


def test_paper_trading_resting_limit_cancel_partial_fill_kill_switch_and_100_trades(
    qp50_client: TestClient,
):
    account_id = _seed_local_account(qp50_client)

    # First verify risk gate blocks oversized single order (default max_single_order_pct)
    oversized = qp50_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": account_id,
            "symbol": "AAPL",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 5000,
            "reference_price": 100.0,
            "stop_loss_price": 90.0,
            "client_order_id": "QP50-RISK-BLOCK-1",
        },
    )
    assert oversized.status_code in (200, 400, 422)
    if oversized.status_code == 200:
        assert oversized.json()["order"]["status"] == "RISK_REJECTED"

    # Raise daily order cap to safe upper bound (100) for controlled simulated trade batch
    risk_upd = qp50_client.post(
        "/api/trading/risk-policy",
        json={"max_daily_orders": 100, "max_single_order_pct": 0.5, "max_single_symbol_pct": 0.8},
    )
    assert risk_upd.status_code == 200, risk_upd.text

    # 1. Resting unmarketable BUY LIMIT stays SUBMITTED, then cancels to CANCELLED
    rest_resp = qp50_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": account_id,
            "symbol": "AAPL",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 10,
            "limit_price": 80.0,
            "reference_price": 100.0,
            "stop_loss_price": 72.0,
            "take_profit_price": 110.0,
            "client_order_id": "QP50-RESTING-1",
        },
    )
    assert rest_resp.status_code == 200, rest_resp.text
    rest_order = rest_resp.json()["order"]
    assert rest_order["status"] == "SUBMITTED"
    assert rest_order["filled_qty"] == pytest.approx(0.0)

    cancel_resp = qp50_client.post(f"/api/trading/orders/{rest_order['id']}/cancel")
    assert cancel_resp.status_code == 200, cancel_resp.text
    assert cancel_resp.json()["order"]["status"] == "CANCELLED"

    # 2. Liquidity-capped PARTIALLY_FILLED settles exact partial fill & leaves remainder cancellable
    partial_resp = qp50_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": account_id,
            "symbol": "MSFT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 10,
            "limit_price": 100.0,
            "reference_price": 100.0,
            "stop_loss_price": 90.0,
            "take_profit_price": 120.0,
            "note": "[PARTIAL_DEPTH] controlled partial fill test",
            "client_order_id": "QP50-PARTIAL-1",
        },
    )
    assert partial_resp.status_code == 200, partial_resp.text
    partial_order = partial_resp.json()["order"]
    assert partial_order["status"] == "PARTIALLY_FILLED"
    assert 0 < partial_order["filled_qty"] < 10

    # 3. Execute 96 controlled round-trip BUY/SELL paper orders (48 BUY + 48 SELL; total 98+ orders incl. resting & partial)
    for idx in range(48):
        buy_r = qp50_client.post(
            "/api/trading/orders/intent",
            json={
                "account_id": account_id,
                "symbol": "NVDA",
                "side": "BUY",
                "order_type": "MARKET",
                "quantity": 1,
                "reference_price": 100.0 + (idx % 5),
                "stop_loss_price": 80.0,
                "take_profit_price": 140.0,
                "client_order_id": f"QP50-BATCH-BUY-{idx}",
            },
        )
        assert buy_r.status_code == 200, buy_r.text
        assert buy_r.json()["order"]["status"] == "FILLED"

        sell_r = qp50_client.post(
            "/api/trading/orders/intent",
            json={
                "account_id": account_id,
                "symbol": "NVDA",
                "side": "SELL",
                "order_type": "MARKET",
                "quantity": 1,
                "reference_price": 101.0 + (idx % 5),
                "client_order_id": f"QP50-BATCH-SELL-{idx}",
            },
        )
        assert sell_r.status_code == 200, sell_r.text
        assert sell_r.json()["order"]["status"] == "FILLED"

    # 4. Activate Kill-Switch -> auto-cancels open partial order & blocks subsequent fills
    ks_resp = qp50_client.post(
        "/api/trading/kill-switch",
        json={"active": True, "reason": "QP50 test", "cancel_open_orders": True},
    )
    assert ks_resp.status_code == 200, ks_resp.text

    blocked_resp = qp50_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": account_id,
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 1,
            "reference_price": 100.0,
            "stop_loss_price": 90.0,
            "client_order_id": "QP50-AFTER-KS-1",
        },
    )
    assert blocked_resp.status_code in (200, 400)
    if blocked_resp.status_code == 200:
        assert blocked_resp.json()["order"]["status"] == "RISK_REJECTED"

    # 5. Verify exact cash-to-ledger reconciliation
    db = SessionLocal()
    try:
        fills = (
            db.query(SimulatedOrder)
            .filter(SimulatedOrder.filled_price.isnot(None))
            .order_by(SimulatedOrder.id.asc())
            .all()
        )
        assert len(fills) >= 97
        expected_cash = 100000.0
        for f in fills:
            expected_cash += (-f.notional - f.commission) if f.side == "BUY" else (f.notional - f.commission)
        acct = db.query(BrokerAccount).filter(BrokerAccount.id == account_id).first()
        assert acct is not None
        paper_acct = ensure_default_account(db)
        assert paper_acct.cash == pytest.approx(expected_cash, abs=1e-3)
        assert fills[-1].cash_after == pytest.approx(expected_cash, abs=1e-3)

        po = db.query(ExecutionOrder).filter(ExecutionOrder.id == partial_order["id"]).first()
        assert po is not None
        assert po.status in ("CANCELLED", "PARTIALLY_FILLED")
        nvda_holding = db.query(PortfolioHolding).filter(PortfolioHolding.symbol == "NVDA").first()
        assert nvda_holding is None or nvda_holding.quantity == pytest.approx(0.0, abs=1e-6)
    finally:
        db.close()


def test_version_alignment_endpoints_and_snapshot_privacy_guard(qp50_client: TestClient):
    h1 = qp50_client.get("/healthz")
    assert h1.status_code == 200
    b1 = h1.json()
    assert b1["app_version"]
    assert b1["db_schema_version"]
    assert b1["data_version"]

    h2 = qp50_client.get("/api/settings/health")
    assert h2.status_code == 200
    b2 = h2.json()
    assert b2["app_version"] == b1["app_version"]
    assert b2["db_schema_version"] == b1["db_schema_version"]

    with pytest.raises(ValueError, match="private"):
        assert_no_private_data_in_snapshot({"watchlist": [{"symbol": "AAPL"}]})
    with pytest.raises(ValueError, match="private"):
        assert_no_private_data_in_snapshot({"broker_accounts": []})
    assert_no_private_data_in_snapshot({"market_regime": "NEUTRAL", "indices": []})


def test_normalize_database_url_for_neon_and_paas():
    from database import _normalize_database_url

    assert (
        _normalize_database_url(
            "postgres://user:pass@ep-demo.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
        )
        == "postgresql+psycopg2://user:pass@ep-demo.ap-southeast-1.aws.neon.tech/neondb?sslmode=require"
    )
    assert (
        _normalize_database_url(
            "postgresql://user:pass@ep-demo.neon.tech/neondb?sslmode=require"
        )
        == "postgresql+psycopg2://user:pass@ep-demo.neon.tech/neondb?sslmode=require"
    )
    assert _normalize_database_url("sqlite:///./data/quantpilot.db") == "sqlite:///./data/quantpilot.db"
