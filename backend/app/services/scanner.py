from __future__ import annotations

import asyncio
import gc
from datetime import datetime, timezone
import logging
import math
import time

import httpx
from contextlib import asynccontextmanager

logger = logging.getLogger(__name__)

UNIVERSE_SCAN_TIMEOUT_SECONDS = 15
_BINANCE_TICKER_24HR_URL = "https://data-api.binance.vision/api/v3/ticker/24hr"
_COINDCX_TICKER_URL = "https://api.coindcx.com/exchange/ticker"
_BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Accept": "application/json",
}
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
    MGL GMRINFRA MCX AARTIIND ABBOTINDIA ACC ACE AIAENG ALKEM APOLLOTYRE
    ASHOKLEY BALKRISIND BALRAMCHIN BATAINDIA BERGEPAINT BHARATFORG BIOCON
    BLUEDART CANFINHOME CDSL CESC CGPOWER COFORGE COROMANDEL CROMPTON DEEPAKNTR
    DIXON ESCORTS EXIDEIND FORTIS GICRE GLENMARK GODREJIND GUJGASLTD HDFCAMC
    HINDPETRO ICICIGI IDBI IEX INDIANB INDIAMART IRCON JSWENERGY KEI KPITTECH
    LAURUSLABS LTF M&MFIN MRPL OBEROIRLTY OFSS POLYCAB PRESTIGE SJVN SONACOMS
    SUNTV SUPREMEIND TATACOMM TATAINVEST TATATECH TORNTPOWER UCOBANK UJJIVANSFB
    VBL ZYDUSLIFE 360ONE APARINDS APLAPOLLO BDL CIEINDIA CUMMINSIND HINDCOPPER
    JUBLFOOD MANKIND MAXHEALTH METROPOLIS MFSL OLECTRA PEL PHOENIXLTD RAMCOCEM
    SOLARINDS TATACHEM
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
    def __init__(
        self,
        concurrency: int = 40,
        *,
        http_client: httpx.AsyncClient | None = None,
        request_semaphore: asyncio.Semaphore | None = None,
    ) -> None:
        self.concurrency = concurrency
        self.http_client = http_client
        self.request_semaphore = request_semaphore
        self._universe_cache: dict[str, tuple[float, list[dict]]] = {}
        self.last_india_scan_failed_pages = 0

    @asynccontextmanager
    async def _client(self):
        if self.http_client is not None:
            yield self.http_client
            return
        async with httpx.AsyncClient(timeout=httpx.Timeout(15)) as client:
            yield client

    async def _request_json(self, method: str, url: str, **kwargs):
        async with self._client() as client:
            if self.request_semaphore is None:
                response = await getattr(client, method)(url, **kwargs)
            else:
                async with self.request_semaphore:
                    response = await getattr(client, method)(url, **kwargs)
            response.raise_for_status()
            return response.json()

    async def scan_india_tradingview(self, max_items: int | None = None) -> list[dict]:
        try:
            return await asyncio.wait_for(
                self._scan_india_tradingview(max_items),
                timeout=UNIVERSE_SCAN_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "TradingView India universe scan timed out after %s seconds; using seeded candidate universe",
                UNIVERSE_SCAN_TIMEOUT_SECONDS,
            )
            self.last_india_scan_failed_pages = 1
            universe = _fallback_india_universe(max_items)
            cache_key = f"india:{max_items if max_items is not None else 'full'}"
            self._universe_cache[cache_key] = (time.monotonic(), universe)
            return [dict(item) for item in universe]

    async def _scan_india_tradingview(self, max_items: int | None = None) -> list[dict]:
        if max_items is not None and max_items < 1:
            raise ValueError("max_items must be positive or None")
        cache_key = f"india:{max_items if max_items is not None else 'full'}"
        cached = self._universe_cache.get(cache_key)
        cache_ttl = 5 if self.last_india_scan_failed_pages else 60
        if cached and time.monotonic() - cached[0] < cache_ttl:
            return [dict(item) for item in cached[1]]
        all_items: list[dict] = []
        seen_instruments: set[tuple[str, str]] = set()
        provider_total: int | None = None
        failed_pages = 0
        try:
            chunk = 100
            page_concurrency = max(1, min(self.concurrency, 10))

            async def fetch_page(start: int, end: int) -> dict:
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
                last_error: Exception | None = None
                for attempt in range(3):
                    try:
                        data = await self._request_json(
                            "post",
                            "https://scanner.tradingview.com/india/scan",
                            json=payload,
                            timeout=8,
                        )
                        if not isinstance(data, dict) or not isinstance(data.get("data"), list):
                            raise ValueError("TradingView returned an invalid scanner response")
                        return data
                    except (
                        httpx.HTTPError,
                        asyncio.TimeoutError,
                        RuntimeError,
                        ValueError,
                        TypeError,
                        OSError,
                    ) as exc:
                        last_error = exc
                        if attempt < 2:
                            await asyncio.sleep(0.1 * (attempt + 1))
                if last_error is None:
                    raise RuntimeError("TradingView scanner page failed without an error")
                raise last_error

            def add_page(data: dict) -> tuple[int, int]:
                nonlocal provider_total
                try:
                    advertised_total = int(data.get("totalCount"))
                except (TypeError, ValueError):
                    advertised_total = 0
                if advertised_total > 0:
                    provider_total = advertised_total
                rows = data["data"]
                page_added = 0
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    values = row.get("d", [])
                    if not isinstance(values, list) or len(values) < 14:
                        continue
                    ticker = str(row.get("s", "")).upper()
                    exchange = str(values[2] or ("BSE" if ticker.startswith("BSE:") else "NSE")).upper()
                    symbol = str(values[0] or ticker.split(":")[-1]).upper()
                    if not symbol:
                        continue
                    key = (exchange, symbol)
                    if key in seen_instruments:
                        continue
                    seen_instruments.add(key)
                    page_added += 1
                    price = self._finite_number(values[3])
                    volume = self._finite_number(values[5])
                    all_items.append({
                        "symbol": symbol,
                        "exchange": exchange,
                        "name": str(values[1] or symbol),
                        "price": price,
                        "change_pct": self._finite_number(values[4]),
                        "volume": volume,
                        "rvol": values[6],
                        "atr": values[7],
                        "rsi": values[8],
                        "sector": str(values[11] or "Unclassified"),
                        "high": self._finite_number(values[12]) or price,
                        "low": self._finite_number(values[13]) or price,
                    })
                return len(rows), page_added

            first_end = min(chunk, max_items) if max_items is not None else chunk
            first_page = await fetch_page(0, first_end)
            first_count, _ = add_page(first_page)
            start = first_end
            stop = first_count == 0
            if provider_total is None and first_count < first_end:
                stop = True

            while not stop and (max_items is None or start < max_items):
                page_limit = min(provider_total, max_items) if (
                    provider_total is not None and max_items is not None
                ) else provider_total if provider_total is not None else max_items
                if page_limit is not None:
                    remaining = page_limit - start
                    if remaining <= 0:
                        break
                    page_count = min(page_concurrency, math.ceil(remaining / chunk))
                else:
                    page_count = page_concurrency
                starts = [start + index * chunk for index in range(page_count)]
                ends = [
                    min(page_start + chunk, page_limit)
                    if page_limit is not None
                    else page_start + chunk
                    for page_start in starts
                ]
                pages = await asyncio.gather(
                    *(
                        fetch_page(page_start, page_end)
                        for page_start, page_end in zip(starts, ends)
                    ),
                    return_exceptions=True,
                )
                for data, page_start, page_end in zip(pages, starts, ends):
                    if isinstance(data, asyncio.CancelledError):
                        raise data
                    if isinstance(data, Exception):
                        failed_pages += 1
                        logger.warning(
                            "TradingView India page %s-%s failed after retries: %s",
                            page_start,
                            page_end - 1,
                            type(data).__name__,
                        )
                        continue
                    page_count_received, _ = add_page(data)
                    if page_count_received == 0:
                        stop = True
                    if provider_total is None and page_count_received < page_end - page_start:
                        stop = True
                start = starts[-1] + chunk
                if provider_total is not None and start >= provider_total:
                    break
        except (
            httpx.HTTPError,
            asyncio.TimeoutError,
            RuntimeError,
            ValueError,
            TypeError,
            OSError,
        ) as exc:
            failed_pages += 1
            logger.warning(
                "TradingView India scan unavailable; using seeded candidate universe: %s",
                type(exc).__name__,
            )
            if not all_items:
                all_items = _fallback_india_universe(max_items)
        if all_items and all(
            item.get("data_source") == "STATIC_CANDIDATE_QUEUE"
            for item in all_items
        ):
            failed_pages = 0
        self.last_india_scan_failed_pages = failed_pages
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
        try:
            return await asyncio.wait_for(
                self._scan_crypto(limit),
                timeout=UNIVERSE_SCAN_TIMEOUT_SECONDS,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "Crypto universe scan timed out after %s seconds; using seeded candidate universe",
                UNIVERSE_SCAN_TIMEOUT_SECONDS,
            )
            universe = _fallback_crypto_universe(limit)
            self._universe_cache[f"crypto:{limit}"] = (time.monotonic(), universe)
            return [dict(item) for item in universe]

    async def _scan_crypto(self, limit: int | None = None) -> list[dict]:
        cache_key = f"crypto:{limit}"
        cached = self._universe_cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < 30:
            return [dict(item) for item in cached[1]]

        providers = (
            ("binance", self._scan_crypto_binance),
            ("coindcx", self._scan_crypto_coindcx),
            ("coinpaprika", self._scan_crypto_coinpaprika),
        )
        last_error: Exception | None = None
        for name, fetch in providers:
            try:
                universe = await fetch(limit)
                if not isinstance(universe, list):
                    raise TypeError("Crypto scanner provider returned a non-list result")
                universe = [dict(item) for item in universe if isinstance(item, dict)]
                if not universe:
                    logger.warning("Crypto scanner provider %s returned no usable markets", name)
                    continue
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "Crypto scanner provider %s failed; trying next provider (%s)",
                    name,
                    type(exc).__name__,
                )
                continue
            self._universe_cache[cache_key] = (time.monotonic(), universe)
            return [dict(item) for item in universe]

        if cached:
            logger.warning(
                "Crypto providers failed; returning cached market universe (%s)",
                type(last_error).__name__ if last_error else "empty provider responses",
            )
            return [dict(item) for item in cached[1]]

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
        rows = await self._request_json(
            "get",
            _BINANCE_TICKER_24HR_URL,
            headers=_BINANCE_HEADERS,
            timeout=15,
        )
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

    async def _scan_crypto_coindcx(self, limit: int | None) -> list[dict]:
        rows = await self._request_json(
            "get",
            _COINDCX_TICKER_URL,
            headers=_BROWSER_HEADERS,
            timeout=15,
        )
        if not isinstance(rows, list):
            raise ValueError("CoinDCX returned an invalid crypto ticker payload")
        items = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            symbol = str(row.get("market") or row.get("symbol") or "").upper()
            symbol = symbol.replace("B-", "").replace("-", "").replace("_", "")
            if not symbol.endswith("USDT"):
                continue
            price = self._positive_number(row.get("last_price"))
            volume = self._finite_number(row.get("volume"))
            turnover = price * volume
            if price is None or volume <= 0 or not math.isfinite(turnover):
                continue
            if any(token in symbol for token in ("UPUSDT", "DOWNUSDT", "BEARUSDT", "BULLUSDT")):
                continue
            items.append({
                "symbol": symbol,
                "exchange": "COINDCX",
                "price": price,
                "high": self._positive_number(row.get("high")) or price,
                "low": self._positive_number(row.get("low")) or price,
                "change_pct": self._finite_number(row.get("change_24_hour")),
                "volume": volume,
                "turnover": turnover,
                "eligible": turnover >= 5_000_000,
                "data_source": "coindcx",
            })
        items.sort(key=lambda item: float(item["turnover"]), reverse=True)
        return items if limit is None else items[:limit]

    async def _scan_crypto_coinpaprika(self, limit: int | None) -> list[dict]:
        rows = await self._request_json(
            "get",
            "https://api.coinpaprika.com/v1/tickers",
            params={"quotes": "USD"},
            timeout=15,
        )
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
        payload = await self._request_json(
            "get",
            "https://public.coindcx.com/market_data/candles",
            params={
                "pair": pair,
                "interval": request_interval,
                "startTime": start_time,
                "endTime": end_time,
            },
            headers=_BROWSER_HEADERS,
            timeout=12,
        )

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
