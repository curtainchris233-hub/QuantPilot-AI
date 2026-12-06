"""Offline unit & API tests for Phase 2 Dual Stock Data Toolkits Expansion (M6-M9)."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from data_gateway.cn_phase2_sources import (
    fetch_cn_convertible_bonds,
    fetch_cn_daily_dragon_tiger,
    fetch_cn_futures_kline,
    fetch_cn_futures_realtime,
    fetch_cn_investor_qa,
    fetch_cn_limit_up_sentiment,
    fetch_cn_symbol_dragon_tiger,
    fetch_cninfo_irm_qa,
    fetch_ftse_a50_futures,
    fetch_sge_gold_spot,
    fetch_sse_e_interaction_qa,
    parse_sse_relative_time,
    reset_cn_phase2_caches,
)
from data_gateway.global_phase2_sources import (
    BIS_CITATION,
    ECB_CITATION,
    EIA_INVENTORY_CITATION,
    TPEX_ATTRIBUTION,
    TWSE_ATTRIBUTION,
    fetch_bis_policy_rates,
    fetch_ecb_rates_and_fx,
    fetch_eia_energy_spot_prices,
    fetch_eia_weekly_inventories,
    fetch_sec_13f_holdings,
    fetch_sec_form4_insider_trades,
    fetch_tw_stock_overview,
    reset_global_phase2_caches,
)
from data_gateway.transport import (
    HttpRequestSpec,
    HttpResponseData,
    UpstreamTransportError,
    reset_transport_state,
)


def _resp(body: Any, status: int = 200, url: str = "https://example.test", encoding: str = "utf-8") -> HttpResponseData:
    if isinstance(body, bytes):
        raw = body
    elif isinstance(body, str):
        raw = body.encode(encoding)
    else:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
    return HttpResponseData(status_code=status, content=raw, headers={}, url=url)


def test_cn_phase2_limit_pools_dragon_tiger_and_convertible_bonds(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_transport_state()
    monkeypatch.setattr("data_gateway.transport._EASTMONEY_LAST_TS", 0.0)

    # 1. Limit-up 4 pools + sentiment thermometer
    def _limit_exec(spec: HttpRequestSpec) -> HttpResponseData:
        if "getTopicZTPool" in spec.url:
            return _resp(
                {
                    "data": {
                        "pool": [
                            {"c": "000001", "n": "甲股", "p": 12500, "zdp": 10.02, "amount": 5e8, "ltsz": 1e10, "hs": 5.2, "lbc": 3, "fbt": 92500, "lbt": 93015, "fund": 1.2e8, "zbc": 0, "hybk": "半导体", "zttj": {"days": 3, "ct": 3}},
                            {"c": "000002", "n": "乙股", "p": 8800, "zdp": 10.0, "amount": 2e8, "ltsz": 5e9, "hs": 3.1, "lbc": 1, "fbt": 101500, "lbt": 101500, "fund": 3e7, "zbc": 1, "hybk": "软件", "zttj": {"days": 1, "ct": 1}},
                        ]
                    }
                }
            )
        if "getTopicZBPool" in spec.url:
            return _resp(
                {
                    "data": {
                        "pool": [
                            {"c": "000003", "n": "丙股", "p": 15000, "ztp": 16500, "zdp": 4.2, "hs": 8.0, "fbt": 94500, "zbc": 2, "zf": 7.5, "zs": -0.4, "hybk": "通信", "zttj": {"days": 2, "ct": 1}}
                        ]
                    }
                }
            )
        if "getTopicDTPool" in spec.url:
            return _resp(
                {
                    "data": {
                        "pool": [
                            {"c": "000004", "n": "丁股", "p": 5000, "zdp": -10.0, "hs": 1.2, "pe": 25.0, "fund": 4e7, "lbt": 140000, "fba": 1e6, "days": 2, "oc": 0, "hybk": "地产"}
                        ]
                    }
                }
            )
        return _resp(
            {
                "data": {
                    "pool": [
                        {"c": "000001", "n": "甲股", "p": 12500, "zdp": 10.02, "hs": 5.2, "zf": 3.0, "zs": 0.5, "yfbt": 93000, "ylbc": 2, "hybk": "半导体"},
                        {"c": "000005", "n": "戊股", "p": 10200, "zdp": 2.1, "hs": 4.0, "zf": 4.0, "zs": 0.1, "yfbt": 100000, "ylbc": 1, "hybk": "消费"},
                    ]
                }
            }
        )

    monkeypatch.setattr("data_gateway.transport.time.sleep", lambda _: None)
    sent = fetch_cn_limit_up_sentiment("2026-12-04", include_pools=True, executor=_limit_exec, environment="research")
    assert sent["available"] is True
    assert sent["zt_count"] == 2
    assert sent["zb_count"] == 1
    assert sent["dt_count"] == 1
    assert sent["break_rate_pct"] == 33.3
    assert sent["promotion_rate_pct"] == 50.0
    assert sent["max_height"] == 3
    assert sent["ladder"] == {"1": 1, "3": 1}
    assert sent["pools"]["zt"][0]["price"] == 12.5
    assert sent["pools"]["zt"][0]["first_seal"] == "09:25:00"

    # 2. Dragon-tiger board: market-wide + per-stock seats + 0-record #45 UnboundLocalError guard
    mkt_dt = fetch_cn_daily_dragon_tiger(
        "2026-12-04",
        min_net_buy_wan=2000.0,
        executor=lambda s: _resp(
            {
                "result": {
                    "data": [
                        {"TRADE_DATE": "2026-12-04 00:00:00", "SECURITY_CODE": "002475", "SECURITY_NAME_ABBR": "立讯精密", "EXPLANATION": "涨幅偏离值达7%", "CLOSE_PRICE": 42.5, "CHANGE_RATE": 10.01, "BILLBOARD_NET_AMT": 55000000, "BILLBOARD_BUY_AMT": 90000000, "BILLBOARD_SELL_AMT": 35000000, "TURNOVERRATE": 6.4},
                        {"TRADE_DATE": "2026-12-04 00:00:00", "SECURITY_CODE": "000001", "SECURITY_NAME_ABBR": "平安银行", "EXPLANATION": "振幅偏离", "CLOSE_PRICE": 11.2, "CHANGE_RATE": 2.0, "BILLBOARD_NET_AMT": 10000000, "BILLBOARD_BUY_AMT": 20000000, "BILLBOARD_SELL_AMT": 10000000, "TURNOVERRATE": 1.2},
                    ]
                }
            }
        ),
        environment="research",
    )
    assert mkt_dt["total_records"] == 1
    assert mkt_dt["stocks"][0]["net_buy_wan"] == 5500.0

    # Zero-record large cap must not raise UnboundLocalError
    empty_dt = fetch_cn_symbol_dragon_tiger(
        "600519.SH",
        trade_date="2026-12-04",
        executor=lambda s: _resp({"result": None}),
        environment="research",
    )
    assert empty_dt["available"] is False
    assert empty_dt["institution"] == {"buy_wan": 0.0, "sell_wan": 0.0, "net_wan": 0.0}

    def _sym_dt_exec(spec: HttpRequestSpec) -> HttpResponseData:
        rn = (spec.params or {}).get("reportName", "")
        if rn == "RPT_DAILYBILLBOARD_DETAILSNEW":
            return _resp({"result": {"data": [{"TRADE_DATE": "2026-12-04 00:00:00", "EXPLANATION": "日涨幅偏离", "BILLBOARD_NET_AMT": 30000000, "TURNOVERRATE": 5.5}]}})
        if rn == "RPT_BILLBOARD_DAILYDETAILSBUY":
            return _resp({"result": {"data": [{"OPERATEDEPT_NAME": "机构专用", "OPERATEDEPT_CODE": "0", "BUY": 40000000, "SELL": 0, "NET": 40000000}]}})
        return _resp({"result": {"data": [{"OPERATEDEPT_NAME": "机构专用", "OPERATEDEPT_CODE": "0", "BUY": 0, "SELL": 15000000, "NET": -15000000}]}})

    sym_dt = fetch_cn_symbol_dragon_tiger("002475.SZ", trade_date="2026-12-04", executor=_sym_dt_exec, environment="research")
    assert sym_dt["available"] is True
    assert sym_dt["institution"] == {"buy_wan": 4000.0, "sell_wan": 1500.0, "net_wan": 2500.0}

    # 3. Convertible bonds status (listed, upcoming, STAS00 delisted) & duplicate guard
    cb_rows = [
        {"SECURITY_CODE": "113050", "SECURITY_NAME_ABBR": "南银转债", "TRADE_MARKET": "CNSESH", "LISTING_DATE": "2021-07-01 00:00:00", "DELIST_DATE": None, "CONVERT_STOCK_CODE": "601009", "SECURITY_SHORT_NAME": "南京银行", "RATING": "AAA", "ACTUAL_ISSUE_SCALE": 200.0, "CURRENT_BOND_PRICE": 122.5, "CONVERT_STOCK_PRICE": 10.5, "TRANSFER_PRICE": 9.0, "TRANSFER_VALUE": 116.67, "TRANSFER_PREMIUM_RATIO": 5.0},
        {"SECURITY_CODE": "123999", "SECURITY_NAME_ABBR": "新发转债", "TRADE_MARKET": "CNSESZ", "LISTING_DATE": "2026-12-20 00:00:00", "PUBLIC_START_DATE": "2026-12-01 00:00:00", "CONVERT_STOCK_CODE": "300750", "CURRENT_BOND_PRICE": None},
        {"SECURITY_CODE": "404005", "SECURITY_NAME_ABBR": "普利退债", "TRADE_MARKET": "STAS00", "LISTING_DATE": None, "DELIST_DATE": None, "CONVERT_STOCK_CODE": "300630"},
    ]
    active_cbs = fetch_cn_convertible_bonds(
        include_delisted=False,
        today_bjt="2026-12-06",
        executor=lambda s: _resp({"result": {"data": cb_rows}}),
        environment="research",
    )
    assert [c["status"] for c in active_cbs] == ["listed", "upcoming"]
    assert active_cbs[0]["premium_pct"] == 5.0
    assert active_cbs[1]["bond_price"] is None

    all_cbs = fetch_cn_convertible_bonds(
        include_delisted=True,
        today_bjt="2026-12-06",
        executor=lambda s: _resp({"result": {"data": cb_rows}}),
        environment="research",
    )
    assert any(c["code"] == "404005" and c["status"] == "delisted" for c in all_cbs)

    with pytest.raises(UpstreamTransportError):
        fetch_cn_convertible_bonds(
            executor=lambda s: _resp({"result": {"data": [cb_rows[0], cb_rows[0]]}}),
            environment="research",
        )


def test_cn_phase2_futures_gold_and_investor_qa() -> None:
    reset_transport_state()
    reset_cn_phase2_caches()

    # 1. Domestic futures realtime (CFFEX 50-field vs commodity 28-field, 0 -> None)
    cffex_fields = ["0"] * 50
    cffex_fields[0] = "3950.0"
    cffex_fields[1] = "3990.0"
    cffex_fields[2] = "3930.0"
    cffex_fields[3] = "3980.0"
    cffex_fields[4] = "85000"
    cffex_fields[6] = "120000"
    cffex_fields[9] = "4340.0"
    cffex_fields[10] = "3550.0"
    cffex_fields[13] = "3945.0"
    cffex_fields[14] = "3946.0"
    cffex_fields[16] = "3979.8"
    cffex_fields[26] = "3980.2"
    cffex_fields[36] = "2026-12-05"
    cffex_fields[37] = "15:00:00"
    cffex_fields[49] = "沪深300连续"

    comm_fields = ["0"] * 28
    comm_fields[0] = "螺纹钢连续"
    comm_fields[1] = "150000"
    comm_fields[2] = "3400"
    comm_fields[3] = "3450"
    comm_fields[4] = "3390"
    comm_fields[6] = "3440"
    comm_fields[7] = "3441"
    comm_fields[8] = "3440"
    comm_fields[10] = "3410"
    comm_fields[13] = "1500000"
    comm_fields[14] = "900000"
    comm_fields[17] = "2026-12-05"

    hq_body = (
        f'var hq_str_nf_IF0="{",".join(cffex_fields)}";\n'
        f'var hq_str_nf_RB0="{",".join(comm_fields)}";\n'
    )
    fut_quotes = fetch_cn_futures_realtime(
        ["IF0", "RB0"],
        executor=lambda s: _resp(hq_body, encoding="gb18030"),
        environment="research",
    )
    assert len(fut_quotes) == 2
    assert fut_quotes[0]["exchange_group"] == "CFFEX" and fut_quotes[0]["last"] == 3980.0
    assert fut_quotes[1]["exchange_group"] == "COMMODITY" and fut_quotes[1]["last"] == 3440.0

    # Futures daily K-line JSONP (settle=0 -> None)
    kline_jsonp = '/*hdr*/var _M0=([{"d":"2026-12-04","o":"3100","h":"3120","l":"3090","c":"3115","v":"500000","p":"800000","s":"0"}]);'
    fut_bars = fetch_cn_futures_kline("M0", executor=lambda s: _resp(kline_jsonp), environment="research")
    assert len(fut_bars) == 1
    assert fut_bars[0]["close"] == 3115.0
    assert fut_bars[0]["settle"] is None

    # FTSE A50
    a50_fields = ["13250", "0", "13248", "13252", "13300", "13180", "16:30:00", "13200", "13210", "0", "0", "0", "2026-12-05", "富时中国A50"]
    a50 = fetch_ftse_a50_futures(
        executor=lambda s: _resp(f'var hq_str_hf_CHA50CFD="{",".join(a50_fields)}";', encoding="gb18030"),
        environment="research",
    )
    assert a50["last"] == 13250.0

    # SGE gold spot (skips all-zero holiday row)
    sge = fetch_sge_gold_spot(
        "Au99.99",
        executor=lambda s: _resp({"time": [["2026-12-03", "0", "0", "0", "0"], ["2026-12-04", "620.0", "625.0", "618.0", "626.0"]]}),
        environment="research",
    )
    assert sge["count"] == 1
    assert sge["latest"]["close"] == 625.0

    # 2. CNINFO IRM Q&A (verifies step-2 params passed in query string!)
    def _irm_exec(spec: HttpRequestSpec) -> HttpResponseData:
        if "queryKeyboardInfo" in spec.url:
            return _resp({"data": [{"secid": "gshk0002594"}]})
        assert spec.params and spec.params.get("orgId") == "gshk0002594"
        assert spec.data is None
        return _resp(
            {
                "rows": [
                    {"stockCode": "002594", "companyShortName": "比亚迪", "mainContent": "海外产能进展如何？", "attachedContent": "各海外工厂按计划推进。", "attachedAuthor": "董秘", "pubDate": 1764900000000}
                ]
            }
        )

    sz_qa = fetch_cninfo_irm_qa("002594.SZ", executor=_irm_exec, environment="research")
    assert len(sz_qa) == 1 and sz_qa[0]["platform"] == "cninfo_irm"

    # 3. SSE e-Interaction relative time parser + binary search uid + empty note check
    fixed_now = datetime(2026, 12, 6, 10, 30)
    assert parse_sse_relative_time("2026年10月21日 17:47", now_bjt=fixed_now) == "2026-10-21 17:47"
    assert parse_sse_relative_time("昨天 18:22", now_bjt=fixed_now) == "2026-12-05 18:22"
    assert parse_sse_relative_time("15分钟前", now_bjt=fixed_now) == "2026-12-06 10:15"

    def _sse_exec(spec: HttpRequestSpec) -> HttpResponseData:
        if "allcompany.do" in spec.url:
            return _resp({"content": '<a uid="88801"><img src="/company/600519.png"/></a>'})
        html_feed = (
            '<div class="m_feed_item" id="item-9001">'
            '<div class="m_feed_detail m_qa_detail">'
            '<div class="m_feed_txt"><a href="#">:贵州茅台(600519)</a>分红比例是否保持稳定？</div>'
            '<div class="m_feed_from"><span>2026年12月04日 14:20</span></div>'
            '</div>'
            '<div class="m_feed_detail m_qa">'
            '<div class="m_feed_txt">公司严格执行现金分红回报规划。</div>'
            '<div class="m_feed_from"><span>昨天 18:00</span></div>'
            '</div></div>'
        )
        return _resp(html_feed)

    sh_qa = fetch_sse_e_interaction_qa("600519.SH", now_bjt=fixed_now, executor=_sse_exec, environment="research")
    assert len(sh_qa) == 1
    assert sh_qa[0]["ask_time"] == "2026-12-04 14:20"
    assert sh_qa[0]["answer_time"] == "2026-12-05 18:00"

    bj_qa = fetch_cn_investor_qa("920001.BJ", executor=_sse_exec, environment="research")
    assert bj_qa["available"] is False and bj_qa["platform"] == "none"


def test_global_phase2_sec_tw_eia_bis_and_ecb(monkeypatch: pytest.MonkeyPatch) -> None:
    reset_transport_state()
    reset_global_phase2_caches()
    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "QuantPilotResearch/1.0 (ops@example.com)")
    monkeypatch.setattr("data_gateway.transport.time.sleep", lambda _: None)

    # 1. SEC Form 4 XML (strips xslF345X05 prefix, verifies issuerCik, reads aff10b5One)
    form4_xml = b"""<?xml version="1.0"?>
    <ownershipDocument>
      <issuer><issuerCik>0000320193</issuerCik><issuerName>Apple Inc.</issuerName></issuer>
      <reportingOwner>
        <reportingOwnerId><rptOwnerName>Tim Cook</rptOwnerName></reportingOwnerId>
        <reportingOwnerRelationship><isOfficer>1</isOfficer><officerTitle>CEO</officerTitle></reportingOwnerRelationship>
      </reportingOwner>
      <aff10b5One>1</aff10b5One>
      <nonDerivativeTable>
        <nonDerivativeTransaction>
          <securityTitle><value>Common Stock</value></securityTitle>
          <transactionDate><value>2026-11-20</value></transactionDate>
          <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
          <transactionAmounts>
            <transactionShares><value>10000</value></transactionShares>
            <transactionPricePerShare><value>225.50</value></transactionPricePerShare>
            <transactionAcquiredDisposedCode><value>D</value></transactionAcquiredDisposedCode>
          </transactionAmounts>
          <postTransactionAmounts><sharesOwnedFollowingTransaction><value>3000000</value></sharesOwnedFollowingTransaction></postTransactionAmounts>
          <ownershipNature><directOrIndirectOwnership><value>D</value></directOrIndirectOwnership></ownershipNature>
        </nonDerivativeTransaction>
      </nonDerivativeTable>
    </ownershipDocument>"""

    def _f4_exec(spec: HttpRequestSpec) -> HttpResponseData:
        if "company_tickers.json" in spec.url:
            return _resp({"0": {"cik_str": 320193, "ticker": "AAPL"}})
        if "submissions/CIK0000320193.json" in spec.url:
            return _resp(
                {
                    "name": "Apple Inc.",
                    "filings": {
                        "recent": {
                            "form": ["4"],
                            "filingDate": ["2026-11-22"],
                            "reportDate": ["2026-11-20"],
                            "accessionNumber": ["0000320193-26-000100"],
                            "primaryDocument": ["xslF345X05/form4.xml"],
                        }
                    },
                }
            )
        assert spec.url.endswith("/000032019326000100/form4.xml")
        return _resp(form4_xml)

    f4 = fetch_sec_form4_insider_trades("AAPL", days=90, today_utc=date(2026, 12, 6), executor=_f4_exec, environment="research")
    assert f4["available"] is True
    assert len(f4["trades"]) == 1
    assert f4["trades"][0]["filing_10b5_1"] is True
    assert f4["trades"][0]["code"] == "S"
    assert f4["summary"]["sell_value"] == 2255000.0

    # 2. SEC 13F-HR XML (pre-2023 filing applies x1000 multiplier & merges duplicate CUSIP)
    infotable_xml = b"""<?xml version="1.0"?>
    <informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">
      <infoTable>
        <nameOfIssuer>APPLE INC</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>037833100</cusip>
        <value>50000</value><shrsOrPrnAmt><sshPrnamt>300000</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>
      </infoTable>
      <infoTable>
        <nameOfIssuer>APPLE INC</nameOfIssuer><titleOfClass>COM</titleOfClass><cusip>037833100</cusip>
        <value>50000</value><shrsOrPrnAmt><sshPrnamt>300000</sshPrnamt><sshPrnamtType>SH</sshPrnamtType></shrsOrPrnAmt>
      </infoTable>
    </informationTable>"""
    primary_xml = b"<edgarSubmission><tableValueTotal>100000</tableValueTotal></edgarSubmission>"

    def _f13_exec(spec: HttpRequestSpec) -> HttpResponseData:
        if "submissions/CIK0001067983.json" in spec.url:
            return _resp(
                {
                    "name": "BERKSHIRE HATHAWAY INC",
                    "filings": {
                        "recent": {
                            "form": ["13F-HR"],
                            "filingDate": ["2022-11-14"],
                            "reportDate": ["2022-09-30"],
                            "accessionNumber": ["0000950123-22-012345"],
                            "primaryDocument": ["primary_doc.xml"],
                        }
                    },
                }
            )
        if spec.url.endswith("/index.json"):
            return _resp({"directory": {"item": [{"name": "primary_doc.xml"}, {"name": "form13fInfoTable.xml"}]}})
        if spec.url.endswith("/form13fInfoTable.xml"):
            return _resp(infotable_xml)
        return _resp(primary_xml)

    h13 = fetch_sec_13f_holdings("1067983", period="2022-09-30", executor=_f13_exec, environment="research")
    assert h13["positions"] == 1
    assert h13["total_value"] == 100000000.0
    assert h13["reported_total"] == 100000000.0
    assert h13["holdings"][0]["weight"] == 1.0

    # 3. TWSE/TPEx OpenAPI (ROC date conversion + close=None -> change=None)
    def _tw_exec(spec: HttpRequestSpec) -> HttpResponseData:
        if "STOCK_DAY_ALL" in spec.url:
            return _resp(
                [
                    {"Date": "1151204", "Code": "2330", "Name": "台積電", "OpeningPrice": "1050", "HighestPrice": "1065", "LowestPrice": "1045", "ClosingPrice": "1060", "Change": "15", "TradeVolume": "30000000", "TradeValue": "31800000000", "Transaction": "45000"},
                    {"Date": "1151204", "Code": "4581", "Name": "光隆精密", "ClosingPrice": "", "Change": "0.00", "TradeVolume": "300"},
                ]
            )
        if "BWIBBU_ALL" in spec.url:
            return _resp([{"Date": "1151204", "Code": "2330", "Name": "台積電", "PEratio": "25.4", "PBratio": "7.2", "DividendYield": "1.6"}])
        return _resp([{"Date": "1151204", "SecuritiesCompanyCode": "6488", "CompanyName": "環球晶", "Close": "420", "Change": "-5"}])

    tsmc = fetch_tw_stock_overview("2330.TW", executor=_tw_exec, environment="research")
    assert tsmc["available"] is True
    assert tsmc["date"] == "2026-12-04"
    assert tsmc["pe"] == 25.4
    assert tsmc["attribution"] == TWSE_ATTRIBUTION

    empty_px = fetch_tw_stock_overview("4581", executor=_tw_exec, environment="research")
    assert empty_px["close"] is None and empty_px["change"] is None

    tpex_stock = fetch_tw_stock_overview("6488.TWO", executor=_tw_exec, environment="research")
    assert tpex_stock["attribution"] == TPEX_ATTRIBUTION

    # 4. EIA weekly inventories (stops at 2nd STUB_1) + negative WTI spot price preservation
    wpsr_csv = (
        "STUB_1,11/28/26,11/21/26,Change,Pct,11/28/25,YrChg,YrPct\n"
        "Crude Oil,705.2,707.1,-1.9,-0.3,690.0,15.2,2.2\n"
        "STUB_1,ignore,next,table,a,b,c,d\n"
        "Demand,20000,19900,100,0.5,19800,200,1.0\n"
    )
    wngsr_json = {
        "current_week": "2026-11-28",
        "week_ago": "2026-11-21",
        "year_ago": "2025-11-28",
        "release_date": "2026-12-03T10:30:00",
        "series": [{"name": "Total Lower 48", "data": [["2026-11-28", 3510], ["2026-11-21", 3490]], "calculated": {"net_change": 20, "5yr-avg": 3440}}],
    }
    eia_inv = fetch_eia_weekly_inventories(
        executor=lambda s: _resp(wpsr_csv if "table1.csv" in s.url else wngsr_json),
        environment="research",
    )
    assert len(eia_inv["petroleum"]["rows"]) == 1
    assert eia_inv["natural_gas"]["rows"][0]["value"] == 3510
    assert eia_inv["citation"] == EIA_INVENTORY_CITATION

    wti_html = (
        "<tr><td class='B6'>2020 Apr-20 to Apr-24</td>"
        "<td class='B3'>-36.98</td><td class='B3'>8.91</td><td class='B3'>13.64</td>"
        "<td class='B3'>15.06</td><td class='B3'>15.99</td></tr>"
    )
    wti = fetch_eia_energy_spot_prices("WTI", executor=lambda s: _resp(wti_html), environment="research")
    assert wti["points"][0] == {"date": "2020-04-20", "price": -36.98}

    # 5. BIS policy rates + ECB rates & FX
    bis_csv = "REF_AREA,TIME_PERIOD,OBS_VALUE,TITLE,SOURCE_REF\nUS,2026-12-04,4.375,Central bank policy rates - United States - Daily,Fed\n"
    bis = fetch_bis_policy_rates(["US"], executor=lambda s: _resp(bis_csv), environment="research")
    assert bis["rates"][0]["rate"] == 4.375
    assert bis["citation"] == BIS_CITATION

    ecb_fx_csv = "KEY,TIME_PERIOD,OBS_VALUE\nEXR.D.USD.EUR.SP00.A,2026-12-04,1.065\n"
    ecb_rate_csv = "KEY,TIME_PERIOD,OBS_VALUE\nFM.B.U2.EUR.4F.KR.DFR.LEV,2026-12-04,2.75\n"
    ecb = fetch_ecb_rates_and_fx(
        currencies=["USD"],
        executor=lambda s: _resp(ecb_fx_csv if "/EXR/" in s.url else ecb_rate_csv),
        environment="research",
    )
    assert ecb["fx"][0]["rate_per_eur"] == 1.065
    assert ecb["key_rates"][0]["deposit_facility"] == 2.75
    assert ecb["citation"] == ECB_CITATION


def test_phase2_ten_market_endpoints_and_company_events_wiring(monkeypatch: pytest.MonkeyPatch) -> None:
    from main import app

    client = TestClient(app)

    monkeypatch.setattr("data_gateway.cn_phase2_sources.fetch_cn_limit_up_sentiment", lambda *a, **kw: {"available": True, "date": "2026-12-04", "zt_count": 45, "zb_count": 15, "dt_count": 2, "break_rate_pct": 25.0, "max_height": 5, "ladder": {"1": 30, "5": 1}})
    monkeypatch.setattr("data_gateway.cn_phase2_sources.fetch_cn_daily_dragon_tiger", lambda *a, **kw: {"available": True, "date": "2026-12-04", "total_records": 1, "stocks": [{"code": "002475", "net_buy_wan": 5000.0}]})
    monkeypatch.setattr("data_gateway.cn_phase2_sources.fetch_cn_convertible_bonds", lambda *a, **kw: [{"code": "113050", "status": "listed", "premium_pct": 5.0}])
    monkeypatch.setattr("data_gateway.cn_phase2_sources.fetch_cn_futures_realtime", lambda *a, **kw: [{"symbol": "IF0", "last": 3980.0}])
    monkeypatch.setattr("data_gateway.cn_phase2_sources.fetch_ftse_a50_futures", lambda *a, **kw: {"symbol": "CHA50", "last": 13250.0})
    monkeypatch.setattr("data_gateway.cn_phase2_sources.fetch_cn_investor_qa", lambda *a, **kw: {"available": True, "symbol": "002594.SZ", "platform": "cninfo_irm", "items": [{"question": "Q", "answer": "A"}]})
    monkeypatch.setattr("data_gateway.global_phase2_sources.fetch_sec_form4_insider_trades", lambda *a, **kw: {"available": True, "symbol": "AAPL", "trades": [{"code": "P", "filing_10b5_1": False}], "summary": {"buy_trades": 1}})
    monkeypatch.setattr("data_gateway.global_phase2_sources.fetch_sec_13f_holdings", lambda *a, **kw: {"available": True, "cik": "0001067983", "positions": 29, "holdings": [{"name": "APPLE INC", "weight": 0.22}]})
    monkeypatch.setattr("data_gateway.global_phase2_sources.fetch_tw_stock_overview", lambda *a, **kw: {"available": True, "code": "2330", "close": 1060.0, "attribution": TWSE_ATTRIBUTION})
    monkeypatch.setattr("data_gateway.global_phase2_sources.fetch_bis_policy_rates", lambda *a, **kw: {"available": True, "rates": [{"area": "US", "rate": 4.375}]})
    monkeypatch.setattr("data_gateway.global_phase2_sources.fetch_ecb_rates_and_fx", lambda *a, **kw: {"available": True, "fx": [{"currency": "USD", "rate_per_eur": 1.065}]})
    monkeypatch.setattr("data_gateway.global_phase2_sources.fetch_eia_weekly_inventories", lambda *a, **kw: {"available": True, "petroleum": {"rows": []}})

    assert client.get("/api/market/cn/limit-board").json()["zt_count"] == 45
    assert client.get("/api/market/cn/dragon-tiger").json()["total_records"] == 1
    assert client.get("/api/market/cn/convertible-bonds").json()["count"] == 1
    assert client.get("/api/market/cn/futures").json()["a50"]["last"] == 13250.0
    assert client.get("/api/market/cn/investor-qa/002594.SZ").json()["platform"] == "cninfo_irm"
    assert client.get("/api/market/sec/insider-trades/AAPL").json()["summary"]["buy_trades"] == 1
    assert client.get("/api/market/sec/holdings-13f/1067983").json()["positions"] == 29
    assert client.get("/api/market/tw/quote/2330").json()["close"] == 1060.0
    assert client.get("/api/market/macro/global-rates").json()["available"] is True
    assert client.get("/api/market/macro/eia-energy").json()["available"] is True
