import asyncio
import logging
import math
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Set
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect, Query
from fastapi.responses import JSONResponse

from ..dependencies import current_subject
from ..services.catalogue import instrument_catalogue
from ..services.price_feeds import get_price_feed_manager, PriceTick

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/feeds", tags=["feeds"])

_BINANCE_INTERVALS = {"1m", "5m", "15m", "1h", "1d"}
_YAHOO_INTERVALS = {"1m", "2m", "5m", "15m", "30m", "60m", "1d"}
_CRYPTO_INTERVAL_MS = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "1d": 86_400_000,
}
_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://finance.yahoo.com/",
}
_YAHOO_CHART_URLS = (
    "https://query2.finance.yahoo.com/v8/finance/chart/",
    "https://query1.finance.yahoo.com/v8/finance/chart/",
)
_NSE_INDEX_CHART_URL = "https://www.nseindia.com/api/chart-databyindex"
_NSE_INDEX_NAMES = {"^NSEI": "NIFTY 50", "^NSEBANK": "NIFTY BANK"}
_YAHOO_INTERVAL_MS = {
    "1m": 60_000,
    "2m": 120_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "60m": 3_600_000,
}
_BINANCE_KLINES_URL = "https://data-api.binance.vision/api/v3/klines"
_COINDCX_CANDLES_URL = "https://public.coindcx.com/market_data/candles"
_BINANCE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/json,application/xhtml+xml,application/xml;"
        "q=0.9,*/*;q=0.8"
    ),
    "Accept-Language": "en-US,en;q=0.5",
    "Connection": "keep-alive",
}


@asynccontextmanager
async def _http_client(request: Request | None, timeout: httpx.Timeout):
    state = getattr(getattr(request, "app", None), "state", None)
    client = getattr(state, "http_client", None)
    if client is not None:
        yield client
    else:
        async with httpx.AsyncClient(timeout=timeout, headers=_BROWSER_HEADERS) as client:
            yield client


def _feed_semaphore(request: Request | None) -> asyncio.Semaphore:
    state = getattr(getattr(request, "app", None), "state", None)
    return getattr(state, "external_request_semaphore", None) or asyncio.Semaphore(10)


@router.get("/search")
async def search_instruments(
    q: str = Query(min_length=1, max_length=80),
    exchange: str = Query(
        default="ALL",
        pattern="^(ALL|NSE|BSE|BINANCE|COINDCX|NFO|BFO)$",
    ),
    page: int = Query(default=1, ge=1, le=500),
    pageSize: int = Query(default=50, ge=1, le=100),
    _subject: str = Depends(current_subject),
) -> dict:
    try:
        return await instrument_catalogue.search(
            q,
            exchange=exchange,
            page=page,
            page_size=pageSize,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        logger.exception("SQLite instrument catalogue search failed")
        raise HTTPException(status_code=503, detail="Instrument search is unavailable") from exc


def _closed_binance_candles(rows: object, now_ms: int) -> list[dict]:
    if not isinstance(rows, list):
        raise ValueError("Binance returned an invalid candle response")
    candles = []
    for row in rows:
        if not isinstance(row, list) or len(row) < 7:
            continue
        try:
            timestamp = int(row[0])
            close_time = int(row[6])
            open_price, high, low, close, volume = map(float, row[1:6])
        except (TypeError, ValueError, OverflowError):
            continue
        if (
            close_time >= now_ms
            or not all(math.isfinite(value) for value in (open_price, high, low, close, volume))
            or min(open_price, high, low, close) <= 0
            or volume < 0
            or low > min(open_price, close)
            or high < max(open_price, close)
        ):
            continue
        candles.append({
            "time": timestamp,
            "close_time": close_time,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "is_closed": True,
        })
    return candles


def _closed_coindcx_candles(payload: object, interval_ms: int, now_ms: int) -> list[dict]:
    rows = payload.get("data", payload.get("candles")) if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("CoinDCX returned an invalid candle response")
    candles = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            timestamp = int(row["time"])
            open_price, high, low, close, volume = (
                float(row[key]) for key in ("open", "high", "low", "close", "volume")
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        close_time = timestamp + interval_ms - 1
        if (
            close_time >= now_ms
            or not all(math.isfinite(value) for value in (open_price, high, low, close, volume))
            or min(open_price, high, low, close) <= 0
            or volume < 0
            or low > min(open_price, close)
            or high < max(open_price, close)
        ):
            continue
        candles.append({
            "time": timestamp,
            "close_time": close_time,
            "open": open_price,
            "high": high,
            "low": low,
            "close": close,
            "volume": volume,
            "is_closed": True,
        })
    return sorted(candles, key=lambda candle: candle["time"])


async def _crypto_candles(client: httpx.AsyncClient, symbol: str, interval: str) -> tuple[str, list[dict]]:
    interval_ms = _CRYPTO_INTERVAL_MS[interval]
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    failures: list[Exception] = []
    try:
        response = await client.get(
            _BINANCE_KLINES_URL,
            params={"symbol": symbol, "interval": interval, "limit": 500},
            headers=_BINANCE_HEADERS,
        )
        response.raise_for_status()
        candles = _closed_binance_candles(response.json(), now_ms)
        if candles:
            return "BINANCE_VISION", candles
    except (httpx.HTTPError, ValueError) as exc:
        failures.append(exc)
        logger.warning("Binance Vision candles failed for %s: %s", symbol, type(exc).__name__)

    try:
        response = await client.get(
            _COINDCX_CANDLES_URL,
            params={
                "pair": f"B-{symbol[:-4]}_USDT",
                "interval": interval,
                "startTime": now_ms - interval_ms * 500,
                "endTime": now_ms,
            },
            headers=_BROWSER_HEADERS,
        )
        response.raise_for_status()
        candles = _closed_coindcx_candles(response.json(), interval_ms, now_ms)
        if candles:
            return "COINDCX_PUBLIC", candles
    except (httpx.HTTPError, ValueError) as exc:
        failures.append(exc)
        logger.warning("CoinDCX public candles failed for %s: %s", symbol, type(exc).__name__)

    raise RuntimeError("No closed crypto candles were returned by available providers") from (
        failures[-1] if failures else None
    )


def _closed_yahoo_candles(payload: object) -> list[dict]:
    result = payload.get("chart", {}).get("result") if isinstance(payload, dict) else None
    if not isinstance(result, list) or not result or not isinstance(result[0], dict):
        raise ValueError("Yahoo returned an invalid chart response")
    chart = result[0]
    timestamps = chart.get("timestamp") or []
    quote_rows = (chart.get("indicators", {}).get("quote") or [{}])[0]
    candles = []
    for index, timestamp in enumerate(timestamps):
        try:
            values = {
                key: float(quote_rows[key][index])
                for key in ("open", "high", "low", "close")
            }
            volume = float((quote_rows.get("volume") or [0] * len(timestamps))[index] or 0)
        except (KeyError, IndexError, TypeError, ValueError, OverflowError):
            continue
        if (
            not all(math.isfinite(value) for value in (*values.values(), volume))
            or min(values.values()) <= 0
            or values["low"] > min(values["open"], values["close"])
            or values["high"] < max(values["open"], values["close"])
            or volume < 0
        ):
            continue
        candles.append({
            "time": int(timestamp) * 1000,
            **values,
            "volume": volume,
            "is_closed": True,
        })
    return candles


async def _yahoo_candles(
    client: httpx.AsyncClient, symbol: str, interval: str, period: str
) -> tuple[str, list[dict]]:
    from .terminal import _validate_symbol

    ticker = quote(_validate_symbol(symbol), safe="")
    failures: list[Exception] = []
    for url in _YAHOO_CHART_URLS:
        try:
            response = await client.get(
                f"{url}{ticker}",
                params={"interval": interval, "range": period},
                headers=_BROWSER_HEADERS,
            )
            response.raise_for_status()
            candles = _closed_yahoo_candles(response.json())
            if candles:
                return url.split("/")[2], candles
        except (httpx.HTTPError, ValueError) as exc:
            failures.append(exc)
            logger.warning("Yahoo chart request failed for %s: %s", symbol, type(exc).__name__)
    raise RuntimeError("No Yahoo chart candles were returned by available providers") from (
        failures[-1] if failures else None
    )


def _nse_graph_candles(payload: object, interval: str, now_ms: int) -> list[dict]:
    if not isinstance(payload, dict):
        raise ValueError("NSE returned an invalid chart response")
    rows = payload.get("grapthData") or payload.get("graphData")
    if not isinstance(rows, list):
        raise ValueError("NSE returned no index chart points")
    interval_ms = _YAHOO_INTERVAL_MS[interval]
    buckets: dict[int, list[tuple[int, float]]] = {}
    for row in rows:
        try:
            if isinstance(row, dict):
                timestamp = int(row.get("time") or row.get("timestamp"))
                value = float(row.get("value") or row.get("price"))
            else:
                timestamp = int(row[0])
                value = float(row[1])
        except (IndexError, TypeError, ValueError, OverflowError):
            continue
        if timestamp < 1_000_000_000_000:
            timestamp *= 1000
        if value <= 0 or not math.isfinite(value):
            continue
        bucket_time = timestamp // interval_ms * interval_ms
        buckets.setdefault(bucket_time, []).append((timestamp, value))

    candles = []
    for bucket_time, points in sorted(buckets.items()):
        if bucket_time + interval_ms > now_ms:
            continue
        values = [value for _, value in sorted(points)]
        candles.append({
            "time": bucket_time,
            "open": values[0],
            "high": max(values),
            "low": min(values),
            "close": values[-1],
            "volume": 0,
            "is_closed": True,
        })
    return candles


async def _nse_index_candles(
    client: httpx.AsyncClient, yahoo_symbol: str, interval: str
) -> tuple[str, list[dict]]:
    index_name = _NSE_INDEX_NAMES[yahoo_symbol]
    response = await client.get(
        "https://www.nseindia.com/",
        headers={**_BROWSER_HEADERS, "Referer": "https://www.nseindia.com/"},
    )
    response.raise_for_status()
    response = await client.get(
        _NSE_INDEX_CHART_URL,
        params={"index": index_name},
        headers={**_BROWSER_HEADERS, "Referer": "https://www.nseindia.com/"},
    )
    response.raise_for_status()
    candles = _nse_graph_candles(
        response.json(),
        interval,
        int(datetime.now(timezone.utc).timestamp() * 1000),
    )
    if not candles:
        raise RuntimeError("NSE returned no closed chart candles")
    return "NSE_INDIA", candles


@router.get("/candles")
async def historical_candles(
    request: Request = None,
    symbol: str = Query(min_length=1, max_length=40),
    timeframe: str = Query(default="15m", max_length=8),
    requested_interval: str | None = Query(default=None, alias="interval", max_length=8),
    range_: str = Query(default="5d", alias="range", max_length=8),
    exchange: str = Query(default="", max_length=8),
    yahoo_symbol: str = Query(default="", alias="yahooSymbol", max_length=40),
    _subject: str = Depends(current_subject),
) -> dict:
    timeframe = requested_interval or timeframe
    prefix, separator, ticker = symbol.strip().upper().partition(":")
    if separator:
        if prefix not in {"NSE", "BSE", "NFO", "BFO", "BINANCE", "COINDCX"}:
            raise HTTPException(status_code=422, detail="Invalid candle exchange")
        exchange = prefix
        symbol = ticker
    symbol = symbol.strip().upper()
    if exchange.upper() in {"BINANCE", "COINDCX"} or symbol.endswith("USDT"):
        interval = "1m" if timeframe == "15s" else timeframe
        if interval not in _BINANCE_INTERVALS or not symbol.isalnum():
            raise HTTPException(status_code=422, detail="Unsupported crypto candle symbol or timeframe")
        try:
            async with _http_client(request, httpx.Timeout(12)) as client:
                async with _feed_semaphore(request):
                    source, candles = await _crypto_candles(client, symbol, interval)
        except (RuntimeError, httpx.HTTPError, ValueError) as exc:
            logger.warning("Crypto candles unavailable for %s: %s", symbol, type(exc).__name__)
            raise HTTPException(status_code=502, detail="Crypto candles are unavailable") from exc
        return {"success": True, "source": source, "candles": candles}

    interval = "60m" if timeframe == "1h" else "1m" if timeframe == "15s" else timeframe
    if interval not in _YAHOO_INTERVALS:
        raise HTTPException(status_code=422, detail="Unsupported Indian market candle timeframe")
    if not symbol.replace(".", "").replace("^", "").isalnum():
        raise HTTPException(status_code=422, detail="Invalid market symbol")
    period = range_ if range_ in {"1d", "5d", "1mo", "3mo", "6mo", "1y"} else "5d"
    index_symbols = {
        "NIFTY": "^NSEI",
        "BANKNIFTY": "^NSEBANK",
        "SENSEX": "^BSESN",
        "BANKEX": "^BSEBANK",
        "VIX": "^INDIAVIX",
    }
    yahoo_ticker = yahoo_symbol.strip() or index_symbols.get(symbol)
    if not yahoo_ticker:
        suffix = "BO" if exchange.upper() == "BSE" else "NS"
        yahoo_ticker = f"{symbol}.{suffix}"
    try:
        async with _http_client(request, httpx.Timeout(12)) as client:
            async with _feed_semaphore(request):
                try:
                    provider, candles = await _yahoo_candles(
                        client, yahoo_ticker, interval, period
                    )
                except (RuntimeError, httpx.HTTPError, ValueError):
                    if yahoo_ticker not in _NSE_INDEX_NAMES or interval not in _YAHOO_INTERVAL_MS:
                        raise
                    provider, candles = await _nse_index_candles(
                        client, yahoo_ticker, interval
                    )
    except (RuntimeError, httpx.HTTPError, ValueError, TypeError) as exc:
        logger.warning("Historical market candles unavailable for %s: %s", symbol, type(exc).__name__)
        raise HTTPException(status_code=502, detail="Historical market candles are unavailable") from exc
    return {"success": True, "source": provider, "candles": candles}


@router.get("/health")
async def feeds_health() -> JSONResponse:
    """Health check for all feed workers."""
    manager = get_price_feed_manager()
    stats = manager.get_worker_stats()
    bus = manager.get_bus()

    all_healthy = all(s.get("connected", False) for s in stats)
    return JSONResponse({
        "status": "healthy" if all_healthy else "degraded",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "workers": stats,
        "bus": {
            "symbols_tracked": len(bus.get_all_latest()),
            "total_ticks": bus.get_stats().get("total_ticks", 0),
        },
    })


@router.get("/latest")
async def latest_prices(symbols: str = Query("", description="Comma-separated symbols")) -> JSONResponse:
    """Get latest prices for symbols."""
    manager = get_price_feed_manager()
    bus = manager.get_bus()

    if symbols:
        sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
        result = {s: bus.get_latest(s).to_dict() if bus.get_latest(s) else None for s in sym_list}
    else:
        result = {s: t.to_dict() for s, t in bus.get_all_latest().items()}

    return JSONResponse({
        "success": True,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "prices": result,
    })


@router.websocket("/ws/prices")
async def prices_websocket(
    websocket: WebSocket,
    symbols: str = Query(..., description="Comma-separated symbols to subscribe"),
) -> None:
    """WebSocket endpoint for real-time price streaming."""
    await websocket.accept()
    manager = get_price_feed_manager()
    bus = manager.get_bus()

    sym_set = {s.strip().upper() for s in symbols.split(",") if s.strip()}
    if not sym_set:
        await websocket.close(code=4000, reason="No symbols provided")
        return

    queue = bus.subscribe(sym_set)
    logger.info("WS client connected: %s", symbols)

    # Send initial snapshot
    snapshot = {s: bus.get_latest(s).to_dict() if bus.get_latest(s) else None for s in sym_set}
    await websocket.send_json({"type": "snapshot", "timestamp": datetime.now(timezone.utc).isoformat(), "data": snapshot})

    try:
        while True:
            # Wait for next tick with timeout to allow heartbeat
            try:
                tick = await asyncio.wait_for(queue.get(), timeout=30.0)
                await websocket.send_json({
                    "type": "tick",
                    "data": tick.to_dict(),
                })
            except asyncio.TimeoutError:
                # Send heartbeat
                await websocket.send_json({"type": "heartbeat", "timestamp": datetime.now(timezone.utc).isoformat()})
    except WebSocketDisconnect:
        logger.info("WS client disconnected: %s", symbols)
    except Exception as e:
        logger.warning("WS error: %s", e)
    finally:
        bus.unsubscribe(queue)