import asyncio
from datetime import datetime, timezone

import httpx
import pytest

from backend.app.services import scanner as scanner_module
from backend.app.services.scanner import UniverseScanner


def test_crypto_scanner_sorts_all_markets_and_marks_deep_scan_eligibility(monkeypatch):
    requested_urls = []
    rows = [
        {"symbol": "BTCUSDT", "lastPrice": "50000", "highPrice": "51000", "lowPrice": "49000", "priceChangePercent": "1", "volume": "10", "quoteVolume": "100000000"},
        {"symbol": "ETHUSDT", "lastPrice": "3000", "highPrice": "3100", "lowPrice": "2900", "priceChangePercent": "2", "volume": "20", "quoteVolume": "300000000"},
        {"symbol": "SOLUSDT", "lastPrice": "150", "highPrice": "160", "lowPrice": "140", "priceChangePercent": "3", "volume": "30", "quoteVolume": "200000000"},
        {"symbol": "BTCUPUSDT", "lastPrice": "1", "highPrice": "1", "lowPrice": "1", "priceChangePercent": "0", "volume": "1", "quoteVolume": "500000000"},
    ]

    class Response:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            return None

        def json(self):
            return list(reversed(rows))

    class ClientSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **_kwargs):
            requested_urls.append(url)
            return Response()

    monkeypatch.setattr(scanner_module.httpx, "AsyncClient", lambda **_kwargs: ClientSession())
    result = asyncio.run(UniverseScanner().scan_crypto_binance(limit=2))

    assert requested_urls == [
        "https://data-api.binance.vision/api/v3/ticker/24hr"
    ]
    assert [item["symbol"] for item in result] == ["BTCUPUSDT", "ETHUSDT"]
    assert all(item["data_source"] == "binance" for item in result)
    assert result[0]["eligible"] is False
    assert result[1]["eligible"] is True


def test_crypto_scanner_has_no_default_500_or_1000_market_cap(monkeypatch):
    rows = [
        {
            "symbol": f"COIN{index}BTC",
            "lastPrice": "1",
            "highPrice": "1",
            "lowPrice": "1",
            "priceChangePercent": "0",
            "volume": "10",
            "quoteVolume": str(index + 1),
        }
        for index in range(1200)
    ]

    class Response:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            return None

        def json(self):
            return rows

    class ClientSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, *_args, **_kwargs):
            return Response()

    monkeypatch.setattr(scanner_module.httpx, "AsyncClient", lambda **_kwargs: ClientSession())
    result = asyncio.run(UniverseScanner().scan_crypto())

    assert len(result) == 1200
    assert result[0]["symbol"] == "COIN1199BTC"


def test_india_scanner_paginates_until_the_full_market_is_exhausted(monkeypatch):
    calls = []

    class Response:
        status = 200

        def __init__(self, start):
            self.start = start

        def raise_for_status(self):
            return None

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def json(self):
            count = min(100, 623 - self.start)
            return {
                "totalCount": 623,
                "data": [
                    {"s": f"NSE:EQ{index}", "d": [
                        f"EQ{index}", f"Equity {index}", "NSE", 100, 1, 50000,
                        1, 2, 50, 0, 0, "Test", 101, 99,
                    ]}
                    for index in range(self.start, self.start + count)
                ]
            }

    class ClientSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, _url, *, json, **_kwargs):
            calls.append(json["range"])
            return Response(json["range"][0])

    monkeypatch.setattr(scanner_module.httpx, "AsyncClient", lambda **_kwargs: ClientSession())
    result = asyncio.run(UniverseScanner().scan_india_tradingview())

    assert len(result) == 623
    assert calls[0] == [0, 99]
    assert calls[-1] == [600, 622]
    assert all(end - start + 1 <= 100 for start, end in calls)


def test_india_scanner_keeps_successful_pages_when_another_page_fails(monkeypatch):
    class Response:
        def __init__(self, start):
            self.start = start

        def raise_for_status(self):
            if self.start == 100:
                raise httpx.HTTPError("transient page failure")

        def json(self):
            count = min(100, 250 - self.start)
            return {
                "totalCount": 250,
                "data": [
                    {"s": f"NSE:EQ{index}", "d": [
                        f"EQ{index}", f"Equity {index}", "NSE", 100, 1, 50000,
                        1, 2, 50, 0, 0, "Test", 101, 99,
                    ]}
                    for index in range(self.start, self.start + count)
                ],
            }

    class ClientSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, _url, *, json, **_kwargs):
            return Response(json["range"][0])

    monkeypatch.setattr(
        scanner_module.httpx,
        "AsyncClient",
        lambda **_kwargs: ClientSession(),
    )
    scanner = UniverseScanner()
    result = asyncio.run(scanner.scan_india_tradingview())

    assert len(result) == 150
    assert scanner.last_india_scan_failed_pages == 1
    assert result[0]["symbol"] == "EQ0"
    assert result[-1]["symbol"] == "EQ249"


def test_scanners_seed_nonempty_candidate_queues_when_market_providers_are_empty(monkeypatch):
    class UnavailableSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, *_args, **_kwargs):
            raise httpx.HTTPError("TradingView unavailable")

    monkeypatch.setattr(scanner_module.httpx, "AsyncClient", lambda **_kwargs: UnavailableSession())
    india_scanner = UniverseScanner()
    india = asyncio.run(india_scanner.scan_india_tradingview())

    async def empty_provider(_limit):
        return []

    scanner = UniverseScanner()
    monkeypatch.setattr(scanner, "_scan_crypto_binance", empty_provider)
    monkeypatch.setattr(scanner, "_scan_crypto_coindcx", empty_provider)
    monkeypatch.setattr(scanner, "_scan_crypto_coinpaprika", empty_provider)
    crypto = asyncio.run(scanner.scan_crypto())

    assert len(india) >= 200
    assert sum(item["exchange"] == "NSE" for item in india) >= 200
    assert sum(item["exchange"] == "BSE" for item in india) > 0
    assert any(item["symbol"] == "MRF" for item in india)
    assert len({(item["exchange"], item["symbol"]) for item in india}) == len(india)
    assert all(item["data_source"] == "STATIC_CANDIDATE_QUEUE" for item in india)
    assert india_scanner.last_india_scan_failed_pages == 0
    assert len(crypto) >= 50
    assert any(item["symbol"] == "SOLUSDT" for item in crypto)
    assert all(item["data_source"] == "STATIC_CANDIDATE_QUEUE" for item in crypto)
    assert all(item["price"] == 0 for item in crypto)


@pytest.mark.parametrize("market", ["INDIA", "CRYPTO"])
def test_universe_scan_timeout_cancels_provider_and_returns_seed_candidates(monkeypatch, market):
    monkeypatch.setattr(scanner_module, "UNIVERSE_SCAN_TIMEOUT_SECONDS", 0.01)
    scanner = UniverseScanner()
    provider_cancelled = False

    async def hanging_provider(*_args, **_kwargs):
        nonlocal provider_cancelled
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            provider_cancelled = True
            raise

    if market == "INDIA":
        monkeypatch.setattr(scanner, "_request_json", hanging_provider)
        scan = scanner.scan_india_tradingview()
    else:
        monkeypatch.setattr(scanner, "_scan_crypto_binance", hanging_provider)
        scan = scanner.scan_crypto()

    result = asyncio.run(scan)

    assert provider_cancelled
    assert result
    assert all(item["data_source"] == "STATIC_CANDIDATE_QUEUE" for item in result)


def test_crypto_scanner_falls_back_to_coindcx_when_binance_is_blocked(monkeypatch):
    calls = []

    class Response:
        def __init__(self, url):
            self.url = url

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            if "data-api.binance.vision" in self.url:
                raise httpx.HTTPStatusError(
                    "Binance blocked",
                    request=httpx.Request("GET", self.url),
                    response=httpx.Response(418),
                )

        def json(self):
            if "coindcx.com" in self.url:
                return [
                    {
                        "market": "B-BTC_USDT",
                        "last_price": 50000,
                        "high": 51000,
                        "low": 49000,
                        "change_24_hour": -2,
                        "volume": 2000,
                    }
                ]
            return [{"symbol": "BTC"}]

    class ClientSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **kwargs):
            calls.append(url)
            if "data-api.binance.vision" in url:
                assert kwargs["headers"] == scanner_module._BINANCE_HEADERS
                assert kwargs["headers"] == {
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/120.0.0.0 Safari/537.36"
                    ),
                    "Accept": (
                        "text/html,application/json,application/xhtml+xml,"
                        "application/xml;q=0.9,*/*;q=0.8"
                    ),
                    "Accept-Language": "en-US,en;q=0.5",
                    "Connection": "keep-alive",
                }
            if "coindcx.com" in url:
                assert kwargs["headers"]["User-Agent"] == (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
                )
            return Response(url)

    monkeypatch.setattr(scanner_module.httpx, "AsyncClient", lambda **_kwargs: ClientSession())
    result = asyncio.run(UniverseScanner().scan_crypto(limit=10))

    assert [item["symbol"] for item in result] == ["BTCUSDT"]
    assert result[0]["data_source"] == "coindcx"
    assert calls == [
        "https://data-api.binance.vision/api/v3/ticker/24hr",
        "https://api.coindcx.com/exchange/ticker",
    ]


def test_crypto_scanner_falls_back_to_coinpaprika_when_earlier_sources_fail(monkeypatch):
    calls = []

    class Response:
        def __init__(self, url):
            self.url = url

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            if "coinpaprika.com" not in self.url:
                raise httpx.HTTPError("Provider unavailable")

        def json(self):
            return [
                {
                    "symbol": "BTC",
                    "quotes": {
                        "USD": {
                            "price": 50000,
                            "volume_24h": 100000000,
                            "percent_change_24h": 1.5,
                        }
                    },
                }
            ]

    class ClientSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **_kwargs):
            calls.append(url)
            return Response(url)

    monkeypatch.setattr(scanner_module.httpx, "AsyncClient", lambda **_kwargs: ClientSession())
    result = asyncio.run(UniverseScanner().scan_crypto(limit=10))

    assert [item["symbol"] for item in result] == ["BTCUSDT"]
    assert result[0]["data_source"] == "coinpaprika"
    assert "data-api.binance.vision" in calls[0]
    assert "api.coindcx.com" in calls[1]
    assert "api.coinpaprika.com" in calls[2]


def test_crypto_scanner_handles_provider_type_errors_without_crashing(monkeypatch):
    scanner = UniverseScanner()

    async def type_error(_limit):
        raise TypeError("invalid provider payload")

    monkeypatch.setattr(scanner, "_scan_crypto_binance", type_error)
    monkeypatch.setattr(scanner, "_scan_crypto_coindcx", type_error)
    monkeypatch.setattr(scanner, "_scan_crypto_coinpaprika", type_error)

    result = asyncio.run(scanner.scan_crypto(limit=1))

    assert len(result) == 1
    assert result[0]["data_source"] == "STATIC_CANDIDATE_QUEUE"


def test_crypto_scanner_skips_malformed_provider_results(monkeypatch):
    scanner = UniverseScanner()
    calls = []

    async def malformed(_limit):
        return [None]

    async def valid(_limit):
        calls.append("coindcx")
        return [{"symbol": "BTCUSDT", "data_source": "coindcx"}]

    async def unused(_limit):
        raise AssertionError("later providers should not be called")

    monkeypatch.setattr(scanner, "_scan_crypto_binance", malformed)
    monkeypatch.setattr(scanner, "_scan_crypto_coindcx", valid)
    monkeypatch.setattr(scanner, "_scan_crypto_coinpaprika", unused)

    result = asyncio.run(scanner.scan_crypto(limit=1))

    assert calls == ["coindcx"]
    assert result == [{"symbol": "BTCUSDT", "data_source": "coindcx"}]


def test_crypto_scanner_falls_back_after_unexpected_provider_exception(monkeypatch):
    scanner = UniverseScanner()
    calls = []

    async def unexpected(_limit):
        raise IndexError("unexpected provider failure")

    async def coindcx(_limit):
        calls.append("coindcx")
        return [{"symbol": "BTCUSDT", "data_source": "coindcx"}]

    async def unused(_limit):
        raise AssertionError("later providers should not be called")

    monkeypatch.setattr(scanner, "_scan_crypto_binance", unexpected)
    monkeypatch.setattr(scanner, "_scan_crypto_coindcx", coindcx)
    monkeypatch.setattr(scanner, "_scan_crypto_coinpaprika", unused)

    assert asyncio.run(scanner.scan_crypto(limit=1)) == [
        {"symbol": "BTCUSDT", "data_source": "coindcx"}
    ]
    assert calls == ["coindcx"]


def test_crypto_scanner_uses_stale_cached_universe_after_provider_failures(monkeypatch):
    scanner = UniverseScanner()
    cached = [{"symbol": "BTCUSDT", "data_source": "cached"}]
    scanner._universe_cache["crypto:1"] = (0, cached)

    async def unavailable(_limit):
        raise IndexError("unexpected provider failure")

    monkeypatch.setattr(scanner, "_scan_crypto_binance", unavailable)
    monkeypatch.setattr(scanner, "_scan_crypto_coindcx", unavailable)
    monkeypatch.setattr(scanner, "_scan_crypto_coinpaprika", unavailable)

    assert asyncio.run(scanner.scan_crypto(limit=1)) == cached


def test_crypto_closed_candles_use_coindcx_futures_pair_and_closed_rows(monkeypatch):
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    calls = []
    bucket = (now_ms // 300_000) * 300_000 - 300_000
    rows = [
        {
            "time": bucket + minute * 60_000,
            "open": 100 + minute,
            "high": 105 + minute,
            "low": 99 + minute,
            "close": 104 + minute,
            "volume": minute + 1,
        }
        for minute in range(5)
    ]

    class Response:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            return None

        def json(self):
            return rows

    class ClientSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **kwargs):
            calls.append((url, kwargs["params"], kwargs["headers"]))
            return Response()

    monkeypatch.setattr(scanner_module.httpx, "AsyncClient", lambda **_kwargs: ClientSession())

    candles = asyncio.run(
        UniverseScanner().get_crypto_closed_candles(
            "B-BTC_USDT",
            interval="5m",
            limit=20,
        )
    )

    assert len(candles) == 1
    assert candles[0]["time"] == bucket
    assert candles[0]["open"] == 100
    assert candles[0]["high"] == 109
    assert candles[0]["low"] == 99
    assert candles[0]["close"] == 108
    assert candles[0]["volume"] == 15
    assert candles[0]["is_closed"] is True
    url, params, headers = calls[0]
    assert url == "https://public.coindcx.com/market_data/candles"
    assert headers["User-Agent"] == "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
    assert params["pair"] == "B-BTC_USDT"
    assert params["interval"] == "1m"
    assert params["startTime"] % 300_000 == 0
    assert 20 * 300_000 <= params["endTime"] - params["startTime"] < 21 * 300_000


def test_crypto_closed_candles_reject_malformed_provider_rows(monkeypatch):
    class Response:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def raise_for_status(self):
            return None

        def json(self):
            return [{"time": 1_700_000_000_000, "open": 100}]

    class ClientSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, *_args, **_kwargs):
            return Response()

    monkeypatch.setattr(scanner_module.httpx, "AsyncClient", lambda **_kwargs: ClientSession())

    with pytest.raises(ValueError, match="invalid candle row"):
        asyncio.run(
            UniverseScanner().get_crypto_closed_candles("BTCUSDT", interval="1m")
        )
