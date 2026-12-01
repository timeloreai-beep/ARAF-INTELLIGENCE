import asyncio
import logging
import math
from datetime import datetime, timezone
from typing import Set

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect, Query
from fastapi.responses import JSONResponse

from ..dependencies import current_subject
from ..services.price_feeds import get_price_feed_manager, PriceTick

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/feeds", tags=["feeds"])

_BINANCE_INTERVALS = {"1m", "5m", "15m", "1h", "1d"}
_YAHOO_INTERVALS = {"1m", "2m", "5m", "15m", "30m", "60m", "1d"}


@router.get("/candles")
async def historical_candles(
    symbol: str = Query(min_length=1, max_length=40),
    timeframe: str = Query(default="15m", max_length=8),
    range_: str = Query(default="5d", alias="range", max_length=8),
    exchange: str = Query(default="", max_length=8),
    yahoo_symbol: str = Query(default="", alias="yahooSymbol", max_length=40),
    _subject: str = Depends(current_subject),
) -> dict:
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
            async with httpx.AsyncClient(timeout=httpx.Timeout(12)) as client:
                response = await client.get(
                    "https://api.binance.com/api/v3/klines",
                    params={"symbol": symbol, "interval": interval, "limit": 500},
                )
                response.raise_for_status()
            rows = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Binance candle request failed for %s: %s", symbol, type(exc).__name__)
            raise HTTPException(status_code=502, detail="Binance candles are unavailable") from exc

        if not isinstance(rows, list):
            raise HTTPException(status_code=502, detail="Binance returned an invalid candle response")
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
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
        return {"success": True, "source": "BINANCE_REST", "candles": candles}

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
        from .terminal import _yahoo_chart, _validate_symbol

        _, candles = await _yahoo_chart(_validate_symbol(yahoo_ticker), interval, period)
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        logger.warning("Yahoo candle request failed for %s: %s", symbol, type(exc).__name__)
        raise HTTPException(status_code=502, detail="Historical market candles are unavailable") from exc
    return {"success": True, "source": "YAHOO_DELAYED", "candles": candles}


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