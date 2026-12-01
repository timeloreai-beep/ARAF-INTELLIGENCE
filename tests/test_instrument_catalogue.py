import asyncio

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.brokers.shoonya import ShoonyaAdapter
from backend.app.dependencies import current_subject
from backend.app.routers import terminal
from backend.app.services.catalogue import InstrumentCatalogue


def _catalogue_app():
    app = FastAPI()
    app.include_router(terminal.router)
    app.dependency_overrides[current_subject] = lambda: "catalogue-test-user"
    return app


def test_search_api_uses_complete_local_catalogue(monkeypatch):
    async def scrip_master(_adapter, exchange, *, refresh=False, cache=True):
        if exchange == "NSE":
            return [{
                "Exchange": "NSE", "Token": "100", "Symbol": "MRF",
                "TradingSymbol": "MRF", "CompanyName": "MRF Limited",
            }]
        if exchange == "BSE":
            return [{
                "Exchange": "BSE", "Token": "200", "Symbol": "SUZLON",
                "TradingSymbol": "SUZLON", "CompanyName": "Suzlon Energy",
            }]
        if exchange == "NFO":
            return [
                {
                    "Exchange": "NFO", "Token": str(index),
                    "Symbol": "MRF", "TradingSymbol": f"MRF26{index}CE",
                }
                for index in range(1200)
            ]
        return []

    async def binance():
        return [{"symbol": "BTCUSDT", "baseAsset": "BTC", "quoteAsset": "USDT"}]

    async def coindcx():
        return [{
            "market": "B-BTC_USDT",
            "base_currency_short_name": "BTC",
            "target_currency_short_name": "USDT",
        }]

    monkeypatch.setattr(ShoonyaAdapter, "get_scrip_master", scrip_master)
    catalogue = InstrumentCatalogue()
    monkeypatch.setattr(catalogue, "_load_binance", binance)
    monkeypatch.setattr(catalogue, "_load_coindcx", coindcx)
    monkeypatch.setattr(terminal, "instrument_catalogue", catalogue)
    asyncio.run(catalogue._load(refresh=True))

    with TestClient(_catalogue_app()) as client:
        mrf = client.get("/api/market/search", params={"q": "MRF"}).json()
        suzlon = client.get(
            "/api/market/search",
            params={"q": "SUZLON", "exchange": "BSE"},
        ).json()
        crypto = client.get(
            "/api/market/search",
            params={"q": "BTC", "exchange": "COINDCX"},
        ).json()

    assert mrf["totalMatches"] == 1201
    assert mrf["items"][0]["orderKey"] == "MRF"
    assert suzlon["items"][0]["symbol"] == "BSE:SUZLON"
    assert crypto["items"][0]["orderKey"] == "BTCUSDT"
    assert mrf["catalogueCounts"] == {
        "NSE": 1,
        "BSE": 1,
        "NFO": 1200,
        "BFO": 0,
        "BINANCE": 1,
        "COINDCX": 1,
    }


def test_search_api_returns_popular_seed_symbols_without_waiting_for_catalogue(monkeypatch):
    catalogue = InstrumentCatalogue()
    monkeypatch.setattr(catalogue, "start_background_refresh", lambda: None)
    monkeypatch.setattr(terminal, "instrument_catalogue", catalogue)

    with TestClient(_catalogue_app()) as client:
        results = {
            symbol: client.get(
                "/api/market/search",
                params={"q": symbol},
            ).json()
            for symbol in ("MRF", "SBIN", "SOL")
        }

    assert results["MRF"]["items"][0]["orderKey"] == "MRF"
    assert results["SBIN"]["items"][0]["orderKey"] == "SBIN"
    assert results["SOL"]["items"][0]["orderKey"] == "SOLUSDT"


def test_deep_scan_reports_universe_beyond_500(monkeypatch):
    app = _catalogue_app()

    class Scanner:
        async def scan_india_tradingview(self, limit):
            assert limit is None
            return [
                {
                    "symbol": f"EQ{index}",
                    "exchange": "NSE" if index % 2 == 0 else "BSE",
                    "eligible": True,
                }
                for index in range(6250)
            ]

    app.state.universe_scanner = Scanner()

    async def coverage():
        return {
            "catalogueSize": 9000,
            "catalogueCounts": {
                "NSE": 3000,
                "BSE": 2000,
                "NFO": 3000,
                "BFO": 500,
                "BINANCE": 300,
                "COINDCX": 200,
            },
            "catalogueStatus": "complete",
        }

    monkeypatch.setattr(terminal.instrument_catalogue, "coverage", coverage)
    with TestClient(app) as client:
        response = client.get(
            "/api/market/deep-scan",
            params={"page": 2, "pageSize": 500, "eligibleOnly": "true"},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["universeCount"] == 6250
    assert data["expectedUniverse"] == 5000
    assert data["totalPages"] == 13
    assert len(data["items"]) == 500
    assert data["catalogueSize"] == 9000
