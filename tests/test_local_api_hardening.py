import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace

from starlette.requests import Request

from backend.app import main
from backend.app.routers import brokers, orders, terminal
from backend.app.routers.brokers import BrokerVaultSaveRequest


def _request(app):
    return Request({
        "type": "http",
        "method": "POST",
        "path": "/orders/kill-all",
        "query_string": b"",
        "headers": [],
        "app": app,
    })


def test_local_market_routes_are_registered_without_legacy_proxy():
    paths = set(main.app.openapi()["paths"])
    assert {
        "/api/market/search",
        "/api/market/candles",
        "/api/market/asset-details",
        "/api/market/crypto/derivatives",
        "/api/market/crypto/tickers",
    }.issubset(paths)
    assert "/legacy" not in paths


def test_broker_vault_payload_contract_requires_wrapped_payload():
    request = BrokerVaultSaveRequest.model_validate({
        "broker": "SHOONYA",
        "payload": {"shoonyaUid": "TRADER1", "shoonyaToken": "token"},
    })
    assert request.broker == "SHOONYA"
    assert request.payload["shoonyaUid"] == "TRADER1"


def test_shoonya_unlink_clears_redis_and_feed_sessions_before_vault(monkeypatch):
    events = []

    class Redis:
        enabled = True

        async def delete(self, key):
            events.append(("redis", key))

    class Database:
        enabled = True

        async def delete_broker_vault(self, subject, broker):
            events.append(("vault", subject, broker))
            return SimpleNamespace(primary_applied=True, backup_applied=False)

    class PriceFeedManager:
        def clear_shoonya_session(self, subject):
            events.append(("feed", subject))

    app = SimpleNamespace(state=SimpleNamespace(
        database=Database(),
        redis=Redis(),
        price_feed_manager=PriceFeedManager(),
    ))
    request = Request({
        "type": "http",
        "method": "POST",
        "path": "/brokers/vault/delete",
        "query_string": b"broker=SHOONYA",
        "headers": [],
        "app": app,
    })

    async def allow_user(_request, _subject):
        return None

    monkeypatch.setattr(brokers, "_require_approved_broker_user", allow_user)
    result = asyncio.run(
        brokers.delete_broker_vault(request, subject="paper-user", broker="SHOONYA")
    )

    assert result["success"] is True
    assert events == [
        ("redis", "broker:session:shoonya:paper-user"),
        ("feed", "paper-user"),
        ("vault", "paper-user", "SHOONYA"),
    ]


def test_local_search_filters_exchange_and_returns_pagination(monkeypatch):
    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "quotes": [
                    {"symbol": "RELIANCE.NS", "exchange": "NSI", "shortname": "Reliance"},
                    {"symbol": "BTC-USD", "exchange": "CCC", "shortname": "Bitcoin"},
                ]
            }

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, *_args, **_kwargs):
            return Response()

    async def unavailable_catalogue(*_args, **_kwargs):
        raise terminal.httpx.ConnectError("catalogue unavailable")

    monkeypatch.setattr(terminal.instrument_catalogue, "search", unavailable_catalogue)
    monkeypatch.setattr(terminal.httpx, "AsyncClient", lambda **_kwargs: Client())
    result = asyncio.run(
        terminal.search_market_instruments("BTC", "BINANCE", 1, 20, "paper-user")
    )

    assert result["totalMatches"] == 1
    assert result["items"][0]["orderKey"] == "BTC-USD"


def test_historical_crypto_candles_use_coindcx_closed_candles():
    class Scanner:
        async def get_crypto_closed_candles(self, symbol, *, interval, limit):
            assert symbol == "BTCUSDT"
            assert interval == "15m"
            assert limit == 200
            return [{"time": 1, "open": 1, "high": 1, "low": 1, "close": 1}]

    app = SimpleNamespace(state=SimpleNamespace(universe_scanner=Scanner()))
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/api/market/candles",
        "query_string": b"",
        "headers": [],
        "app": app,
    })
    result = asyncio.run(
        terminal.historical_market_candles(
            request,
            symbol="BTCUSDT",
            timeframe="15m",
            range="5d",
            exchange="COINDCX",
            yahooSymbol="",
            _subject="paper-user",
        )
    )

    assert result["source"] == "COINDCX_CLOSED_CANDLES"
    assert len(result["candles"]) == 1


def test_kill_all_returns_failure_without_closing_if_quote_is_unavailable(monkeypatch):
    class Database:
        enabled = True

        async def list_open_user_paper_positions(self, _subject):
            return [SimpleNamespace(id="position-1", symbol="BTCUSDT", broker_token=None)]

        async def close_user_paper_positions_atomic(self, *_args):
            raise AssertionError("Atomic close must not run without a fresh quote")

    app = SimpleNamespace(state=SimpleNamespace(database=Database()))
    bus = SimpleNamespace(get_latest=lambda _symbol: None)
    monkeypatch.setattr(orders, "get_price_feed_manager", lambda: SimpleNamespace(get_bus=lambda: bus))

    response = asyncio.run(orders.kill_all(_request(app), "paper-user"))

    assert response.status_code == 500
    assert response.body
    assert b'"success":false' in response.body


def test_kill_all_closes_with_fresh_quotes_through_atomic_store(monkeypatch):
    class Database:
        enabled = True
        received_prices = None

        async def list_open_user_paper_positions(self, _subject):
            return [SimpleNamespace(id="position-1", symbol="BTCUSDT", broker_token=None)]

        async def close_user_paper_positions_atomic(self, _subject, prices):
            self.received_prices = prices
            return len(prices)

    database = Database()
    app = SimpleNamespace(state=SimpleNamespace(database=database))
    tick = SimpleNamespace(
        quality="LIVE",
        timestamp=datetime.now(timezone.utc),
        price=101.5,
    )
    bus = SimpleNamespace(get_latest=lambda _symbol: tick)
    monkeypatch.setattr(orders, "get_price_feed_manager", lambda: SimpleNamespace(get_bus=lambda: bus))

    result = asyncio.run(orders.kill_all(_request(app), "paper-user"))

    assert result["success"] is True
    assert result["closedPaper"] == 1
    assert result["closedLive"] == 0
    assert database.received_prices == {"position-1": 101.5}
