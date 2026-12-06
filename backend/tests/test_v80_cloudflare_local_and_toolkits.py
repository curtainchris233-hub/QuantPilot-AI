"""Offline unit & API tests for Scheme A (Cloudflare + Local) & Dual Toolkits (v8.0)."""

from __future__ import annotations

import io
import json
import struct
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from data_gateway.access_policy import SourceAccessDenied
from data_gateway.cn_sources import (
    apply_sina_adjust_factors,
    compute_cls_sign,
    fetch_cls_telegraph,
    fetch_cn_tencent_kline,
    fetch_cninfo_announcements,
    fetch_sina_adjust_factors,
    fetch_sina_cn_financials,
    fetch_szse_trading_calendar,
    fetch_tdx_daily_archive,
    fetch_tencent_mingxi_ticks,
    fetch_wallstreetcn_lives,
    fetch_wallstreetcn_macro_calendar,
    splice_mingxi_pages,
)
from data_gateway.global_sources import (
    BLS_CITATION_DISCLAIMER,
    BLS_CORE_SERIES,
    fetch_bls_release_calendar,
    fetch_bls_us_macro_latest,
    fetch_cboe_delayed_options_chain,
    fetch_cboe_vix_term_structure,
    fetch_eastmoney_us_hk_fundamentals,
    fetch_eastmoney_us_hk_quote,
    fetch_finra_regsho_short_volume,
    fetch_sina_hk_quote,
    fetch_sina_us_daily_bars,
    fetch_sina_us_quote,
    fetch_tencent_hk_bars,
    normalize_finra_symbol,
)
from data_gateway.providers import cn_tencent_volume_multiplier, fetch_tencent_rt_quote
from data_gateway.symbols import resolve_symbol_identity
from data_gateway.transport import (
    HttpRequestSpec,
    HttpResponseData,
    RateLimitExceededError,
    UpstreamBlockedError,
    UpstreamTransportError,
    execute_request,
    request_tencent_kline,
    reset_transport_state,
)
from storage.edge_snapshot import _strip_private_fields, build_public_workbench_bootstrap


def _resp(body: Any, status: int = 200, url: str = "https://example.test", encoding: str = "utf-8") -> HttpResponseData:
    if isinstance(body, bytes):
        raw = body
    elif isinstance(body, str):
        raw = body.encode(encoding)
    else:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    return HttpResponseData(status_code=status, content=raw, headers={}, url=url)


def _build_synthetic_tdx_zip(ymd: str, counts: Dict[str, int]) -> bytes:
    yy_mm_dd = ymd[2:]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for mkt, n in counts.items():
            cod_buf = bytearray()
            md1_buf = bytearray(n * 512)
            base_code = {"sh": 600000, "sz": 1, "bj": 920000}[mkt]
            for idx in range(n):
                code = f"{base_code + idx:06d}"
                rec = bytearray(150)
                rec[0:6] = code.encode("ascii")
                struct.pack_into("<H", rec, 32, idx)
                name_b = f"测试{idx}".encode("gbk")[:30]
                rec[40 : 40 + len(name_b)] = name_b
                cod_buf.extend(rec)

                off = idx * 512
                struct.pack_into("<d", md1_buf, off + 4, 10.0)
                struct.pack_into("<4d", md1_buf, off + 12, 10.1, 10.5, 9.9, 10.4)
                struct.pack_into("<Q", md1_buf, off + 56, 123456)
                struct.pack_into("<d", md1_buf, off + 72, 1283942.4)
            zf.writestr(f"{mkt}{yy_mm_dd}.cod", bytes(cod_buf))
            zf.writestr(f"{mkt}{yy_mm_dd}.md1", bytes(md1_buf))
    return buf.getvalue()


class _FakeReqResp:
    def __init__(self, text: str, status_code: int = 200) -> None:
        self.status_code = status_code
        self.content = text.encode("gb18030")
        self.text = text


def test_tencent_volume_multiplier_star_market_fix() -> None:
    ident_star = resolve_symbol_identity("688981.SH")
    ident_star_etf = resolve_symbol_identity("588000.SH")
    ident_main = resolve_symbol_identity("600519.SH")
    ident_us = resolve_symbol_identity("AAPL")

    assert cn_tencent_volume_multiplier(ident_star, "sh688981") == 1.0
    assert cn_tencent_volume_multiplier({"market": "a_share", "tencent": "sh689009"}, "sh689009") == 1.0
    assert cn_tencent_volume_multiplier(ident_star_etf, "sh588000") == 100.0
    assert cn_tencent_volume_multiplier(ident_main, "sh600519") == 100.0
    assert cn_tencent_volume_multiplier(ident_us, "usAAPL") == 1.0


def test_tencent_rt_quote_pb_amount_turnover_and_zombie_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    # 1. US quote: parts[46] is English name, parts[51] is PB, parts[48/49] is 52w high/low
    us_parts = [""] * 60
    us_parts[1] = "Apple"
    us_parts[3] = "210.50"
    us_parts[4] = "208.00"
    us_parts[5] = "209.00"
    us_parts[6] = "50000000"
    us_parts[30] = "2026-12-05 16:00:00"
    us_parts[33] = "212.00"
    us_parts[34] = "207.50"
    us_parts[39] = "32.5"
    us_parts[45] = "32000"
    us_parts[46] = "Apple Inc."
    us_parts[48] = "240.00"
    us_parts[49] = "165.00"
    us_parts[51] = "48.2"

    monkeypatch.setattr(
        "data_gateway.providers.requests.get",
        lambda *a, **kw: _FakeReqResp('v_usAAPL="' + "~".join(us_parts) + '";'),
    )
    us_q = fetch_tencent_rt_quote(resolve_symbol_identity("AAPL"))
    assert us_q["pb_ratio"] == 48.2
    assert us_q["fifty_two_week_high"] == 240.0
    assert us_q["fifty_two_week_low"] == 165.0

    # 2. HK quote: parts[46] is English name, parts[58] is PB, parts[37] is amount HKD
    hk_parts = [""] * 62
    hk_parts[1] = "腾讯控股"
    hk_parts[3] = "410.0"
    hk_parts[4] = "405.0"
    hk_parts[5] = "406.0"
    hk_parts[6] = "12000000"
    hk_parts[30] = "2026/12/05 16:00:00"
    hk_parts[33] = "412.0"
    hk_parts[34] = "404.0"
    hk_parts[37] = "4920000000"
    hk_parts[46] = "TENCENT"
    hk_parts[48] = "480.0"
    hk_parts[49] = "290.0"
    hk_parts[58] = "4.15"
    monkeypatch.setattr(
        "data_gateway.providers.requests.get",
        lambda *a, **kw: _FakeReqResp('v_hk00700="' + "~".join(hk_parts) + '";'),
    )
    hk_q = fetch_tencent_rt_quote(resolve_symbol_identity("0700.HK"))
    assert hk_q["pb_ratio"] == 4.15
    assert hk_q["amount"] == 4920000000.0

    # 3. A-share STAR Market 688981: volume in shares (x1), amount = parts[37]*10000, turnover_rate = parts[38]
    cn_parts = [""] * 50
    cn_parts[1] = "中芯国际"
    cn_parts[3] = "95.00"
    cn_parts[4] = "93.00"
    cn_parts[5] = "93.50"
    cn_parts[6] = "25000000"
    cn_parts[30] = "20261205150000"
    cn_parts[33] = "96.00"
    cn_parts[34] = "92.80"
    cn_parts[37] = "237500"
    cn_parts[38] = "3.45"
    cn_parts[46] = "4.8"
    monkeypatch.setattr(
        "data_gateway.providers.requests.get",
        lambda *a, **kw: _FakeReqResp('v_sh688981="' + "~".join(cn_parts) + '";'),
    )
    cn_q = fetch_tencent_rt_quote(resolve_symbol_identity("688981.SH"))
    assert cn_q["volume"] == 25000000.0
    assert cn_q["amount"] == 2375000000.0
    assert cn_q["turnover_rate"] == 3.45
    assert cn_q["pb_ratio"] == 4.8

    # 4. Zombie suspended A-share quote -> STALE
    cn_parts[3] = "93.00"
    cn_parts[4] = "93.00"
    cn_parts[6] = "0"
    cn_parts[37] = "0"
    monkeypatch.setattr(
        "data_gateway.providers.requests.get",
        lambda *a, **kw: _FakeReqResp('v_sh688981="' + "~".join(cn_parts) + '";'),
    )
    zombie_q = fetch_tencent_rt_quote(resolve_symbol_identity("688981.SH"))
    assert zombie_q["quality_status"] == "STALE"


def test_transport_guards_policy_eastmoney_bls_and_tencent_failover(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_transport_state()

    # Production environment denies unverified research capability fail-closed
    with pytest.raises(SourceAccessDenied):
        execute_request(
            HttpRequestSpec(
                method="GET",
                url="https://hq.sinajs.cn/list=gb_aapl",
                source_id="global_stock_data",
                capability="us_quote",
            ),
            executor=lambda s: _resp("ok"),
            environment="production",
        )

    # Eastmoney 403 -> immediate UpstreamBlockedError with 0 retries
    em_calls = 0

    def _em_403(spec: HttpRequestSpec) -> HttpResponseData:
        nonlocal em_calls
        em_calls += 1
        return _resp("blocked", status=403, url=spec.url)

    with pytest.raises(UpstreamBlockedError):
        execute_request(
            HttpRequestSpec(
                method="GET",
                url="https://push2.eastmoney.com/api/qt/stock/get",
                source_id="global_stock_data",
                capability="us_hk_fundamentals",
            ),
            executor=_em_403,
            environment="research",
            sleep_fn=lambda _: None,
        )
    assert em_calls == 1

    # BLS requires email User-Agent
    monkeypatch.delenv("SEC_EDGAR_USER_AGENT", raising=False)
    monkeypatch.setattr("data_gateway.transport.settings.SEC_EDGAR_USER_AGENT", "")
    with pytest.raises(UpstreamTransportError):
        execute_request(
            HttpRequestSpec(
                method="POST",
                url="https://api.bls.gov/publicAPI/v1/timeseries/data/",
                json_body={"seriesid": ["CUUR0000SA0"]},
                source_id="global_stock_data",
                capability="us_macro",
            ),
            executor=lambda s: _resp({"status": "REQUEST_SUCCEEDED"}),
            environment="research",
            sleep_fn=lambda _: None,
        )

    # BLS 1h cache hit + 25/day hard cap
    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "QuantPilotResearch/1.0 (ops@example.com)")
    bls_live_calls = 0

    def _bls_ok(spec: HttpRequestSpec) -> HttpResponseData:
        nonlocal bls_live_calls
        bls_live_calls += 1
        assert "ops@example.com" in spec.headers.get("User-Agent", "")
        return _resp({"status": "REQUEST_SUCCEEDED", "Results": {"series": []}})

    spec0 = HttpRequestSpec(
        method="POST",
        url="https://api.bls.gov/publicAPI/v1/timeseries/data/",
        json_body={"seriesid": ["S0"]},
        source_id="global_stock_data",
        capability="us_macro",
    )
    execute_request(spec0, executor=_bls_ok, environment="research", sleep_fn=lambda _: None, clock_fn=lambda: 100.0, utc_date_fn=lambda: "2026-12-06")
    execute_request(spec0, executor=_bls_ok, environment="research", sleep_fn=lambda _: None, clock_fn=lambda: 200.0, utc_date_fn=lambda: "2026-12-06")
    assert bls_live_calls == 1

    for i in range(1, 25):
        s_i = HttpRequestSpec(
            method="POST",
            url="https://api.bls.gov/publicAPI/v1/timeseries/data/",
            json_body={"seriesid": [f"S{i}"]},
            source_id="global_stock_data",
            capability="us_macro",
        )
        execute_request(s_i, executor=_bls_ok, environment="research", sleep_fn=lambda _: None, clock_fn=lambda: 200.0 + i, utc_date_fn=lambda: "2026-12-06")
    assert bls_live_calls == 25

    with pytest.raises(RateLimitExceededError):
        execute_request(
            HttpRequestSpec(
                method="POST",
                url="https://api.bls.gov/publicAPI/v1/timeseries/data/",
                json_body={"seriesid": ["S25"]},
                source_id="global_stock_data",
                capability="us_macro",
            ),
            executor=_bls_ok,
            environment="research",
            sleep_fn=lambda _: None,
            clock_fn=lambda: 300.0,
            utc_date_fn=lambda: "2026-12-06",
        )

    # Tencent 3-host failover puts failing host on cooldown
    seen_hosts: List[str] = []

    def _tc_failover(spec: HttpRequestSpec) -> HttpResponseData:
        seen_hosts.append(spec.url)
        if "web.ifzq.gtimg.cn" in spec.url:
            return _resp("err", status=503, url=spec.url)
        return _resp({"data": {}}, status=200, url=spec.url)

    r1 = request_tencent_kline(
        "/appstock/app/fqkline/get",
        {"param": "sh600519,day,,,5,qfq"},
        source_id="a_stock_data",
        capability="a_bars",
        executor=_tc_failover,
        environment="research",
        clock_fn=lambda: 1000.0,
    )
    assert r1.status_code == 200
    assert any("proxy.finance.qq.com" in u for u in seen_hosts)


def test_global_sources_all_first_batch_parsers(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_transport_state()
    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "QuantPilotResearch/1.0 (ops@example.com)")

    # Sina US quote
    us_fields = ["Apple", "210.5", "1.2", "2026-12-05 16:00:00", "2.5", "209.0", "212.0", "208.5", "240.0", "165.0", "51000000", "0", "3200000000000", "6.5", "32.4"] + ["0"] * 11 + ["208.0"] + ["0"] * 9
    us_q = fetch_sina_us_quote(
        resolve_symbol_identity("AAPL"),
        executor=lambda s: _resp(f'var hq_str_gb_aapl="{",".join(us_fields)}";'),
        environment="research",
    )
    assert us_q["price"] == 210.5
    assert us_q["fifty_two_week_high"] == 240.0

    # Sina HK quote
    hk_fields = ["TENCENT", "腾讯控股", "406.0", "405.0", "412.0", "404.0", "410.0", "5.0", "1.23", "409.8", "410.0", "4920000000", "12000000", "20.5", "1.0", "480.0", "290.0", "2026/12/05", "16:00"] + ["0"] * 6
    hk_q = fetch_sina_hk_quote(
        resolve_symbol_identity("0700.HK"),
        executor=lambda s: _resp(f'var hq_str_rt_hk00700="{",".join(hk_fields)}";'),
        environment="research",
    )
    assert hk_q["amount"] == 4920000000.0
    assert hk_q["volume"] == 12000000.0

    # Eastmoney push2 US/HK quote with f59 precision scaling
    em_q = fetch_eastmoney_us_hk_quote(
        resolve_symbol_identity("0700.HK"),
        executor=lambda s: _resp(
            {"data": {"f43": 410500, "f44": 412000, "f45": 404000, "f46": 406000, "f47": 12000000, "f48": 4920000000.0, "f55": 1.35, "f58": "腾讯控股", "f59": 3, "f60": 405000, "f170": 136}}
        ),
        environment="research",
    )
    assert em_q["price"] == 410.5
    assert em_q["amount"] == 4920000000.0
    assert em_q["turnover_rate"] == 1.35

    # Sina US daily JSONP bars
    us_bars = fetch_sina_us_daily_bars(
        resolve_symbol_identity("AAPL"),
        count=30,
        executor=lambda s: _resp('/*comment*/var=([{"d":"2026-12-03","o":"206","h":"209","l":"205","c":"208","v":"40000000"},{"d":"2026-12-04","o":"208","h":"211","l":"207","c":"210","v":"45000000"}]);'),
        environment="research",
    )
    assert len(us_bars.bars) == 2
    assert us_bars.source == "sina_us_daily"

    # Tencent HK qfq bars
    hk_bars = fetch_tencent_hk_bars(
        resolve_symbol_identity("0700.HK"),
        interval="1d",
        executor=lambda s: _resp({"data": {"hk00700": {"qfqday": [["2026-12-03", "400", "405", "407", "399", "10000000"], ["2026-12-04", "406", "410", "412", "404", "12000000"]]}}}),
        environment="research",
    )
    assert len(hk_bars.bars) == 2
    assert hk_bars.adjustment_mode == "qfq"

    # Eastmoney GMAININDICATOR fundamentals
    em_f = fetch_eastmoney_us_hk_fundamentals(
        resolve_symbol_identity("AAPL"),
        executor=lambda s: _resp(
            {"result": {"data": [{"SECURITY_NAME_ABBR": "苹果", "ROE_AVG": 145.0, "GROSS_PROFIT_RATIO": 46.2, "REPORT_DATE": "2026-09-30 00:00:00", "NOTICE_DATE": "2026-11-01 00:00:00", "OPERATE_INCOME": 391000000000}]}}
        ),
        environment="research",
    )
    assert em_f["gross_margin"] == 0.462
    assert em_f["disclosed_at_utc"] == "2026-11-01T00:00:00Z"

    # CBOE VIX term structure (contango)
    csv_map = {
        "VIX9D": "DATE,OPEN,HIGH,LOW,CLOSE\n12/05/2026,12,13,11,12.5\n",
        "VIX": "DATE,OPEN,HIGH,LOW,CLOSE\n12/05/2026,14,15,13,14.5\n",
        "VIX3M": "DATE,OPEN,HIGH,LOW,CLOSE\n12/05/2026,17,18,16,17.2\n",
        "VIX6M": "DATE,OPEN,HIGH,LOW,CLOSE\n12/05/2026,18,19,17,18.5\n",
        "VIX1Y": "DATE,OPEN,HIGH,LOW,CLOSE\n12/05/2026,19,20,18,19.4\n",
    }
    vix_res = fetch_cboe_vix_term_structure(
        executor=lambda s: _resp(next(v for k, v in csv_map.items() if f"/{k}_History.csv" in s.url)),
        environment="research",
    )
    assert vix_res["available"] is True
    assert vix_res["structure"] == "contango"
    assert vix_res["vix3m_minus_vix"] == 2.7

    # CBOE delayed options chain
    exp, spot, calls, puts = fetch_cboe_delayed_options_chain(
        "AAPL",
        executor=lambda s: _resp(
            {
                "data": {
                    "current_price": 210.0,
                    "options": [
                        {"option": "AAPL261218C00210000", "volume": 1200, "open_interest": 3000, "last_trade_price": 4.2, "bid": 4.1, "ask": 4.3, "iv": 0.25, "delta": 0.52},
                        {"option": "AAPL261218P00210000", "volume": 900, "open_interest": 2500, "last_trade_price": 3.8, "bid": 3.7, "ask": 3.9, "iv": 0.26, "delta": -0.48},
                    ],
                }
            }
        ),
        environment="research",
    )
    assert exp == "2026-12-18"
    assert spot == 210.0
    assert len(calls) == 1 and calls[0]["delta"] == 0.52
    assert len(puts) == 1 and puts[0]["strike"] == 210.0

    # FINRA Reg SHO BRK.B -> BRKB
    assert normalize_finra_symbol("BRK.B") == "BRKB"
    finra = fetch_finra_regsho_short_volume(
        "BRK.B",
        trade_date=date(2026, 12, 4),
        executor=lambda s: _resp("Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n20261204|BRKB|450000|1000|1000000|B,Q,N\n"),
        environment="research",
    )
    assert finra["available"] is True
    assert finra["short_ratio"] == 0.45

    # BLS 23-indicator batch + citation + ICS calendar
    assert len(BLS_CORE_SERIES) == 23
    bls_data = fetch_bls_us_macro_latest(
        executor=lambda s: _resp(
            {
                "status": "REQUEST_SUCCEEDED",
                "Results": {
                    "series": [
                        {"seriesID": "CUUR0000SA0", "data": [{"year": "2026", "period": "M11", "value": "315.5"}, {"year": "2026", "period": "M10", "value": "314.8"}]}
                    ]
                },
            }
        ),
        environment="research",
    )
    assert bls_data["available"] is True
    assert bls_data["citation"] == BLS_CITATION_DISCLAIMER
    assert bls_data["indicators"]["cpi_all_urban"]["value"] == 315.5

    ics_sample = (
        "BEGIN:VCALENDAR\r\n"
        "BEGIN:VEVENT\r\n"
        "SUMMARY:Consumer Price Index\r\n"
        "DTSTART;TZID=US-Eastern:20261210T083000\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )
    cal = fetch_bls_release_calendar(executor=lambda s: _resp(ics_sample), environment="research")
    assert len(cal) == 1
    assert cal[0]["event_code"] == "CPI"
    assert cal[0]["scheduled_utc"].startswith("2026-12-10T13:30:00")


def test_cn_sources_first_batch_parsers_and_edge_cases(tmp_path: Path) -> None:
    reset_transport_state()

    # 1. Sina stock & v3.10.4 ETF s/u adjust factors + fail-closed coverage gap
    etf_js = '/* header */{"data":{"2024-01-01":{"s":"2.0","u":"0.10"}}}/* trailing base64 */'
    etf_fac = fetch_sina_adjust_factors("510300.SH", kind="qfq", executor=lambda s: _resp(etf_js), environment="research")
    adj_qfq = apply_sina_adjust_factors(
        [{"date": "2024-06-01", "open": 4.0, "high": 4.2, "low": 3.8, "close": 4.0, "volume": 1000}],
        etf_fac,
        kind="qfq",
    )
    assert adj_qfq[0]["close"] == 1.9  # 4.0 / 2.0 - 0.10
    adj_hfq = apply_sina_adjust_factors(
        [{"date": "2024-06-01", "open": 4.0, "high": 4.2, "low": 3.8, "close": 4.0, "volume": 1000}],
        etf_fac,
        kind="hfq",
    )
    assert adj_hfq[0]["close"] == 8.2  # (4.0 + 0.10) * 2.0
    with pytest.raises(ValueError):
        apply_sina_adjust_factors(
            [{"date": "2023-01-01", "open": 4.0, "high": 4.2, "low": 3.8, "close": 4.0, "volume": 1000}],
            etf_fac,
            kind="qfq",
        )

    # 2. Tencent CN kline rejects BSE minute bars & auto-falls back on negative qfq
    with pytest.raises(ValueError):
        fetch_cn_tencent_kline(
            {"canonical": "920001.BJ", "market": "a_share", "timezone": "Asia/Shanghai", "tencent": "bj920001"},
            interval="5m",
            executor=lambda s: _resp({}),
            environment="research",
        )

    def _neg_qfq_exec(spec: HttpRequestSpec) -> HttpResponseData:
        if "qfq.js" in spec.url:
            return _resp('{"data":{"2020-01-01":"2.0"}}')
        param = str((spec.params or {}).get("param") or "")
        if param.endswith(",qfq"):
            return _resp({"data": {"sh600519": {"qfqday": [["2026-12-03", "-5.0", "-4.0", "-3.0", "-6.0", "100"]]}}})
        return _resp({"data": {"sh600519": {"day": [["2026-12-03", "1500.0", "1520.0", "1530.0", "1490.0", "100", {}, "0", "15100"]]}}})

    res_cn = fetch_cn_tencent_kline(
        resolve_symbol_identity("600519.SH"),
        interval="1d",
        adjust="qfq",
        executor=_neg_qfq_exec,
        environment="research",
    )
    assert res_cn.bars[0]["close"] == 760.0
    assert res_cn.bars[0]["volume"] == 10000.0

    # 3. TDX daily zip: truncation guard rejects small zip; valid zip caches once & parses SH/SZ/BJ
    small_zip = _build_synthetic_tdx_zip("20261204", {"sh": 10, "sz": 10, "bj": 5})
    with pytest.raises(UpstreamTransportError):
        fetch_tdx_daily_archive(
            "20261204",
            cache_dir=tmp_path / "tdx_fail",
            executor=lambda s: _resp(small_zip),
            environment="research",
        )

    valid_zip = _build_synthetic_tdx_zip("20261204", {"sh": 5, "sz": 4, "bj": 3})
    tdx_hits = 0

    def _tdx_exec(spec: HttpRequestSpec) -> HttpResponseData:
        nonlocal tdx_hits
        tdx_hits += 1
        return _resp(valid_zip)

    tdx_rows_1 = fetch_tdx_daily_archive(
        "20261204",
        cache_dir=tmp_path / "tdx_ok",
        min_priced={"sh": 5, "sz": 4, "bj": 3},
        executor=_tdx_exec,
        environment="research",
    )
    tdx_rows_2 = fetch_tdx_daily_archive(
        "20261204",
        cache_dir=tmp_path / "tdx_ok",
        min_priced={"sh": 5, "sz": 4, "bj": 3},
        executor=_tdx_exec,
        environment="research",
    )
    assert tdx_hits == 1
    assert tdx_rows_1["bj920000"]["amount"] == 1283942.4
    assert tdx_rows_2["sh600000"]["volume"] == 123456.0

    # 4. Tencent getMingxiV2 v3.10.5 whole-second >=5-row junction splice & turnover reconciliation
    overlap = [
        {"seq": f"10{i}", "time": "10:00:00", "price": 10.0, "vol_lots": 10.0, "amount": 10000.0, "side": "B"}
        for i in range(5)
    ]
    page1 = [{"seq": "99", "time": "09:59:58", "price": 10.0, "vol_lots": 5.0, "amount": 5000.0, "side": "S"}] + overlap
    page2 = list(overlap) + [{"seq": "105", "time": "10:00:03", "price": 10.1, "vol_lots": 10.0, "amount": 10100.0, "side": "B"}]
    spliced, clean = splice_mingxi_pages([page1, page2])
    assert clean is True
    assert len(spliced) == 7

    qt_parts = [""] * 40
    qt_parts[35] = "10.00/20/20000"

    def _mingxi_exec(spec: HttpRequestSpec) -> HttpResponseData:
        if "qt.gtimg.cn" in spec.url:
            return _resp('v_sh600519="' + "~".join(qt_parts) + '";')
        return _resp(
            {
                "data": {
                    "data": [
                        "2/10:00:03/10.00/0.00/10/10000/B",
                        "1/10:00:00/10.00/0.00/10/10000/S",
                    ]
                }
            }
        )

    tick_res = fetch_tencent_mingxi_ticks("600519.SH", executor=_mingxi_exec, environment="research")
    assert tick_res["reconciled"] is True
    assert tick_res["buy_vol"] == 1000.0
    assert tick_res["sell_vol"] == 1000.0

    # 5. SZSE calendar, Sina CN financials, CNINFO, CLS md5(sha1), WallstreetCN importance=0
    szse = fetch_szse_trading_calendar(
        "2026-12",
        executor=lambda s: _resp({"data": [{"jyrq": "2026-12-04", "jybz": "1"}, {"jyrq": "2026-12-05", "jybz": "0"}]}),
        environment="research",
    )
    assert szse[0]["is_open"] is True and szse[1]["is_open"] is False

    sina_fin = fetch_sina_cn_financials(
        resolve_symbol_identity("600519.SH"),
        executor=lambda s: _resp('{"roe": 0.31, "gross_margin": 0.91}'),
        environment="research",
    )
    assert sina_fin["roe"] == 0.31

    cninfo = fetch_cninfo_announcements(
        "600519.SH",
        executor=lambda s: _resp({"announcements": [{"announcementId": "123", "announcementTitle": "年度报告", "adjunctUrl": "finalpage/2026/123.PDF", "announcementTime": 1764900000000}]}),
        environment="research",
    )
    assert len(cninfo) == 1 and cninfo[0]["source_id"] == "cninfo"

    sig = compute_cls_sign({"app": "CailianpressWeb", "os": "web", "rn": "20", "sv": "8.4.6"})
    assert len(sig) == 32
    cls_items = fetch_cls_telegraph(
        executor=lambda s: _resp({"data": {"roll_data": [{"id": 99, "title": "央行流动性投放", "content": "内容", "ctime": 1764900000}]}}),
        environment="research",
    )
    assert len(cls_items) == 1 and cls_items[0]["source"] == "cls_telegraph"

    wscn_lives = fetch_wallstreetcn_lives(
        executor=lambda s: _resp({"data": {"items": [{"title": "快讯", "content_text": "正文", "display_time": 1764900000, "uri": "https://wallstreetcn.com/l/1"}]}}),
        environment="research",
    )
    assert len(wscn_lives) == 1

    wscn_macro = fetch_wallstreetcn_macro_calendar(
        executor=lambda s: _resp({"data": {"items": [{"title": "中国进出口", "importance": 0, "public_date": 1764900000, "country": "CN"}]}}),
        environment="research",
    )
    assert len(wscn_macro) == 1
    assert wscn_macro[0]["importance"] == 0
    assert wscn_macro[0]["impact"] == "LOW"


def test_edge_snapshot_sanitization_and_new_read_only_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    dirty = {
        "market_regime": "RISK_ON",
        "holdings": [{"symbol": "NVDA", "qty": 100}],
        "nested": {"watchlist": ["AAPL"], "api_key": "secret", "local_path": "/var/lib/quantpilot/private", "safe_metric": 12.3},
    }
    cleaned = _strip_private_fields(dirty)
    assert "holdings" not in cleaned
    assert cleaned["nested"] == {"safe_metric": 12.3}

    from main import app

    client = TestClient(app)
    monkeypatch.setattr(
        "data_gateway.global_sources.fetch_cboe_vix_term_structure",
        lambda: {"available": True, "structure": "contango", "vix": 14.5, "vix3m": 17.2, "source": "cboe_cdn"},
    )
    monkeypatch.setattr(
        "data_gateway.global_sources.fetch_bls_us_macro_latest",
        lambda: {"available": True, "series_count": 1, "indicators": {"cpi_all_urban": {"value": 315.5}}, "retrieved_at": datetime.now(timezone.utc).isoformat(), "citation": BLS_CITATION_DISCLAIMER, "source": "bls_public_api_v1"},
    )
    monkeypatch.setattr(
        "data_gateway.global_sources.fetch_finra_regsho_short_volume",
        lambda sym: {"symbol": sym, "available": True, "short_ratio": 0.44, "source": "finra_regsho"},
    )

    r_vix = client.get("/api/market/vix-term-structure")
    assert r_vix.status_code == 200
    assert r_vix.json()["structure"] == "contango"

    r_bls = client.get("/api/market/macro/bls")
    assert r_bls.status_code == 200
    assert r_bls.json()["citation"] == BLS_CITATION_DISCLAIMER

    r_short = client.get("/api/market/short-volume/AAPL")
    assert r_short.status_code == 200
    assert r_short.json()["short_ratio"] == 0.44

    r_short_cn = client.get("/api/market/short-volume/600519.SH")
    assert r_short_cn.status_code == 200
    assert r_short_cn.json()["available"] is False

    monkeypatch.setattr(
        "intelligence.workbench_service.get_workbench_pulse",
        lambda refresh=False, public_only=True: {"market_overview": {"market_regime": "NEUTRAL"}, "holdings": ["PRIVATE"]},
    )
    from data_gateway.gateway import gateway as gw

    monkeypatch.setattr(gw, "get_market_overview", lambda: {"market_regime": "NEUTRAL"})
    monkeypatch.setattr(
        "storage.edge_snapshot._safe_public_autopilot_status",
        lambda: {"status": "OK", "orders": ["PRIVATE"]},
    )
    monkeypatch.setattr(
        "storage.edge_snapshot._safe_public_daily_brief_summary",
        lambda: {"available": True, "date": "2026-12-06"},
    )
    monkeypatch.setattr(
        "storage.edge_snapshot._safe_public_formal_signals",
        lambda limit=20: {"items": [], "count": 0},
    )
    boot = build_public_workbench_bootstrap(refresh=False)
    assert "holdings" not in boot["workbench_pulse"]
    assert boot["source_mode"] == "LIVE_AGGREGATED"
