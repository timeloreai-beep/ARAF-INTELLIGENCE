import asyncio
from datetime import datetime, timezone

import httpx

from backend.app.routers import feeds


def test_crypto_candles_fall_back_to_coindcx_after_binance_block():
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    interval_ms = 15 * 60 * 1000
    requested_urls = []

    async def handler(request):
        requested_urls.append(str(request.url))
        if "data-api.binance.vision" in request.url.host:
            assert request.headers["user-agent"].startswith(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
            )
            return httpx.Response(418, request=request)
        assert request.headers["user-agent"].startswith(
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
        )
        return httpx.Response(
            200,
            json=[{
                "time": now_ms - interval_ms * 2,
                "open": 100,
                "high": 105,
                "low": 99,
                "close": 104,
                "volume": 12,
            }],
            request=request,
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await feeds._crypto_candles(client, "BTCUSDT", "15m")

    source, candles = asyncio.run(run())

    assert source == "COINDCX_PUBLIC"
    assert len(candles) == 1
    assert candles[0]["open"] == 100
    assert "data-api.binance.vision" in requested_urls[0]
    assert "public.coindcx.com/market_data/candles" in requested_urls[1]


def test_yahoo_candles_try_query1_after_query2_fails():
    requested_hosts = []
    payload = {
        "chart": {
            "result": [{
                "timestamp": [1_700_000_000],
                "indicators": {
                    "quote": [{
                        "open": [100],
                        "high": [105],
                        "low": [99],
                        "close": [104],
                        "volume": [20],
                    }]
                },
            }]
        }
    }

    async def handler(request):
        requested_hosts.append(request.url.host)
        if request.url.host.startswith("query2"):
            return httpx.Response(429, request=request)
        return httpx.Response(200, json=payload, request=request)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await feeds._yahoo_candles(client, "^NSEI", "15m", "5d")

    source, candles = asyncio.run(run())

    assert source == "query1.finance.yahoo.com"
    assert requested_hosts == ["query2.finance.yahoo.com", "query1.finance.yahoo.com"]
    assert len(candles) == 1
    assert candles[0]["time"] == 1_700_000_000_000
    assert candles[0]["close"] == 104


def test_feed_route_maps_indian_symbols_and_15s_to_one_minute(monkeypatch):
    observed = {}

    async def fake_yahoo(client, symbol, interval, period):
        observed.setdefault("yahoo", []).append((symbol, interval, period))
        return "query2.finance.yahoo.com", [{"time": 1_700_000_000_000}]

    async def fake_crypto(client, symbol, interval):
        observed["crypto"] = (symbol, interval)
        return "BINANCE_VISION", [{"time": 1_700_000_000_000}]

    monkeypatch.setattr(feeds, "_yahoo_candles", fake_yahoo)
    monkeypatch.setattr(feeds, "_crypto_candles", fake_crypto)

    nifty = asyncio.run(feeds.historical_candles(
        symbol="NSE:NIFTY",
        timeframe="1m",
        requested_interval="15m",
        range_="5d",
        exchange="",
        yahoo_symbol="",
        _subject="chart-test",
    ))
    banknifty = asyncio.run(feeds.historical_candles(
        symbol="NSE:BANKNIFTY",
        timeframe="15m",
        requested_interval=None,
        range_="5d",
        exchange="",
        yahoo_symbol="",
        _subject="chart-test",
    ))
    sensex = asyncio.run(feeds.historical_candles(
        symbol="BSE:SENSEX",
        timeframe="15m",
        requested_interval=None,
        range_="5d",
        exchange="",
        yahoo_symbol="",
        _subject="chart-test",
    ))
    mrf = asyncio.run(feeds.historical_candles(
        symbol="MRF",
        timeframe="15m",
        requested_interval=None,
        range_="5d",
        exchange="NSE",
        yahoo_symbol="",
        _subject="chart-test",
    ))
    crypto = asyncio.run(feeds.historical_candles(
        symbol="BTCUSDT",
        timeframe="1m",
        requested_interval="15s",
        range_="5d",
        exchange="COINDCX",
        yahoo_symbol="",
        _subject="chart-test",
    ))

    assert observed["yahoo"] == [
        ("^NSEI", "15m", "5d"),
        ("^NSEBANK", "15m", "5d"),
        ("^BSESN", "15m", "5d"),
        ("MRF.NS", "15m", "5d"),
    ]
    assert observed["crypto"] == ("BTCUSDT", "1m")
    assert nifty["candles"][0]["time"] == 1_700_000_000_000
    assert banknifty["candles"][0]["time"] == 1_700_000_000_000
    assert sensex["candles"][0]["time"] == 1_700_000_000_000
    assert mrf["candles"][0]["time"] == 1_700_000_000_000
    assert crypto["candles"][0]["time"] == 1_700_000_000_000


def test_nifty_candles_use_nse_fallback_after_both_yahoo_sources_fail(monkeypatch):
    observed = {}

    async def unavailable_yahoo(client, symbol, interval, period):
        raise RuntimeError("Yahoo providers unavailable")

    async def nse_fallback(client, symbol, interval):
        observed["fallback"] = (symbol, interval)
        return "NSE_INDIA", [{
            "time": 1_700_000_000_000,
            "open": 100,
            "high": 105,
            "low": 99,
            "close": 104,
            "volume": 0,
            "is_closed": True,
        }]

    monkeypatch.setattr(feeds, "_yahoo_candles", unavailable_yahoo)
    monkeypatch.setattr(feeds, "_nse_index_candles", nse_fallback)

    candles = asyncio.run(feeds.historical_candles(
        symbol="NSE:NIFTY",
        timeframe="15m",
        requested_interval=None,
        range_="5d",
        exchange="",
        yahoo_symbol="",
        _subject="chart-test",
    ))

    assert observed["fallback"] == ("^NSEI", "15m")
    assert candles["source"] == "NSE_INDIA"
    assert candles["candles"][0]["close"] == 104
