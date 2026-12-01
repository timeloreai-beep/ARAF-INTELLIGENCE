from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import httpx

from ..brokers.shoonya import ShoonyaAdapter

logger = logging.getLogger(__name__)

_FALLBACK_INSTRUMENTS = (
    ("NIFTY", "NSE", "Nifty 50", "NIFTY", "", "index"),
    ("BANKNIFTY", "NSE", "Nifty Bank", "BANKNIFTY", "", "index"),
    ("SENSEX", "BSE", "BSE Sensex", "SENSEX", "", "index"),
    ("MRF", "NSE", "MRF Limited", "MRF", "", "indian"),
    ("SBIN", "NSE", "State Bank of India", "SBIN", "", "indian"),
    ("RELIANCE", "NSE", "Reliance Industries", "RELIANCE", "", "indian"),
    ("BTCUSDT", "BINANCE", "Bitcoin / USDT", "BTCUSDT", "", "crypto"),
    ("ETHUSDT", "BINANCE", "Ethereum / USDT", "ETHUSDT", "", "crypto"),
    ("SOLUSDT", "BINANCE", "Solana / USDT", "SOLUSDT", "", "crypto"),
    ("BTCUSDT", "COINDCX", "Bitcoin / USDT", "BTCUSDT", "", "crypto"),
    ("ETHUSDT", "COINDCX", "Ethereum / USDT", "ETHUSDT", "", "crypto"),
    ("SOLUSDT", "COINDCX", "Solana / USDT", "SOLUSDT", "", "crypto"),
)
_INDEX_YAHOO_SYMBOLS = {
    "NIFTY": "^NSEI",
    "BANKNIFTY": "^NSEBANK",
    "SENSEX": "^BSESN",
}


def _value(lowered: dict[str, Any], *names: str) -> str:
    for name in names:
        value = lowered.get(name.lower())
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


class InstrumentCatalogue:
    """Cached compact index for public broker and crypto exchange catalogues."""

    TTL_SECONDS = 900
    BINANCE_INFO_URL = "https://data-api.binance.vision/api/v3/exchangeInfo"
    COINDCX_MARKETS_URL = "https://api.coindcx.com/exchange/v1/markets_details"

    def __init__(self) -> None:
        self._records = list(dict.fromkeys(_FALLBACK_INSTRUMENTS))
        self._counts: dict[str, int] = {"fallback": len(self._records)}
        self._status = "seed"
        self._loaded_at = 0.0
        self._lock = asyncio.Lock()
        self._refresh_task: asyncio.Task | None = None

    def start_background_refresh(self) -> asyncio.Task | None:
        if self._refresh_task is None or self._refresh_task.done():
            self._refresh_task = asyncio.create_task(self._load(refresh=True))
        return self._refresh_task

    async def _load(self, *, refresh: bool = False) -> None:
        if not refresh and self._records and time.monotonic() - self._loaded_at < self.TTL_SECONDS:
            return
        async with self._lock:
            if not refresh and self._records and time.monotonic() - self._loaded_at < self.TTL_SECONDS:
                return

            shoonya = ShoonyaAdapter()
            exchanges = ("NSE", "BSE", "NFO", "BFO")
            records: dict[tuple[str, str], tuple[str, str, str, str, str, str]] = {
                (row[1], row[0]): row for row in _FALLBACK_INSTRUMENTS
            }
            counts: dict[str, int] = {}
            errors = []
            for exchange in exchanges:
                try:
                    rows = await shoonya.get_scrip_master(
                        exchange, refresh=refresh, cache=False
                    )
                except (httpx.HTTPError, RuntimeError, ValueError, OSError, TimeoutError) as exc:
                    errors.append(exchange)
                    logger.warning("Could not load %s scrip master: %s", exchange, type(exc).__name__)
                    continue
                exchange_count = 0
                exchange_seen: set[str] = set()
                for row in rows:
                    fields = {
                        str(key).strip().lower(): value
                        for key, value in row.items()
                    }
                    token = _value(fields, "Token", "instrument_token")
                    symbol = _value(fields, "TradingSymbol", "tsym", "Symbol", "symbol").upper()
                    underlying = _value(fields, "Symbol", "underlying", "Underlying").upper()
                    if not symbol:
                        continue
                    name = _value(fields, "CompanyName", "Name", "description") or underlying or symbol
                    kind = "fno" if exchange in {"NFO", "BFO"} else (
                        "index" if _value(fields, "Instrument").upper() == "INDEX" else "indian"
                    )
                    record = (
                        symbol, exchange, name, underlying or symbol, token, kind,
                    )
                    key = (exchange, symbol)
                    if symbol not in exchange_seen:
                        exchange_count += 1
                        exchange_seen.add(symbol)
                    records[key] = record
                counts[exchange] = exchange_count
                del rows

            results = await asyncio.gather(
                self._load_binance(),
                self._load_coindcx(),
                return_exceptions=True,
            )
            for provider, result in zip(("BINANCE", "COINDCX"), results):
                if isinstance(result, BaseException):
                    errors.append(provider)
                    logger.warning("Could not load %s market catalogue: %s", provider, type(result).__name__)
                    continue
                provider_count = 0
                provider_seen: set[str] = set()
                for row in result:
                    if provider == "BINANCE":
                        symbol = str(row.get("symbol") or "").upper()
                        if not symbol:
                            continue
                        base = str(row.get("baseAsset") or "").upper()
                        quote = str(row.get("quoteAsset") or "").upper()
                        name = f"{base} / {quote}".strip(" /") or symbol
                    else:
                        symbol = str(
                            row.get("market")
                            or row.get("symbol")
                            or row.get("pair")
                            or ""
                        ).upper().replace("B-", "").replace("-", "").replace("_", "")
                        if not symbol:
                            continue
                        base = str(row.get("base_currency_short_name") or "").upper()
                        quote = str(row.get("target_currency_short_name") or "").upper()
                        name = f"{base} / {quote}".strip(" /") or symbol
                    record = (symbol, provider, name, symbol, "", "crypto")
                    key = (provider, symbol)
                    if symbol not in provider_seen:
                        provider_count += 1
                        provider_seen.add(symbol)
                    records[key] = record
                counts[provider] = provider_count

            if not any(counts.values()):
                counts = {"fallback": len(records)}
                status = "fallback"
            else:
                status = "complete" if not errors else "partial"

            self._records = list(records.values())
            self._counts = counts
            self._status = status
            self._loaded_at = time.monotonic()

    async def _load_binance(self) -> list[dict[str, Any]]:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12)) as client:
            response = await client.get(self.BINANCE_INFO_URL)
            response.raise_for_status()
            payload = response.json()
        symbols = payload.get("symbols") if isinstance(payload, dict) else None
        if not isinstance(symbols, list):
            raise ValueError("Binance exchange information is invalid")
        return [
            row for row in symbols
            if isinstance(row, dict) and row.get("symbol")
        ]

    async def _load_coindcx(self) -> list[dict[str, Any]]:
        async with httpx.AsyncClient(timeout=httpx.Timeout(12)) as client:
            response = await client.get(self.COINDCX_MARKETS_URL)
            response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, list):
            raise ValueError("CoinDCX markets response is invalid")
        return [row for row in payload if isinstance(row, dict)]

    async def search(
        self,
        query: str,
        *,
        exchange: str = "ALL",
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        needle = query.strip().casefold()
        target = exchange.upper()
        seed_match = any(
            needle in value.casefold()
            and (target == "ALL" or row[1] == target)
            for row in _FALLBACK_INSTRUMENTS
            for value in (row[0], row[2], row[3], row[1])
        )
        if self._status == "seed" and seed_match:
            self.start_background_refresh()
        else:
            if self._refresh_task is None and (
                self._status == "seed"
                or time.monotonic() - self._loaded_at >= self.TTL_SECONDS
            ):
                self.start_background_refresh()
            if self._refresh_task is not None:
                await self._refresh_task
            else:
                await self._load()
        matches = [
            row for row in self._records
            if any(needle in value.casefold() for value in (row[0], row[2], row[3], row[1]))
            and (
                target == "ALL"
                or row[1] == target
            )
        ]
        start = (page - 1) * page_size
        items = [
            {
                "symbol": f"{row[1]}:{row[0]}",
                "orderKey": row[0],
                "exchange": row[1],
                "yahooSymbol": (
                    _INDEX_YAHOO_SYMBOLS[row[0]] if row[5] == "index" and row[0] in _INDEX_YAHOO_SYMBOLS else
                    f"{row[0]}.BO" if row[1] in {"BSE", "BFO"} else
                    f"{row[0]}.NS" if row[1] in {"NSE", "NFO"} else ""
                ),
                "name": row[2],
                "token": row[4],
                "category": row[5],
            }
            for row in matches[start:start + page_size]
        ]
        return {
            "success": True,
            "items": items,
            "totalMatches": len(matches),
            "totalPages": max(1, (len(matches) + page_size - 1) // page_size),
            "page": page,
            "pageSize": page_size,
            "catalogueSize": len(self._records),
            "catalogueCounts": dict(self._counts),
            "catalogueStatus": self._status,
        }

    async def coverage(self) -> dict[str, Any]:
        await self._load()
        return {
            "catalogueSize": len(self._records),
            "catalogueCounts": dict(self._counts),
            "catalogueStatus": self._status,
        }


instrument_catalogue = InstrumentCatalogue()
