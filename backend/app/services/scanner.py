from __future__ import annotations

import asyncio
import gc
from datetime import datetime, timezone
import logging
import math
import time

import aiohttp

logger = logging.getLogger(__name__)

_BINANCE_TICKER_24HR_URL = "https://data-api.binance.vision/api/v3/ticker/24hr"
_NSE_FALLBACK_SYMBOLS = tuple(
    """
    RELIANCE TCS HDFCBANK ICICIBANK INFY SBIN BHARTIARTL ITC LT AXISBANK
    KOTAKBANK HINDUNILVR BAJFINANCE MARUTI SUNPHARMA TATAMOTORS TATASTEEL
    NTPC POWERGRID ONGC COALINDIA M&M ULTRACEMCO TITAN JSWSTEEL ADANIENT
    ADANIPORTS HCLTECH WIPRO TECHM ASIANPAINT NESTLEIND INDUSINDBK BAJAJFINSV
    GRASIM EICHERMOT DIVISLAB DRREDDY CIPLA APOLLOHOSP SBILIFE HDFCLIFE
    TATACONSUM BEL TRENT SHRIRAMFIN JIOFIN LTIM HEROMOTOCO BPCL BRITANNIA
    HINDALCO IOC UPL ADANIGREEN ADANIPOWER CHOLAFIN DLF PERSISTENT ICICIPRULI
    AMBUJACEM PIDILITIND GODREJCP DABUR INDIGO NAUKRI IRCTC ZOMATO PAYTM
    TATAPOWER PFC RECLTD CANBK UNIONBANK BANKBARODA IDFCFIRSTB FEDERALBNK
    BANDHANBNK YESBANK SUZLON VEDL SAIL NMDC BHEL HAL BOSCHLTD MOTHERSON
    TVSMOTOR BAJAJ-AUTO CONCOR GAIL PETRONET LUPIN AUROPHARMA MAXHEALTH
    LALPATHLAB SRF INDUSTOWER IDEA PNB MUTHOOTFIN MANAPPURAM ASTRAL POLYCAB
    CUMMINSIND SIEMENS ABB HAVELLS VOLTAS PAGEIND COLPAL MARICO TATACHEM PIIND
    LICI SBICARD RBLBANK AUBANK JINDALSTEL BANKINDIA IREDA RVNL IRFC NHPC OIL
    MGL GMRINFRA MCX
    """.split()
)
_BSE_FALLBACK_SYMBOLS = (
    "MRF", "SUZLON", "TATAELXSI", "HINDCOPPER",
    "JUBLFOOD", "TRIDENT", "CROMPTON", "BATAINDIA", "ZEEL", "RECLTD",
    "INDHOTEL", "VOLTAS", "BSE", "MCX", "CANBK", "PNB", "NMDC", "SAIL",
)
_INDIA_INDEXES = (
    ("NIFTY", "NSE", "^NSEI", "Nifty 50"),
    ("BANKNIFTY", "NSE", "^NSEBANK", "Nifty Bank"),
    ("FINNIFTY", "NSE", "^CNXFINANCE", "Nifty Financial Services"),
    ("MIDCPNIFTY", "NSE", "^NSEMDCP50", "Nifty Midcap Select"),
    ("SENSEX", "BSE", "^BSESN", "BSE Sensex"),
    ("BANKEX", "BSE", "^BSEBANK", "BSE Bankex"),
)
_CRYPTO_FALLBACK_SYMBOLS = tuple(
    """
    BTCUSDT ETHUSDT SOLUSDT BNBUSDT XRPUSDT DOGEUSDT ADAUSDT TRXUSDT
    AVAXUSDT LINKUSDT DOTUSDT BCHUSDT LTCUSDT UNIUSDT NEARUSDT APTUSDT
    ICPUSDT FILUSDT ETCUSDT XLMUSDT ATOMUSDT INJUSDT SUIUSDT ARBUSDT
    OPUSDT TIAUSDT FETUSDT RENDERUSDT AAVEUSDT MKRUSDT PEPEUSDT SHIBUSDT
    TONUSDT XMRUSDT HBARUSDT VETUSDT ALGOUSDT EOSUSDT SEIUSDT IMXUSDT
    GRTUSDT QNTUSDT RUNEUSDT MANAUSDT SANDUSDT AXSUSDT CRVUSDT LDOUSDT
    PENDLEUSDT WLDUSDT JUPUSDT PYTHUSDT
    """.split()
)


def _fallback_india_universe(max_items: int | None) -> list[dict]:
    items = [
        {
            "symbol": symbol,
            "exchange": "NSE",
            "name": symbol,
            "price": 0.0,
            "change_pct": 0.0,
            "volume": 0.0,
            "rvol": None,
            "atr": None,
            "sector": "Liquid NSE candidate",
            "high": 0.0,
            "low": 0.0,
            "eligible": True,
            "data_source": "STATIC_CANDIDATE_QUEUE",
        }
        for symbol in dict.fromkeys(_NSE_FALLBACK_SYMBOLS)
    ]
    items.extend(
        {
            "symbol": symbol,
            "exchange": "BSE",
            "name": symbol,
            "price": 0.0,
            "change_pct": 0.0,
            "volume": 0.0,
            "rvol": None,
            "atr": None,
            "sector": "Liquid BSE candidate",
            "high": 0.0,
            "low": 0.0,
            "eligible": True,
            "data_source": "STATIC_CANDIDATE_QUEUE",
        }
        for symbol in _BSE_FALLBACK_SYMBOLS
    )
    for symbol, exchange, yahoo_symbol, name in _INDIA_INDEXES:
        items.append({
            "symbol": symbol,
            "exchange": exchange,
            "name": name,
            "yahoo_symbol": yahoo_symbol,
            "price": 0.0,
            "change_pct": 0.0,
            "volume": 0.0,
            "rvol": None,
            "atr": None,
            "sector": "Index",
            "high": 0.0,
            "low": 0.0,
            "eligible": True,
            "asset_class": "index",
            "data_source": "STATIC_CANDIDATE_QUEUE",
        })
    return items if max_items is None else items[:max_items]


def _fallback_crypto_universe(limit: int | None) -> list[dict]:
    items = [
        {
            "symbol": symbol,
            "exchange": "COINDCX",
            "price": 0.0,
            "high": 0.0,
            "low": 0.0,
            "change_pct": 0.0,
            "volume": 0.0,
            "turnover": 0.0,
            "eligible": True,
            "data_source": "STATIC_CANDIDATE_QUEUE",
        }
        for symbol in _CRYPTO_FALLBACK_SYMBOLS
    ]
    return items if limit is None else items[:limit]


class UniverseScanner:
    def __init__(self, concurrency: int = 40) -> None:
        self.concurrency = concurrency
        self._universe_cache: dict[str, tuple[float, list[dict]]] = {}

    async def scan_india_tradingview(self, max_items: int | None = None) -> list[dict]:
        if max_items is not None and max_items < 1:
            raise ValueError("max_items must be positive or None")
        cache_key = f"india:{max_items if max_items is not None else 'full'}"
        cached = self._universe_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < 60:
            return [dict(item) for item in cached[1]]
        all_items: list[dict] = []
        seen_instruments: set[tuple[str, str]] = set()
        provider_total: int | None = None
        try:
            async with aiohttp.ClientSession() as session:
                chunk = 500
                start = 0
                while max_items is None or start < max_items:
                    end = start + chunk
                    if max_items is not None:
                        end = min(end, max_items)
                    payload = {
                        "filter": [{"left": "exchange", "operation": "in_range", "right": ["NSE", "BSE"]}],
                        "options": {"lang": "en"},
                        "markets": ["india"],
                        "symbols": {"query": {"types": ["stock"]}, "tickers": []},
                        "columns": [
                            "name", "description", "exchange", "close", "change", "volume",
                            "relative_volume_10d_calc", "ATR", "RSI", "EMA20", "EMA50",
                            "sector", "high", "low"
                        ],
                        "sort": {"sortBy": "volume", "sortOrder": "desc"},
                        "range": [start, end - 1],
                    }
                    async with session.post(
                        "https://scanner.tradingview.com/india/scan",
                        json=payload,
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as response:
                        if response.status != 200:
                            raise RuntimeError(
                                f"TradingView scanner returned HTTP {response.status}"
                            )
                        data = await response.json()
                    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                        raise ValueError("TradingView returned an invalid scanner response")
                    try:
                        advertised_total = int(data.get("totalCount"))
                    except (TypeError, ValueError):
                        advertised_total = 0
                    if advertised_total > 0:
                        provider_total = advertised_total
                    rows = data["data"]
                    if not rows:
                        break
                    page_added = 0
                    for row in rows:
                        values = row.get("d", [])
                        if len(values) < 14:
                            continue
                        ticker = str(row.get("s", "")).upper()
                        exchange = str(values[2] or ("BSE" if ticker.startswith("BSE:") else "NSE")).upper()
                        symbol = str(values[0] or ticker.split(":")[-1]).upper()
                        key = (exchange, symbol)
                        if key in seen_instruments:
                            continue
                        seen_instruments.add(key)
                        page_added += 1
                        price = float(values[3] or 0)
                        volume = float(values[5] or 0)
                        all_items.append({
                            "symbol": symbol,
                            "exchange": exchange,
                            "name": str(values[1] or symbol),
                            "price": price,
                            "change_pct": float(values[4] or 0),
                            "volume": volume,
                            "rvol": values[6],
                            "atr": values[7],
                            "rsi": values[8],
                            "sector": str(values[11] or "Unclassified"),
                            "high": float(values[12] or price),
                            "low": float(values[13] or price),
                        })
                    start = end
                    if page_added == 0:
                        break
                    if provider_total is not None and start >= provider_total:
                        break
                    if provider_total is None and len(rows) < chunk:
                        break
        except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError, ValueError, OSError) as exc:
            logger.warning(
                "TradingView India scan unavailable; using seeded candidate universe: %s",
                type(exc).__name__,
            )
            all_items = _fallback_india_universe(max_items)
        if not all_items:
            all_items = _fallback_india_universe(max_items)
        for item in all_items:
            if item.get("data_source") == "STATIC_CANDIDATE_QUEUE":
                continue
            if item["price"] <= 0 or item["volume"] < 25000:
                item["eligible"] = False
                item["skip_reason"] = "INVALID_PRICE_OR_LIQUIDITY"
            else:
                item["eligible"] = True
        universe = all_items
        self._universe_cache[cache_key] = (time.monotonic(), universe)
        return [dict(item) for item in universe]

    async def scan_crypto(self, limit: int | None = None) -> list[dict]:
        cache_key = f"crypto:{limit}"
        cached = self._universe_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < 30:
            return [dict(item) for item in cached[1]]

        providers = (
            ("binance", self._scan_crypto_binance),
            ("coingecko", self._scan_crypto_coingecko),
            ("coinpaprika", self._scan_crypto_coinpaprika),
        )
        last_error: Exception | None = None
        for name, fetch in providers:
            try:
                universe = await fetch(limit)
            except (aiohttp.ClientError, asyncio.TimeoutError, TypeError, ValueError) as exc:
                last_error = exc
                logger.warning("Crypto scanner provider %s failed: %s", name, exc)
                continue
            if not universe:
                logger.warning("Crypto scanner provider %s returned no usable markets", name)
                continue
            self._universe_cache[cache_key] = (time.monotonic(), universe)
            return [dict(item) for item in universe]

        logger.warning(
            "All public crypto ticker providers failed; using seeded candidate universe: %s",
            type(last_error).__name__ if last_error else "empty provider responses",
        )
        universe = _fallback_crypto_universe(limit)
        self._universe_cache[cache_key] = (time.monotonic(), universe)
        gc.collect()
        return [dict(item) for item in universe]

    async def scan_crypto_binance(self, limit: int | None = None) -> list[dict]:
        return await self.scan_crypto(limit)

    async def _scan_crypto_binance(self, limit: int | None) -> list[dict]:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                _BINANCE_TICKER_24HR_URL,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as response:
                response.raise_for_status()
                rows = await response.json()
        if not isinstance(rows, list):
            raise ValueError("Binance returned an invalid crypto ticker payload")
        items = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            symbol = str(row.get("symbol", "")).upper()
            if not symbol:
                continue
            price = self._positive_number(row.get("lastPrice"))
            if price is None:
                continue
            quote_volume = self._finite_number(row.get("quoteVolume"))
            leveraged_token = any(
                suffix in symbol
                for suffix in ("UPUSDT", "DOWNUSDT", "BEARUSDT", "BULLUSDT")
            )
            items.append({
                "symbol": symbol,
                "exchange": "COINDCX" if symbol.endswith("USDT") else "BINANCE",
                "price": price,
                "high": self._positive_number(row.get("highPrice")) or price,
                "low": self._positive_number(row.get("lowPrice")) or price,
                "change_pct": self._finite_number(row.get("priceChangePercent")),
                "volume": self._finite_number(row.get("volume")),
                "turnover": quote_volume,
                "eligible": (
                    symbol.endswith("USDT")
                    and not leveraged_token
                    and quote_volume >= 5_000_000
                ),
                "data_source": "binance",
            })
        items.sort(key=lambda item: float(item["turnover"]), reverse=True)
        return items if limit is None else items[:limit]

    async def _scan_crypto_coingecko(self, limit: int | None) -> list[dict]:
        page_size = 250 if limit is None else min(max(limit, 1), 250)
        rows = []
        async with aiohttp.ClientSession() as session:
            page = 1
            while True:
                async with session.get(
                    "https://api.coingecko.com/api/v3/coins/markets",
                    params={
                        "vs_currency": "usd",
                        "order": "market_cap_desc",
                        "per_page": page_size,
                        "page": page,
                        "sparkline": "false",
                        "price_change_percentage": "24h",
                    },
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as response:
                    response.raise_for_status()
                    page_rows = await response.json()
                if not isinstance(page_rows, list):
                    raise ValueError("CoinGecko returned an invalid crypto market payload")
                rows.extend(page_rows)
                if limit is not None or len(page_rows) < page_size:
                    break
                page += 1
        if not isinstance(rows, list):
            raise ValueError("CoinGecko returned an invalid crypto market payload")

        items = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            base_symbol = str(row.get("symbol", "")).upper()
            symbol = f"{base_symbol}USDT"
            price = self._positive_number(row.get("current_price"))
            turnover = self._positive_number(row.get("total_volume"))
            if not base_symbol or price is None or turnover is None:
                continue
            if any(token in symbol for token in ("UPUSDT", "DOWNUSDT", "BEARUSDT", "BULLUSDT")):
                continue
            items.append({
                "symbol": symbol,
                "exchange": "COINDCX",
                "price": price,
                "high": self._positive_number(row.get("high_24h")) or price,
                "low": self._positive_number(row.get("low_24h")) or price,
                "change_pct": self._finite_number(
                    row.get("price_change_percentage_24h")
                ),
                "volume": turnover / price,
                "turnover": turnover,
                "eligible": turnover >= 5_000_000,
                "data_source": "coingecko",
            })
        items.sort(key=lambda item: float(item["turnover"]), reverse=True)
        return items if limit is None else items[:limit]

    async def _scan_crypto_coinpaprika(self, limit: int | None) -> list[dict]:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                "https://api.coinpaprika.com/v1/tickers",
                params={"quotes": "USD"},
                timeout=aiohttp.ClientTimeout(total=15),
            ) as response:
                response.raise_for_status()
                rows = await response.json()
        if not isinstance(rows, list):
            raise ValueError("Coinpaprika returned an invalid crypto ticker payload")

        items = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            base_symbol = str(row.get("symbol", "")).upper()
            symbol = f"{base_symbol}USDT"
            quotes = row.get("quotes")
            usd = quotes.get("USD") or {} if isinstance(quotes, dict) else {}
            if not isinstance(usd, dict):
                continue
            price = self._positive_number(usd.get("price"))
            turnover = self._positive_number(usd.get("volume_24h"))
            if not base_symbol or price is None or turnover is None:
                continue
            if any(token in symbol for token in ("UPUSDT", "DOWNUSDT", "BEARUSDT", "BULLUSDT")):
                continue
            items.append({
                "symbol": symbol,
                "exchange": "COINDCX",
                "price": price,
                "high": price,
                "low": price,
                "change_pct": self._finite_number(usd.get("percent_change_24h")),
                "volume": turnover / price,
                "turnover": turnover,
                "eligible": turnover >= 5_000_000,
                "data_source": "coinpaprika",
            })
        items.sort(key=lambda item: float(item["turnover"]), reverse=True)
        return items if limit is None else items[:limit]

    @staticmethod
    def _positive_number(value) -> float | None:
        number = UniverseScanner._finite_number(value)
        return number if number > 0 else None

    @staticmethod
    def _finite_number(value) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return 0.0
        return number if math.isfinite(number) else 0.0

    async def get_crypto_closed_candles(
        self,
        symbol: str,
        *,
        interval: str = "15m",
        limit: int = 120,
    ) -> list[dict]:
        interval_ms = {
            "1m": 60_000,
            "5m": 300_000,
            "15m": 900_000,
            "1h": 3_600_000,
            "1d": 86_400_000,
        }.get(interval)
        if interval_ms is None:
            raise ValueError("Unsupported crypto candle interval")
        symbol = symbol.upper().replace("B-", "").replace("_", "").replace("-", "")
        if not symbol.endswith("USDT") or not symbol.isalnum():
            raise ValueError("A CoinDCX USDT symbol is required")
        count = min(max(limit, 16), 200 if interval == "5m" else 500)
        end_time = int(datetime.now(timezone.utc).timestamp() * 1000)
        pair = f"B-{symbol[:-4]}_USDT"
        request_interval = "1m" if interval == "5m" else interval
        request_interval_ms = 60_000 if interval == "5m" else interval_ms
        start_time = end_time - interval_ms * count
        if interval == "5m":
            start_time = (end_time // interval_ms) * interval_ms - interval_ms * count
        async with aiohttp.ClientSession() as session:
            async with session.get(
                "https://public.coindcx.com/market_data/candles",
                params={
                    "pair": pair,
                    "interval": request_interval,
                    "startTime": start_time,
                    "endTime": end_time,
                },
                timeout=aiohttp.ClientTimeout(total=12),
            ) as response:
                response.raise_for_status()
                payload = await response.json()

        rows = payload.get("data", payload.get("candles")) if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise ValueError("CoinDCX returned an invalid candle response")

        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        candles = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                timestamp = int(row["time"])
                values = [
                    float(row[key])
                    for key in ("open", "high", "low", "close", "volume")
                ]
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("CoinDCX returned an invalid candle row") from exc
            close_time = timestamp + request_interval_ms - 1
            if close_time >= now_ms:
                continue
            open_price, high, low, close, volume = values
            if (
                not all(math.isfinite(value) for value in values)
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
        candles.sort(key=lambda candle: candle["time"])
        if interval == "5m":
            grouped: dict[int, list[dict]] = {}
            for candle in candles:
                bucket = candle["time"] // interval_ms * interval_ms
                grouped.setdefault(bucket, []).append(candle)
            candles = []
            for bucket, minute_bars in sorted(grouped.items()):
                minute_bars.sort(key=lambda candle: candle["time"])
                expected_times = [bucket + minute * request_interval_ms for minute in range(5)]
                if [bar["time"] for bar in minute_bars] != expected_times:
                    continue
                candles.append({
                    "time": bucket,
                    "close_time": bucket + interval_ms - 1,
                    "open": minute_bars[0]["open"],
                    "high": max(bar["high"] for bar in minute_bars),
                    "low": min(bar["low"] for bar in minute_bars),
                    "close": minute_bars[-1]["close"],
                    "volume": sum(bar["volume"] for bar in minute_bars),
                    "is_closed": True,
                })
        return candles[-count:]
