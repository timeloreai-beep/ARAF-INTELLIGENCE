import asyncio
import sqlite3

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.brokers.shoonya import ShoonyaAdapter
from backend.app.dependencies import current_subject
from backend.app.routers import feeds, terminal
from backend.app.services.catalogue import InstrumentCatalogue


def _catalogue_app():
    app = FastAPI()
    app.include_router(terminal.router)
    app.dependency_overrides[current_subject] = lambda: "catalogue-test-user"
    return app


def test_catalogue_creates_symbol_and_name_search_indexes(tmp_path):
    database_path = tmp_path / "catalogue.sqlite"
    InstrumentCatalogue(database_path)

    with sqlite3.connect(database_path) as connection:
        indexes = {
            row[1]
            for row in connection.execute("PRAGMA index_list(instruments)")
        }

    assert {"idx_symbol", "idx_name"}.issubset(indexes)


def test_catalogue_seeds_full_emergency_universe_without_network(tmp_path):
    database_path = tmp_path / "catalogue.sqlite"
    catalogue = InstrumentCatalogue(database_path)

    counts = asyncio.run(catalogue.coverage())["catalogueCounts"]
    with sqlite3.connect(database_path) as connection:
        symbols = {
            (exchange, symbol)
            for exchange, symbol in connection.execute(
                "SELECT exchange, symbol FROM instruments"
            )
        }

    assert counts["NSE"] >= 100
    assert counts["BSE"] >= 6
    assert counts["BINANCE"] >= 50
    assert counts["COINDCX"] >= 50
    assert ("NSE", "NIFTY") in symbols
    assert ("NSE", "RELIANCE") in symbols
    assert ("NSE", "TCS") in symbols
    assert ("BINANCE", "BTCUSDT") in symbols
    assert ("COINDCX", "SOLUSDT") in symbols


def test_search_api_uses_complete_local_catalogue(monkeypatch, tmp_path):
    async def iter_scrip_master_batches(_adapter, exchange, *, batch_size):
        if exchange == "NSE":
            rows = [{
                "Exchange": "NSE", "Token": "100", "Symbol": "MRF",
                "TradingSymbol": "MRF", "CompanyName": "MRF Limited",
            }]
        elif exchange == "BSE":
            rows = [{
                "Exchange": "BSE", "Token": "200", "Symbol": "SUZLON",
                "TradingSymbol": "SUZLON", "CompanyName": "Suzlon Energy",
            }]
        elif exchange == "NFO":
            rows = [
                {
                    "Exchange": "NFO", "Token": str(index),
                    "Symbol": "MRF", "TradingSymbol": f"MRF26{index}CE",
                }
                for index in range(1200)
            ]
        else:
            rows = []
        for start in range(0, len(rows), batch_size):
            yield rows[start:start + batch_size]

    async def binance():
        return [{"symbol": "BTCUSDT", "baseAsset": "BTC", "quoteAsset": "USDT"}]

    async def coindcx():
        return [{
            "market": "B-BTC_USDT",
            "base_currency_short_name": "BTC",
            "target_currency_short_name": "USDT",
        }]

    monkeypatch.setattr(ShoonyaAdapter, "iter_scrip_master_batches", iter_scrip_master_batches)
    catalogue = InstrumentCatalogue(tmp_path / "catalogue.sqlite")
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

    assert mrf["totalMatches"] == 1202
    assert mrf["items"][0]["orderKey"] == "MRF"
    assert suzlon["items"][0]["symbol"] == "BSE:SUZLON"
    assert crypto["items"][0]["orderKey"] == "BTCUSDT"
    counts = mrf["catalogueCounts"]
    assert counts["NSE"] >= 100
    assert counts["BSE"] >= 6
    assert counts["NFO"] == 1200
    assert counts["BFO"] == 0
    assert counts["BINANCE"] >= 50
    assert counts["COINDCX"] >= 50


def test_search_api_returns_popular_seed_symbols_without_waiting_for_catalogue(monkeypatch, tmp_path):
    catalogue = InstrumentCatalogue(tmp_path / "catalogue.sqlite")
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


def test_feeds_search_uses_sqlite_catalogue_for_mrf_and_sol(monkeypatch, tmp_path):
    catalogue = InstrumentCatalogue(tmp_path / "catalogue.sqlite")
    monkeypatch.setattr(catalogue, "start_background_refresh", lambda: None)
    monkeypatch.setattr(feeds, "instrument_catalogue", catalogue)
    app = FastAPI()
    app.include_router(feeds.router)
    app.dependency_overrides[current_subject] = lambda: "catalogue-test-user"

    with TestClient(app) as client:
        mrf = client.get("/feeds/search", params={"q": "MRF"}).json()
        sol = client.get("/feeds/search", params={"q": "SOL"}).json()

    assert mrf["items"][0]["orderKey"] == "MRF"
    assert sol["items"][0]["orderKey"] == "SOLUSDT"
    assert (tmp_path / "catalogue.sqlite").exists()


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
    assert data["expectedUniverse"] == 6250
    assert data["totalPages"] == 13
    assert len(data["items"]) == 500
    assert data["catalogueSize"] == 9000


def test_deep_scan_returns_static_candidate_queue_and_exchange_counts(monkeypatch):
    app = _catalogue_app()

    class Scanner:
        async def scan_india_tradingview(self, limit):
            assert limit is None
            return [
                {
                    "symbol": f"EQ{index}",
                    "exchange": "NSE" if index < 120 else "BSE",
                    "eligible": True,
                    "price": 0,
                    "data_source": "STATIC_CANDIDATE_QUEUE",
                }
                for index in range(150)
            ]

    app.state.universe_scanner = Scanner()

    async def coverage():
        return {
            "catalogueSize": 0,
            "catalogueCounts": {},
            "catalogueStatus": "fallback",
        }

    monkeypatch.setattr(terminal.instrument_catalogue, "coverage", coverage)
    with TestClient(app) as client:
        response = client.get("/api/market/deep-scan", params={"eligibleOnly": "true"})

    assert response.status_code == 200
    data = response.json()
    assert data["scanned_count"] == 150
    assert data["nseCount"] == 120
    assert data["bseCount"] == 30
    assert data["source"] == "STATIC_SEED_CANDIDATES"
    assert data["items"][0]["symbol"] == "NSE:EQ0"
    assert data["items"][0]["orderKey"] == "EQ0"


def test_deep_scan_reports_nse_bse_crypto_counts_without_false_coverage_gap(monkeypatch):
    app = _catalogue_app()

    class Scanner:
        async def scan_india_tradingview(self, _limit):
            return [
                {
                    "symbol": f"EQ{index}",
                    "exchange": "NSE" if index < 204 else "BSE",
                    "eligible": True,
                    "price": 0,
                    "data_source": "STATIC_CANDIDATE_QUEUE",
                }
                for index in range(222)
            ]

        async def scan_crypto(self, _limit):
            return [{
                "symbol": "BTCUSDT",
                "exchange": "COINDCX",
                "eligible": True,
                "price": 65000,
                "high": 66000,
                "low": 64000,
            }]

    app.state.universe_scanner = Scanner()

    async def coverage():
        return {
            "catalogueSize": 0,
            "catalogueCounts": {},
            "catalogueStatus": "fallback",
        }

    monkeypatch.setattr(terminal.instrument_catalogue, "coverage", coverage)
    with TestClient(app) as client:
        india = client.get("/api/market/deep-scan", params={"market": "INDIA"}).json()
        crypto = client.get("/api/market/deep-scan", params={"market": "CRYPTO"}).json()

    assert india["nseCount"] == 204
    assert india["bseCount"] == 18
    assert india["coverageGap"] == 0
    assert len(india["items"]) == 222
    assert crypto["cryptoCount"] == 1
    assert len(crypto["items"]) == 1
