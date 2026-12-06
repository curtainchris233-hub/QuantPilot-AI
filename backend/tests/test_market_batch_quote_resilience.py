from fastapi.testclient import TestClient

from main import app


def test_batch_quotes_keeps_contract_when_one_gateway_lookup_raises(monkeypatch):
    import api.market as market_api

    def _lookup(symbol: str):
        if symbol == "^IXIC":
            raise TimeoutError("Coalesced call timed out")
        return {
            "symbol": symbol,
            "canonical_symbol": symbol,
            "price": 123.45,
            "quality_status": "DELAYED",
            "source": "fixture",
        }

    monkeypatch.setattr(market_api.gateway, "get_quote", _lookup)
    response = TestClient(app).get("/api/market/quotes?symbols=%5EIXIC,NVDA")

    assert response.status_code == 200
    items = response.json()
    assert [item["canonical_symbol"] for item in items] == ["^IXIC", "NVDA"]
    assert items[0]["quality_status"] == "UNAVAILABLE"
    assert items[0]["source"] == "none"
    assert items[0]["price"] is None
    assert items[0]["change"] is None
    assert items[0]["volume"] is None
    assert items[0]["error"]
    assert items[1]["price"] == 123.45
