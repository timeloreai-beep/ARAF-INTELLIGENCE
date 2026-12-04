from __future__ import annotations

import asyncio
import logging
import sqlite3
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx

from ..brokers.shoonya import ShoonyaAdapter
from .scanner import (
    _BSE_FALLBACK_SYMBOLS,
    _CRYPTO_FALLBACK_SYMBOLS,
    _INDIA_INDEXES,
    _NSE_FALLBACK_SYMBOLS,
)

logger = logging.getLogger(__name__)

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

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_FALLBACK_INSTRUMENTS = tuple(
    [
        (symbol, "NSE", symbol, symbol, "", "indian")
        for symbol in _NSE_FALLBACK_SYMBOLS
    ]
    + [
        (symbol, "BSE", symbol, symbol, "", "indian")
        for symbol in _BSE_FALLBACK_SYMBOLS
    ]
    + [
        (symbol, exchange, name, symbol, "", "index")
        for symbol, exchange, _yahoo_symbol, name in _INDIA_INDEXES
    ]
    + [
        (symbol, provider, f"{symbol[:-4]} / USDT", symbol, "", "crypto")
        for provider in ("BINANCE", "COINDCX")
        for symbol in _CRYPTO_FALLBACK_SYMBOLS
    ]
)
_INDEX_YAHOO_SYMBOLS = {
    "NIFTY": "^NSEI",
    "BANKNIFTY": "^NSEBANK",
    "SENSEX": "^BSESN",
}
_SCRIP_EXCHANGES = ("NSE", "BSE", "NFO", "BFO")
_BATCH_SIZE = 50
_SQLITE_CONNECTIONS = threading.local()


def _connection(db_path: Path) -> sqlite3.Connection:
    connections = getattr(_SQLITE_CONNECTIONS, "by_path", None)
    if connections is None:
        connections = {}
        _SQLITE_CONNECTIONS.by_path = connections
    key = str(db_path.resolve())
    connection = connections.get(key)
    if connection is None:
        connection = sqlite3.connect(db_path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout=5000")
        connection.execute("PRAGMA cache_size=-4096")
        connection.execute("PRAGMA temp_store=FILE")
        connection.execute("PRAGMA mmap_size=0")
        connections[key] = connection
    return connection


def _upsert_records(
    db_path: Path,
    records: list[tuple[str, str, str, str, str, str]],
) -> None:
    if not records:
        return
    values = [
        (exchange, symbol, name, underlying, token, kind)
        for symbol, exchange, name, underlying, token, kind in records
    ]
    with _connection(db_path) as connection:
        connection.executemany(
            """
            INSERT INTO instruments(exchange, symbol, name, underlying, token, kind)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(exchange, symbol) DO UPDATE SET
                name=excluded.name,
                underlying=excluded.underlying,
                token=excluded.token,
                kind=excluded.kind
            """,
            values,
        )


def _scrip_batch_records(
    exchange: str,
    rows: list[dict[str, Any]],
) -> list[tuple[str, str, str, str, str, str]]:
    records = []
    for row in rows:
        fields = {str(key).strip().lower(): value for key, value in row.items()}
        symbol = str(
            fields.get("tradingsymbol")
            or fields.get("tsym")
            or fields.get("symbol")
            or ""
        ).strip().upper()
        if not symbol:
            continue
        underlying = str(
            fields.get("symbol")
            or fields.get("underlying")
            or fields.get("tradingsymbol")
            or symbol
        ).strip().upper()
        name = str(
            fields.get("companyname")
            or fields.get("name")
            or fields.get("description")
            or underlying
            or symbol
        ).strip()
        kind = "fno" if exchange in {"NFO", "BFO"} else (
            "index" if str(fields.get("instrument") or "").upper() == "INDEX" else "indian"
        )
        records.append((
            symbol,
            exchange,
            name,
            underlying or symbol,
            str(fields.get("token") or fields.get("instrument_token") or ""),
            kind,
        ))
    return records


def _upsert_scrip_batch(
    db_path: Path,
    exchange: str,
    rows: list[dict[str, Any]],
) -> int:
    records = _scrip_batch_records(exchange, rows)
    _upsert_records(db_path, records)
    return len({record[0] for record in records})


def _upsert_crypto_rows(
    db_path: Path,
    provider: str,
    rows: list[dict[str, Any]],
) -> int:
    count = 0
    batch: list[tuple[str, str, str, str, str, str]] = []
    seen: set[str] = set()
    for row in rows:
        if provider == "BINANCE":
            symbol = str(row.get("symbol") or "").upper()
            base = str(row.get("baseAsset") or "").upper()
            quote = str(row.get("quoteAsset") or "").upper()
        else:
            symbol = str(
                row.get("market")
                or row.get("symbol")
                or row.get("pair")
                or ""
            ).upper().replace("B-", "").replace("-", "").replace("_", "")
            base = str(row.get("base_currency_short_name") or "").upper()
            quote = str(row.get("target_currency_short_name") or "").upper()
        if not symbol:
            continue
        name = f"{base} / {quote}".strip(" /") or symbol
        batch.append((symbol, provider, name, symbol, "", "crypto"))
        seen.add(symbol)
        if len(batch) >= _BATCH_SIZE:
            _upsert_records(db_path, batch)
            count += len({record[0] for record in batch})
            batch.clear()
    if batch:
        _upsert_records(db_path, batch)
        count += len({record[0] for record in batch})
    return len(seen) if seen else count


class InstrumentCatalogue:
    """SQLite-backed searchable index for broker and exchange instrument masters."""

    TTL_SECONDS = 900
    BINANCE_INFO_URL = "https://data-api.binance.vision/api/v3/exchangeInfo"
    COINDCX_MARKETS_URL = "https://api.coindcx.com/exchange/v1/markets_details"

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path else _PROJECT_ROOT / "data" / "catalogue.sqlite"
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.http_client: httpx.AsyncClient | None = None
        self.request_semaphore: asyncio.Semaphore | None = None
        self._fts_enabled = self._initialize_database()
        self._status = "seed"
        self._loaded_at = 0.0
        self._lock = asyncio.Lock()
        self._refresh_task: asyncio.Task | None = None

    def configure_runtime(
        self,
        http_client: httpx.AsyncClient | None,
        request_semaphore: asyncio.Semaphore | None,
    ) -> None:
        self.http_client = http_client
        self.request_semaphore = request_semaphore

    @asynccontextmanager
    async def _client(self):
        if self.http_client is not None:
            yield self.http_client
            return
        async with httpx.AsyncClient(timeout=httpx.Timeout(12)) as client:
            yield client

    async def _get_json(self, url: str) -> Any:
        headers = _BINANCE_HEADERS if "data-api.binance.vision" in url else _BROWSER_HEADERS
        async with self._client() as client:
            if self.request_semaphore is None:
                response = await client.get(url, headers=headers)
            else:
                async with self.request_semaphore:
                    response = await client.get(url, headers=headers)
            response.raise_for_status()
            return response.json()

    def _initialize_database(self) -> bool:
        with _connection(self.db_path) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS instruments (
                    id INTEGER PRIMARY KEY,
                    exchange TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    name TEXT NOT NULL,
                    underlying TEXT NOT NULL,
                    token TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    UNIQUE(exchange, symbol)
                );
                """
            )
            existing_indexes = {
                row["name"]
                for row in connection.execute("PRAGMA index_list(instruments)")
            }
            for name, previous_name, column in (
                ("idx_symbol", "idx_instruments_symbol", "symbol"),
                ("idx_name", "idx_instruments_name", "name"),
            ):
                if name in existing_indexes:
                    continue
                if previous_name in existing_indexes:
                    connection.execute(f"DROP INDEX {previous_name}")
                connection.execute(
                    f"CREATE INDEX {name} ON instruments({column})"
                )
            fts_enabled = True
            try:
                connection.executescript(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS instruments_fts USING fts5(
                        symbol, name, underlying,
                        content='instruments',
                        content_rowid='id',
                        tokenize='trigram'
                    );
                    CREATE TRIGGER IF NOT EXISTS instruments_ai AFTER INSERT ON instruments BEGIN
                        INSERT INTO instruments_fts(rowid, symbol, name, underlying)
                        VALUES (new.id, new.symbol, new.name, new.underlying);
                    END;
                    CREATE TRIGGER IF NOT EXISTS instruments_ad AFTER DELETE ON instruments BEGIN
                        INSERT INTO instruments_fts(instruments_fts, rowid, symbol, name, underlying)
                        VALUES ('delete', old.id, old.symbol, old.name, old.underlying);
                    END;
                    CREATE TRIGGER IF NOT EXISTS instruments_au AFTER UPDATE ON instruments BEGIN
                        INSERT INTO instruments_fts(instruments_fts, rowid, symbol, name, underlying)
                        VALUES ('delete', old.id, old.symbol, old.name, old.underlying);
                        INSERT INTO instruments_fts(rowid, symbol, name, underlying)
                        VALUES (new.id, new.symbol, new.name, new.underlying);
                    END;
                    """
                )
                indexed = connection.execute(
                    "SELECT COUNT(*) FROM instruments_fts"
                ).fetchone()[0]
                total = connection.execute(
                    "SELECT COUNT(*) FROM instruments"
                ).fetchone()[0]
                if total and not indexed:
                    connection.execute(
                        "INSERT INTO instruments_fts(instruments_fts) VALUES ('rebuild')"
                    )
            except sqlite3.OperationalError as exc:
                logger.warning(
                    "SQLite trigram search is unavailable; using indexed catalogue fallback: %s",
                    type(exc).__name__,
                )
                fts_enabled = False
        _upsert_records(self.db_path, list(_FALLBACK_INSTRUMENTS))
        return fts_enabled

    def start_background_refresh(self) -> asyncio.Task | None:
        if self._refresh_task is None or self._refresh_task.done():
            self._refresh_task = asyncio.create_task(self._load(refresh=True))
        return self._refresh_task

    async def _load(self, *, refresh: bool = False) -> None:
        if not refresh and time.monotonic() - self._loaded_at < self.TTL_SECONDS:
            return
        async with self._lock:
            if not refresh and time.monotonic() - self._loaded_at < self.TTL_SECONDS:
                return

            shoonya = ShoonyaAdapter()
            counts: dict[str, int] = {}
            errors: list[str] = []
            for exchange in _SCRIP_EXCHANGES:
                count = 0
                try:
                    async for batch in shoonya.iter_scrip_master_batches(
                        exchange,
                        batch_size=_BATCH_SIZE,
                    ):
                        count += await asyncio.to_thread(
                            _upsert_scrip_batch,
                            self.db_path,
                            exchange,
                            batch,
                        )
                except (httpx.HTTPError, RuntimeError, ValueError, OSError, TimeoutError, sqlite3.Error) as exc:
                    errors.append(exchange)
                    logger.warning(
                        "Could not load %s scrip master: %s",
                        exchange,
                        type(exc).__name__,
                    )
                counts[exchange] = count

            results = await asyncio.gather(
                self._load_binance(),
                self._load_coindcx(),
                return_exceptions=True,
            )
            for provider, result in zip(("BINANCE", "COINDCX"), results):
                if isinstance(result, BaseException):
                    errors.append(provider)
                    logger.warning(
                        "Could not load %s market catalogue: %s",
                        provider,
                        type(result).__name__,
                    )
                    continue
                try:
                    counts[provider] = await asyncio.to_thread(
                        _upsert_crypto_rows,
                        self.db_path,
                        provider,
                        result,
                    )
                except sqlite3.Error as exc:
                    errors.append(provider)
                    logger.warning(
                        "Could not store %s market catalogue: %s",
                        provider,
                        type(exc).__name__,
                    )

            stored_counts = await asyncio.to_thread(self._read_counts)
            self._counts = stored_counts
            self._status = (
                "fallback" if not any(counts.values())
                else "partial" if errors
                else "complete"
            )
            self._loaded_at = time.monotonic()

    async def _load_binance(self) -> list[dict[str, Any]]:
        payload = await self._get_json(self.BINANCE_INFO_URL)
        symbols = payload.get("symbols") if isinstance(payload, dict) else None
        if not isinstance(symbols, list):
            raise ValueError("Binance exchange information is invalid")
        return [row for row in symbols if isinstance(row, dict) and row.get("symbol")]

    async def _load_coindcx(self) -> list[dict[str, Any]]:
        payload = await self._get_json(self.COINDCX_MARKETS_URL)
        if not isinstance(payload, list):
            raise ValueError("CoinDCX markets response is invalid")
        return [row for row in payload if isinstance(row, dict)]

    def _read_counts(self) -> dict[str, int]:
        with _connection(self.db_path) as connection:
            counts = {
                row["exchange"]: row["count"]
                for row in connection.execute(
                    "SELECT exchange, COUNT(*) AS count FROM instruments GROUP BY exchange"
                )
            }
        return {
            exchange: counts.get(exchange, 0)
            for exchange in (*_SCRIP_EXCHANGES, "BINANCE", "COINDCX")
        }

    def _search_sync(
        self,
        needle: str,
        exchange: str,
        page: int,
        page_size: int,
    ) -> dict[str, Any]:
        with _connection(self.db_path) as connection:
            clauses = []
            parameters: list[Any] = []
            use_fts = self._fts_enabled and len(needle) >= 3
            if use_fts:
                clauses.append("instruments_fts MATCH ?")
                parameters.append('"' + needle.replace('"', '""') + '"')
            else:
                pattern = f"%{needle}%"
                clauses.append("(i.symbol LIKE ? OR i.name LIKE ? OR i.underlying LIKE ?)")
                parameters.extend((pattern, pattern, pattern))
            if exchange != "ALL":
                clauses.append("i.exchange = ?")
                parameters.append(exchange)
            where = " AND ".join(clauses)
            source = (
                "instruments i JOIN instruments_fts ON i.id = instruments_fts.rowid"
                if use_fts
                else "instruments i"
            )
            try:
                total = connection.execute(
                    f"SELECT COUNT(*) FROM {source} WHERE {where}",
                    parameters,
                ).fetchone()[0]
                rows = connection.execute(
                    f"""
                    SELECT i.symbol, i.exchange, i.name, i.token, i.kind
                    FROM {source}
                    WHERE {where}
                    ORDER BY CASE WHEN i.symbol = ? THEN 0
                                  WHEN i.kind = 'crypto' AND i.symbol = ? THEN 1
                                  WHEN i.symbol LIKE ? THEN 2 ELSE 3 END,
                             i.symbol
                    LIMIT ? OFFSET ?
                    """,
                    [
                        *parameters,
                        needle.upper(),
                        f"{needle.upper()}USDT",
                        f"{needle.upper()}%",
                        page_size,
                        (page - 1) * page_size,
                    ],
                ).fetchall()
            except sqlite3.OperationalError:
                if not use_fts:
                    raise
                return self._search_like(connection, needle, exchange, page, page_size)

            counts = {
                row["exchange"]: row["count"]
                for row in connection.execute(
                    "SELECT exchange, COUNT(*) AS count FROM instruments GROUP BY exchange"
                )
            }
            counts = {
                exchange: counts.get(exchange, 0)
                for exchange in (*_SCRIP_EXCHANGES, "BINANCE", "COINDCX")
            }
            catalogue_size = connection.execute(
                "SELECT COUNT(*) FROM instruments"
            ).fetchone()[0]
        return {
            "success": True,
            "items": [self._format_result(row) for row in rows],
            "totalMatches": total,
            "totalPages": max(1, (total + page_size - 1) // page_size),
            "page": page,
            "pageSize": page_size,
            "catalogueSize": catalogue_size,
            "catalogueCounts": counts,
            "catalogueStatus": self._status,
        }

    def _search_like(
        self,
        connection: sqlite3.Connection,
        needle: str,
        exchange: str,
        page: int,
        page_size: int,
    ) -> dict[str, Any]:
        pattern = f"%{needle}%"
        clauses = ["(i.symbol LIKE ? OR i.name LIKE ? OR i.underlying LIKE ?)"]
        parameters: list[Any] = [pattern, pattern, pattern]
        if exchange != "ALL":
            clauses.append("i.exchange = ?")
            parameters.append(exchange)
        where = " AND ".join(clauses)
        total = connection.execute(
            f"SELECT COUNT(*) FROM instruments i WHERE {where}",
            parameters,
        ).fetchone()[0]
        rows = connection.execute(
            f"""
            SELECT i.symbol, i.exchange, i.name, i.token, i.kind
            FROM instruments i
            WHERE {where}
            ORDER BY CASE WHEN i.symbol = ? THEN 0
                          WHEN i.kind = 'crypto' AND i.symbol = ? THEN 1
                          WHEN i.symbol LIKE ? THEN 2 ELSE 3 END,
                     i.symbol
            LIMIT ? OFFSET ?
            """,
            [
                *parameters,
                needle.upper(),
                f"{needle.upper()}USDT",
                f"{needle.upper()}%",
                page_size,
                (page - 1) * page_size,
            ],
        ).fetchall()
        counts = {
            row["exchange"]: row["count"]
            for row in connection.execute(
                "SELECT exchange, COUNT(*) AS count FROM instruments GROUP BY exchange"
            )
        }
        counts = {
            exchange: counts.get(exchange, 0)
            for exchange in (*_SCRIP_EXCHANGES, "BINANCE", "COINDCX")
        }
        catalogue_size = connection.execute(
            "SELECT COUNT(*) FROM instruments"
        ).fetchone()[0]
        return {
            "success": True,
            "items": [self._format_result(row) for row in rows],
            "totalMatches": total,
            "totalPages": max(1, (total + page_size - 1) // page_size),
            "page": page,
            "pageSize": page_size,
            "catalogueSize": catalogue_size,
            "catalogueCounts": counts,
            "catalogueStatus": self._status,
        }

    @staticmethod
    def _format_result(row: sqlite3.Row) -> dict[str, Any]:
        symbol = row["symbol"]
        exchange = row["exchange"]
        return {
            "symbol": f"{exchange}:{symbol}",
            "orderKey": symbol,
            "exchange": exchange,
            "yahooSymbol": (
                _INDEX_YAHOO_SYMBOLS[symbol]
                if row["kind"] == "index" and symbol in _INDEX_YAHOO_SYMBOLS
                else f"{symbol}.BO" if exchange in {"BSE", "BFO"}
                else f"{symbol}.NS" if exchange in {"NSE", "NFO"}
                else ""
            ),
            "name": row["name"],
            "token": row["token"],
            "category": row["kind"],
        }

    async def search(
        self,
        query: str,
        *,
        exchange: str = "ALL",
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        needle = query.strip().casefold()
        if not needle:
            raise ValueError("Catalogue search query cannot be empty")
        if (
            self._refresh_task is None
            and time.monotonic() - self._loaded_at >= self.TTL_SECONDS
        ):
            self.start_background_refresh()
        return await asyncio.to_thread(
            self._search_sync,
            needle,
            exchange.upper(),
            page,
            page_size,
        )

    async def coverage(self) -> dict[str, Any]:
        counts = await asyncio.to_thread(self._read_counts)
        return {
            "catalogueSize": sum(counts.values()),
            "catalogueCounts": counts,
            "catalogueStatus": self._status,
        }


instrument_catalogue = InstrumentCatalogue()
