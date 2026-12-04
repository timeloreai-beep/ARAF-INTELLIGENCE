from __future__ import annotations

import asyncio
import gc
import logging
import math
import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import httpx
import aiohttp
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..dependencies import current_subject
from ..services.catalogue import instrument_catalogue
from ..services.price_feeds import get_price_feed_manager

router = APIRouter(prefix="/api/market", tags=["terminal-market"])
logger = logging.getLogger(__name__)

_YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/"
_YAHOO_SEARCH_URL = "https://query1.finance.yahoo.com/v1/finance/search"
_BINANCE_SPOT_URL = "https://data-api.binance.vision"
_BINANCE_FUTURES_URL = "https://fapi.binance.com"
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
_SYMBOL_PATTERN = re.compile(r"^[A-Za-z0-9^.=/_-]{1,40}$")
_INTERVALS = {"1m", "5m", "15m", "60m", "1d"}
_INDEX_SYMBOLS = {
    "NIFTY": "^NSEI",
    "BANKNIFTY": "^NSEBANK",
    "SENSEX": "^BSESN",
    "BANKEX": "^BSEBANK",
    "VIX": "^INDIAVIX",
}


def _request_resources(request: Request | None) -> tuple[httpx.AsyncClient | None, asyncio.Semaphore | None]:
    state = getattr(getattr(request, "app", None), "state", None)
    return (
        getattr(state, "http_client", None),
        getattr(state, "external_request_semaphore", None),
    )


@asynccontextmanager
async def _http_client(
    client: httpx.AsyncClient | None,
    timeout: httpx.Timeout,
):
    if client is not None:
        yield client
    else:
        async with httpx.AsyncClient(timeout=timeout) as temporary:
            yield temporary


async def _get(
    client: httpx.AsyncClient,
    url: str,
    *,
    semaphore: asyncio.Semaphore | None = None,
    **kwargs,
) -> httpx.Response:
    if semaphore is None:
        return await client.get(url, **kwargs)
    async with semaphore:
        return await client.get(url, **kwargs)


def _validate_symbol(symbol: str) -> str:
    value = symbol.strip()
    if not _SYMBOL_PATTERN.fullmatch(value):
        raise HTTPException(status_code=422, detail="Invalid market symbol")
    return value


def _yahoo_symbol(symbol: str, exchange: str, supplied: str = "") -> str:
    candidate = supplied.strip() or _INDEX_SYMBOLS.get(symbol.upper(), "")
    if candidate:
        return _validate_symbol(candidate)
    if exchange.upper() == "BSE":
        return f"{symbol.upper()}.BO"
    if exchange.upper() in {"NSE", "NFO", "BFO"}:
        return f"{symbol.upper()}.NS"
    return _validate_symbol(symbol)


async def _yahoo_chart(
    symbol: str,
    interval: str,
    period: str,
    *,
    client: httpx.AsyncClient | None = None,
    semaphore: asyncio.Semaphore | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    encoded_symbol = quote(_validate_symbol(symbol), safe="")
    async with _http_client(client, httpx.Timeout(12)) as active_client:
        response = await _get(
            active_client,
            f"{_YAHOO_CHART_URL}{encoded_symbol}",
            semaphore=semaphore,
            params={"interval": interval, "range": period},
            headers={"User-Agent": "ARAF-INTELLIGENCE/1.0"},
            timeout=12,
        )
    response.raise_for_status()
    payload = response.json()
    result = payload.get("chart", {}).get("result") if isinstance(payload, dict) else None
    if not isinstance(result, list) or not result or not isinstance(result[0], dict):
        raise ValueError("Market provider returned no chart data")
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
    meta = chart.get("meta")
    if not isinstance(meta, dict):
        meta = {}
    return meta, candles


@router.get("/fx/usd-inr")
async def usd_inr_rate(
    _subject: str = Depends(current_subject),
    request: Request = None,
) -> dict:
    try:
        client, semaphore = _request_resources(request)
        meta, _ = await _yahoo_chart(
            "USDINR=X",
            "1m",
            "1d",
            client=client,
            semaphore=semaphore,
        )
        rate = float(meta.get("regularMarketPrice") or 0)
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=502, detail="USD/INR rate is unavailable") from exc
    if not math.isfinite(rate) or rate <= 0:
        raise HTTPException(status_code=502, detail="USD/INR rate is invalid")
    return {"success": True, "rate": rate, "source": "YAHOO_DELAYED"}


@router.get("/crypto/derivatives")
async def crypto_derivatives(
    symbol: str = Query(pattern=r"^[A-Z0-9]{2,20}USDT$"),
    _subject: str = Depends(current_subject),
    request: Request = None,
) -> dict:
    shared_client, semaphore = _request_resources(request)
    async with _http_client(shared_client, httpx.Timeout(8)) as client:
        try:
            premium_response, interest_response = await asyncio.gather(
                _get(
                    client,
                    f"{_BINANCE_FUTURES_URL}/fapi/v1/premiumIndex",
                    semaphore=semaphore,
                    params={"symbol": symbol},
                    timeout=8,
                ),
                _get(
                    client,
                    f"{_BINANCE_FUTURES_URL}/fapi/v1/openInterest",
                    semaphore=semaphore,
                    params={"symbol": symbol},
                    timeout=8,
                ),
            )
            premium_response.raise_for_status()
            interest_response.raise_for_status()
            premium = premium_response.json()
            open_interest = interest_response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(status_code=502, detail="Crypto derivatives data is unavailable") from exc
    if not isinstance(premium, dict) or not isinstance(open_interest, dict):
        raise HTTPException(status_code=502, detail="Crypto derivatives response is invalid")
    try:
        funding_rate = float(premium["lastFundingRate"])
        mark_price = float(premium["markPrice"])
        open_interest_value = float(open_interest["openInterest"])
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(status_code=502, detail="Crypto derivatives response is incomplete") from exc
    if (
        not all(math.isfinite(value) for value in (funding_rate, mark_price, open_interest_value))
        or mark_price <= 0
        or open_interest_value < 0
    ):
        raise HTTPException(status_code=502, detail="Crypto derivatives response is invalid")
    return {
        "success": True,
        "premium": premium,
        "open_interest": open_interest,
        "source": "BINANCE_FUTURES_PUBLIC",
    }


@router.get("/crypto/tickers")
async def crypto_tickers(
    _subject: str = Depends(current_subject),
    request: Request = None,
) -> dict:
    shared_client, semaphore = _request_resources(request)
    async with _http_client(shared_client, httpx.Timeout(10)) as client:
        try:
            response = await _get(
                client,
                f"{_BINANCE_SPOT_URL}/api/v3/ticker/24hr",
                semaphore=semaphore,
                headers=_BINANCE_HEADERS,
                timeout=10,
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise HTTPException(status_code=502, detail="Crypto ticker data is unavailable") from exc
    if not isinstance(payload, list):
        raise HTTPException(status_code=502, detail="Crypto ticker response is invalid")
    items = []
    for row in payload:
        if not isinstance(row, dict) or not isinstance(row.get("symbol"), str):
            continue
        try:
            quote_volume = float(row.get("quoteVolume") or 0)
        except (TypeError, ValueError, OverflowError):
            continue
        if math.isfinite(quote_volume):
            items.append(row)
    items.sort(key=lambda row: float(row.get("quoteVolume") or 0), reverse=True)
    return {
        "success": True,
        "items": items,
        "count": len(items),
        "universeCount": len(items),
        "source": "BINANCE_SPOT_PUBLIC",
    }


@router.get("/search")
async def search_market_instruments(
    q: str = Query(min_length=1, max_length=80),
    exchange: str = Query(default="ALL", pattern="^(ALL|NSE|BSE|BINANCE|COINDCX|NFO|BFO)$"),
    page: int = Query(default=1, ge=1, le=500),
    pageSize: int = Query(default=50, ge=1, le=100),
    _subject: str = Depends(current_subject),
    request: Request = None,
) -> dict:
    catalogue_result = None
    try:
        catalogue_result = await instrument_catalogue.search(
            q,
            exchange=exchange,
            page=page,
            page_size=pageSize,
        )
    except (httpx.HTTPError, RuntimeError, ValueError, OSError, TimeoutError) as exc:
        logger.warning("Instrument catalogue is unavailable: %s", type(exc).__name__)

    if catalogue_result and catalogue_result["items"]:
        return catalogue_result

    try:
        shared_client, semaphore = _request_resources(request)
        async with _http_client(shared_client, httpx.Timeout(8)) as client:
            response = await _get(
                client,
                _YAHOO_SEARCH_URL,
                semaphore=semaphore,
                params={"q": q.strip(), "quotesCount": 20, "newsCount": 0},
                headers={"User-Agent": "ARAF-INTELLIGENCE/1.0"},
                timeout=8,
            )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Yahoo instrument search failed: %s", type(exc).__name__)
        if catalogue_result:
            return catalogue_result
        return {
            "success": True,
            "items": [],
            "totalMatches": 0,
            "totalPages": 1,
            "page": page,
            "pageSize": pageSize,
            "catalogueSize": 0,
            "catalogueCounts": {},
            "catalogueStatus": "fallback",
        }
    rows = payload.get("quotes", []) if isinstance(payload, dict) else []
    if not isinstance(rows, list):
        if catalogue_result:
            return catalogue_result
        rows = []
    items = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("symbol"):
            continue
        provider_exchange = str(row.get("exchange") or row.get("exchDisp") or "").upper()
        yahoo_symbol = str(row["symbol"])
        market = (
            "BSE"
            if "BSE" in provider_exchange or yahoo_symbol.endswith(".BO")
            else "NSE"
            if provider_exchange in {"NSE", "NSI"} or yahoo_symbol.endswith(".NS")
            else "CRYPTO"
        )
        order_key = yahoo_symbol.removesuffix(".NS").removesuffix(".BO")
        items.append({
            "symbol": f"{market}:{order_key}",
            "orderKey": order_key,
            "exchange": market,
            "yahooSymbol": yahoo_symbol,
            "name": str(row.get("shortname") or row.get("longname") or order_key),
        })
    if exchange == "BINANCE":
        items = [item for item in items if item["exchange"] == "CRYPTO"]
    elif exchange not in {"ALL", "COINDCX"}:
        target_exchange = "NSE" if exchange == "NFO" else "BSE" if exchange == "BFO" else exchange
        items = [item for item in items if item["exchange"] == target_exchange]
    total = len(items)
    start = (page - 1) * pageSize
    result = {
        "success": True,
        "items": items[start:start + pageSize],
        "totalMatches": total,
        "totalPages": max(1, math.ceil(total / pageSize)),
        "page": page,
        "pageSize": pageSize,
        "catalogueSize": catalogue_result["catalogueSize"] if catalogue_result else 0,
        "catalogueCounts": catalogue_result["catalogueCounts"] if catalogue_result else {},
        "catalogueStatus": catalogue_result["catalogueStatus"] if catalogue_result else "fallback",
    }
    return result


@router.get("/candles")
async def historical_market_candles(
    request: Request,
    symbol: str = Query(min_length=1, max_length=40),
    timeframe: str = Query(default="15m", max_length=8),
    range: str = Query(default="5d", max_length=8),
    exchange: str = Query(default="", max_length=8),
    yahooSymbol: str = Query(default="", max_length=40),
    _subject: str = Depends(current_subject),
) -> dict:
    normalized_symbol = _validate_symbol(symbol)
    interval = "60m" if timeframe == "1h" else timeframe
    if interval not in _INTERVALS:
        raise HTTPException(status_code=422, detail="Unsupported candle timeframe")
    if normalized_symbol.upper().endswith("USDT") or exchange.upper() == "COINDCX":
        crypto_interval = "1h" if interval == "60m" else interval
        try:
            candles = await request.app.state.universe_scanner.get_crypto_closed_candles(
                normalized_symbol,
                interval=crypto_interval,
                limit=200,
            )
        except (RuntimeError, ValueError, httpx.HTTPError, OSError) as exc:
            raise HTTPException(status_code=502, detail="CoinDCX candles are unavailable") from exc
        return {"success": True, "source": "COINDCX_CLOSED_CANDLES", "candles": candles}

    period = range if range in {"1d", "5d", "1mo", "3mo", "6mo", "1y"} else "5d"
    yahoo_symbol = _yahoo_symbol(normalized_symbol, exchange, yahooSymbol)
    try:
        client, semaphore = _request_resources(request)
        _, candles = await _yahoo_chart(
            yahoo_symbol,
            interval,
            period,
            client=client,
            semaphore=semaphore,
        )
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=502, detail="Historical market candles are unavailable") from exc
    return {"success": True, "source": "YAHOO_DELAYED", "candles": candles}


@router.get("/asset-details")
async def market_asset_details(
    symbol: str = Query(min_length=1, max_length=40),
    exchange: str = Query(default="NSE", max_length=8),
    yahooSymbol: str = Query(default="", max_length=40),
    _subject: str = Depends(current_subject),
    request: Request = None,
) -> dict:
    yahoo_symbol = _yahoo_symbol(_validate_symbol(symbol), exchange, yahooSymbol)
    try:
        client, semaphore = _request_resources(request)
        meta, candles = await _yahoo_chart(
            yahoo_symbol,
            "1d",
            "5d",
            client=client,
            semaphore=semaphore,
        )
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=502, detail="Asset details are unavailable") from exc
    return {
        "success": True,
        "symbol": symbol,
        "exchange": exchange.upper(),
        "yahooSymbol": yahoo_symbol,
        "name": meta.get("longName") or meta.get("shortName") or symbol,
        "price": meta.get("regularMarketPrice"),
        "currency": meta.get("currency"),
        "details": {
            "open": meta.get("regularMarketOpen"),
            "prevClose": meta.get("chartPreviousClose") or meta.get("previousClose"),
            "dayHigh": meta.get("regularMarketDayHigh"),
            "dayLow": meta.get("regularMarketDayLow"),
            "week52High": meta.get("fiftyTwoWeekHigh"),
            "week52Low": meta.get("fiftyTwoWeekLow"),
            "volume": meta.get("regularMarketVolume"),
            "sector": None,
        },
        "news": [],
        "candles": candles,
    }


@router.get("/public-feed")
async def public_market_feed(
    _subject: str = Depends(current_subject),
    request: Request = None,
) -> dict:
    client, semaphore = _request_resources(request)
    symbols = {
        "nifty": ("NIFTY", "^NSEI"),
        "banknifty": ("BANKNIFTY", "^NSEBANK"),
        "sensex": ("SENSEX", "^BSESN"),
        "vix": ("VIX", "^INDIAVIX"),
        "reliance": ("RELIANCE", "RELIANCE.NS"),
        "hdfcbank": ("HDFCBANK", "HDFCBANK.NS"),
        "tatamotors": ("TATAMOTORS", "TATAMOTORS.NS"),
        "tcs_bse": ("TCS", "TCS.BO"),
        "infy_bse": ("INFY", "INFY.BO"),
    }

    async def quote(name: str, symbol: str) -> tuple[str, dict | None]:
        try:
            meta, _ = await _yahoo_chart(
                symbol,
                "5m",
                "1d",
                client=client,
                semaphore=semaphore,
            )
            price = float(meta.get("regularMarketPrice") or 0)
            if not math.isfinite(price) or price <= 0:
                return name, None
            previous = float(meta.get("chartPreviousClose") or meta.get("previousClose") or price)
            return name, {
                "price": price,
                "high": float(meta.get("regularMarketDayHigh") or price),
                "low": float(meta.get("regularMarketDayLow") or price),
                "change": f"{((price - previous) / previous * 100):+.2f}%" if previous else "0.00%",
                "event_time": int(datetime.now(timezone.utc).timestamp() * 1000),
            }
        except (httpx.HTTPError, ValueError, TypeError, OverflowError):
            return name, None

    results = await asyncio.gather(
        *(quote(key, value[1]) for key, value in symbols.items())
    )
    data = dict(results)
    if not any(data.values()):
        raise HTTPException(status_code=502, detail="Public market feed is unavailable")
    return {
        "success": True,
        **data,
        **{key: data.get(key) for key in ("nifty", "banknifty", "sensex", "vix")},
    }


@router.get("/master-feed")
async def local_master_feed(_subject: str = Depends(current_subject)) -> dict:
    bus = get_price_feed_manager().get_bus()
    mapping = {
        "nifty50": "NIFTY",
        "banknifty": "BANKNIFTY",
        "sensex": "SENSEX",
        "bankex": "BANKEX",
        "reliance": "RELIANCE",
        "hdfcbank": "HDFCBANK",
        "tatamotors": "TATAMOTORS",
        "tcs_bse": "TCS",
        "infy_bse": "INFY",
        "vix": "INDIAVIX",
    }
    quotes = {}
    for key, symbol in mapping.items():
        tick = bus.get_latest(symbol)
        quotes[key] = (
            {
                "price": tick.price,
                "high": tick.high_24h or tick.price,
                "low": tick.low_24h or tick.price,
                "change": f"{tick.change_24h_pct or 0:+.2f}%",
                "event_time": int(tick.timestamp.timestamp() * 1000),
                "source": tick.source,
                "quality": tick.quality,
            }
            if tick
            else None
        )
    return {"success": True, "quotes": quotes}


@router.get("/coindcx-feed")
async def local_coindcx_feed(_subject: str = Depends(current_subject)) -> dict:
    bus = get_price_feed_manager().get_bus()
    quotes = {}
    for key, symbol in (("btcusdt", "BTCUSDT"), ("ethusdt", "ETHUSDT"), ("goldmcx", "PAXGUSDT")):
        tick = bus.get_latest(symbol)
        quotes[key] = (
            {
                "price": tick.price,
                "high": tick.high_24h or tick.price,
                "low": tick.low_24h or tick.price,
                "change": f"{tick.change_24h_pct or 0:+.2f}%",
                "event_time": int(tick.timestamp.timestamp() * 1000),
            }
            if tick and tick.source.startswith("COINDCX")
            else None
        )
    connected = any(quotes.values())
    return {
        "success": True,
        "coindcxConnected": connected,
        "quotes": quotes,
        "allUsdt": [],
    }


@router.get("/deep-scan")
async def terminal_deep_scan(
    request: Request,
    page: int = Query(default=1, ge=1, le=500),
    pageSize: int = Query(default=500, ge=1, le=500),
    eligibleOnly: bool = Query(default=False),
    market: str = Query(default="INDIA", pattern="^(INDIA|CRYPTO)$"),
    _subject: str = Depends(current_subject),
) -> dict:
    scanner = request.app.state.universe_scanner
    scanner_failed_pages = 0
    try:
        items = (
            await scanner.scan_crypto(None)
            if market == "CRYPTO"
            else await scanner.scan_india_tradingview(None)
        )
    except (
        RuntimeError, ValueError, httpx.HTTPError, aiohttp.ClientError,
        asyncio.TimeoutError, OSError,
    ) as exc:
        raise HTTPException(status_code=502, detail="Market scan is unavailable") from exc
    if market == "INDIA":
        scanner_failed_pages = int(
            getattr(scanner, "last_india_scan_failed_pages", 0) or 0
        )
    scanned_count = len(items)
    gc.collect()
    eligible_count = sum(1 for item in items if item.get("eligible") is True)
    nse_scanned = sum(1 for item in items if item.get("exchange") == "NSE")
    bse_scanned = sum(1 for item in items if item.get("exchange") == "BSE")
    if eligibleOnly:
        items = [item for item in items if item.get("eligible") is True]
    start = (page - 1) * pageSize
    selected = items[start:start + pageSize]
    normalized_items = []
    for item in selected:
        order_key = str(item.get("symbol") or "").upper()
        item_exchange = str(item.get("exchange") or ("COINDCX" if market == "CRYPTO" else "NSE")).upper()
        is_crypto = market == "CRYPTO"
        yahoo_symbol = item.get("yahoo_symbol") or (
            f"{order_key[:-4]}-USD" if is_crypto
            else "^NSEI" if order_key == "NIFTY"
            else "^NSEBANK" if order_key == "BANKNIFTY"
            else "^BSESN" if order_key == "SENSEX"
            else "^BSEBANK" if order_key == "BANKEX"
            else f"{order_key}.BO" if item_exchange == "BSE"
            else f"{order_key}.NS"
        )
        normalized_items.append({
            **item,
            "id": item.get("id") or f"scan_{item_exchange.lower()}_{order_key.lower()}",
            "orderKey": item.get("orderKey") or order_key,
            "symbol": f"{item_exchange}:{order_key}",
            "exchange": item_exchange,
            "yahooSymbol": yahoo_symbol,
            "category": "crypto" if is_crypto else "indian",
        })
    coverage = await instrument_catalogue.coverage()
    counts = coverage["catalogueCounts"]
    indian_catalogue_count = counts.get("NSE", 0) + counts.get("BSE", 0)
    fallback_candidates = any(
        item.get("data_source") == "STATIC_CANDIDATE_QUEUE"
        for item in selected
    )
    return {
        "success": True,
        "items": normalized_items,
        "page": page,
        "pageSize": pageSize,
        "total": len(items),
        "totalPages": max(1, math.ceil(len(items) / pageSize)),
        "universeCount": scanned_count,
        "scanned_count": scanned_count,
        "expectedUniverse": scanned_count if market == "CRYPTO" else max(scanned_count, indian_catalogue_count),
        "discovered": scanned_count,
        "baselineScanned": scanned_count,
        "failedCount": scanner_failed_pages,
        "eligibleCount": eligible_count,
        "coverageGap": max(0, indian_catalogue_count - scanned_count) if market == "INDIA" else 0,
        "nseCount": nse_scanned,
        "bseCount": bse_scanned,
        "nseUniverseCount": counts.get("NSE", 0),
        "bseUniverseCount": counts.get("BSE", 0),
        "cryptoCount": scanned_count if market == "CRYPTO" else 0,
        "catalogueSize": coverage["catalogueSize"],
        "catalogueCounts": counts,
        "catalogueStatus": coverage["catalogueStatus"],
        "source": (
            "STATIC_SEED_CANDIDATES"
            if fallback_candidates
            else "TRADINGVIEW_INDIA_FULL"
            if market == "INDIA"
            else "BINANCE_24HR_FULL"
        ),
    }
