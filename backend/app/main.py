from contextlib import asynccontextmanager
import asyncio
import gc
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pymongo.errors import PyMongoError
from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError
import aiohttp
import httpx
from types import SimpleNamespace

from .config import get_settings
from .integrations.database import DatabaseHub
from .integrations.firebase import FirebaseHub
from .integrations.mongo import MongoHub
from .integrations.redis import RedisCache
from .routers import (
    admin,
    automation,
    auth,
    brokers,
    engines,
    feeds,
    ghost_admin,
    greeks,
    health,
    news,
    notifications,
    orders,
    preferences,
    risk,
    scanner,
    ai_guardian,
    ipo,
    terminal,
)
from .dependencies import risk_guardian
from .services.news import NewsEngine
from .services.catalogue import instrument_catalogue
from .services.telegram_payments import telegram_callback_worker
from .services.telegram_bot import get_telegram_bot_service, _telegram_bot_service
from .services.automation import OpportunityHub
from .services.price_feeds import get_price_feed_manager
from .services.scheduler import (
    get_india_market_status,
    is_india_market_open,
    seconds_until_shoonya_login,
)
from .services.scanner import UniverseScanner
from .services.runtime import run_cpu
from .services.master_auditors import evaluate_market_masters, reversal_exit_verdict
from .services.risk_persistence import load_risk_state, persist_risk_state
from .services.intraday_exit import _intraday_exit_worker
from .services.paper_lifecycle import advance_paper_position
from .services.options import INDEX_SPOT_INSTRUMENTS
from .brokers.coindcx import CoinDCXAdapter
from .brokers.shoonya import ShoonyaAdapter

logger = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATIC_ROOT = PROJECT_ROOT / "static"
LEGACY_BACKUP_ROOT = PROJECT_ROOT / "LEGACY_JS_BACKUP"


def _static_asset(filename: str) -> Path:
    return STATIC_ROOT / filename


async def _replication_worker(database: DatabaseHub) -> None:
    while True:
        report = await database.flush_outbox()
        if report["errors"]:
            logger.warning("Database replication outbox has pending errors: %s", report["errors"])
        await asyncio.sleep(15)


async def _news_poll_worker(engine: NewsEngine) -> None:
    await asyncio.sleep(3)
    while True:
        await engine.poll_due()
        await asyncio.sleep(30)


async def _load_master_auditor_evaluation(app: FastAPI, position, shoonya: ShoonyaAdapter) -> tuple[dict, str]:
    market = "CRYPTO" if position.exchange == "COINDCX" else "INDIA"
    cache_key = (market, position.symbol.upper(), position.exchange, position.broker_token or "")
    cache = app.state.master_auditor_cache
    cached = cache.get(cache_key)
    if cached and time.monotonic() - cached["cached_at"] < 15:
        return cached["evaluation"], cached["source"]

    if market == "CRYPTO":
        symbol = position.symbol.upper().replace("B-", "").replace("_", "").replace("-", "")
        candles = await app.state.universe_scanner.get_crypto_closed_candles(
            symbol,
            interval="5m",
            limit=120,
        )
        source = "COINDCX_CLOSED_CANDLES"
    else:
        if not position.broker_token:
            raise RuntimeError("Indian position has no instrument token for master audit")
        candles = await shoonya.get_historical_candles(
            position.exchange,
            position.broker_token,
            interval="1m",
            limit=120,
        )
        source = "SHOONYA_CLOSED_CANDLES"
    if len(candles) < 30:
        raise RuntimeError("Insufficient closed candles for master audit")

    evaluation = await run_cpu(
        getattr(app.state, "cpu_executor", None),
        evaluate_market_masters,
        market,
        candles,
    )
    cache[cache_key] = {
        "cached_at": time.monotonic(),
        "evaluation": evaluation,
        "source": source,
    }
    if len(cache) > 2000:
        oldest_key = min(cache, key=lambda key: cache[key]["cached_at"])
        cache.pop(oldest_key, None)
    return evaluation, source


async def _paper_position_worker(app: FastAPI) -> None:
    database = app.state.database
    shoonya = ShoonyaAdapter(redis=app.state.redis)
    coindcx = CoinDCXAdapter()
    app.state.master_auditor_cache = getattr(app.state, "master_auditor_cache", {})
    app.state.master_auditor_verdicts = getattr(app.state, "master_auditor_verdicts", {})
    request = SimpleNamespace(app=app)
    while True:
        lifecycle_ready = True
        try:
            positions = await database.list_open_paper_positions()
            active_position_ids = {position.id for position in positions}
            for position_id in tuple(app.state.master_auditor_verdicts):
                if position_id not in active_position_ids:
                    app.state.master_auditor_verdicts.pop(position_id, None)
        except RuntimeError:
            logger.exception("Paper-position persistence is unavailable")
            lifecycle_ready = False
            positions = []

        for position in positions:
            try:
                if position.exchange == "COINDCX":
                    quote = await coindcx.get_quote(position.symbol)
                else:
                    if not position.broker_token:
                        raise RuntimeError("Paper position has no Shoonya instrument token")
                    quote = await shoonya.get_quote(position.broker_token, position.exchange)
                expected_source = "COINDCX" if position.exchange == "COINDCX" else "SHOONYA"
                if quote is None or quote.source != expected_source:
                    raise RuntimeError("Paper-position quote is unavailable or untrusted")
                lock = app.state.paper_position_locks.setdefault(
                    position.id, asyncio.Lock()
                )
                async with lock:
                    latest = await database.get_user_paper_position(
                        position.user_id, position.id
                    )
                    if latest is None or latest.status != "OPEN":
                        continue
                    current = {
                        "id": latest.id,
                        "user_id": latest.user_id,
                        "client_order_id": latest.client_order_id,
                        "symbol": latest.symbol,
                        "exchange": latest.exchange,
                        "broker_token": latest.broker_token,
                        "side": latest.side,
                        "quantity": float(latest.quantity),
                        "entry_price": float(latest.entry_price),
                        "stop_loss": float(latest.stop_loss),
                        "take_profit": float(latest.take_profit),
                        "trailing_distance": float(latest.trailing_distance),
                        "favorable_price": float(latest.favorable_price),
                        "status": latest.status,
                        "is_auto_trade": bool(latest.is_auto_trade),
                        "exit_price": float(latest.exit_price) if latest.exit_price is not None else None,
                        "realized_pnl": float(latest.realized_pnl),
                        "opened_at": latest.opened_at,
                        "closed_at": latest.closed_at,
                        "exit_reason": latest.exit_reason,
                        "manual_exit_blocked_until": latest.manual_exit_blocked_until,
                        "pnl_fx_to_inr": float(latest.pnl_fx_to_inr or 1),
                    }
                    updated = advance_paper_position(current, float(quote.price))
                    if updated["status"] == "OPEN":
                        try:
                            evaluation, audit_source = await _load_master_auditor_evaluation(
                                app, latest, shoonya
                            )
                            reversal = reversal_exit_verdict(latest.side, evaluation)
                            app.state.master_auditor_verdicts[latest.id] = {
                                "position_id": latest.id,
                                "user_id": latest.user_id,
                                "symbol": latest.symbol,
                                "market": evaluation["market"],
                                "source": audit_source,
                                "auditors": evaluation["auditors"],
                                "verdict": reversal["verdict"],
                                "reason": reversal["reason"],
                                "triggered_by": reversal["triggered_by"],
                                "updated_at": datetime.now(timezone.utc).isoformat(),
                            }
                            if reversal["verdict"] == "EXIT":
                                updated = advance_paper_position(
                                    current,
                                    float(quote.price),
                                    forced_exit_reason=reversal["reason"],
                                )
                        except (
                            RuntimeError,
                            ValueError,
                            KeyError,
                            TypeError,
                            IndexError,
                            OSError,
                            httpx.HTTPError,
                            aiohttp.ClientError,
                            asyncio.TimeoutError,
                        ):
                            logger.exception(
                                "Master auditor evaluation unavailable for %s",
                                position.symbol,
                            )
                            app.state.master_auditor_verdicts[position.id] = {
                                "position_id": position.id,
                                "user_id": position.user_id,
                                "symbol": position.symbol,
                                "market": "CRYPTO" if position.exchange == "COINDCX" else "INDIA",
                                "verdict": "UNAVAILABLE",
                                "reason": "MARKET_DATA_UNAVAILABLE",
                                "triggered_by": [],
                                "updated_at": datetime.now(timezone.utc).isoformat(),
                            }
                            lifecycle_ready = False
                    persistence = await database.upsert_paper_position(**updated)
                    if not (persistence.primary_applied or persistence.backup_applied):
                        raise RuntimeError("Paper-position update could not be persisted")
                    if updated["status"] == "CLOSED":
                        guardian = app.state.risk_guardian
                        await load_risk_state(request, latest.user_id, guardian)
                        risk_state = guardian.get_state(latest.user_id)
                        guardian.sync_pnl(
                            latest.user_id,
                            risk_state.daily_pnl_inr
                            + float(updated["realized_pnl"])
                            * float(latest.pnl_fx_to_inr or 1),
                        )
                        await persist_risk_state(
                            request,
                            latest.user_id,
                            guardian.get_state(latest.user_id),
                        )
            except (RuntimeError, ValueError, KeyError, OSError, httpx.HTTPError, RedisError):
                logger.exception("Paper position could not be advanced for %s", position.symbol)
                lifecycle_ready = False

        app.state.paper_lifecycle_ready = lifecycle_ready
        await asyncio.sleep(1)


async def _shoonya_login_worker(app: FastAPI) -> None:
    shoonya_adapter: ShoonyaAdapter | None = None
    while True:
        try:
            wait_seconds = seconds_until_shoonya_login()
            logger.info("Next Shoonya auto-login scheduled in %.0f seconds", wait_seconds)
            await asyncio.sleep(wait_seconds)
            
            if shoonya_adapter is None:
                shoonya_adapter = ShoonyaAdapter(redis=app.state.redis)
            
            # Force fresh login with TOTP generation
            result = await shoonya_adapter.login(force=True)
            logger.info("Scheduled Shoonya auto-login completed at 08:45 AM IST: %s", result.get("stat"))
            
            # If session was established, update price feed manager
            if shoonya_adapter.session_token and hasattr(app.state, "price_feed_manager"):
                app.state.price_feed_manager.set_shoonya_session(
                    shoonya_adapter.user_id, shoonya_adapter.session_token
                )
        except asyncio.CancelledError:
            raise
        except (RuntimeError, ValueError, httpx.HTTPError, OSError, RedisError):
            logger.exception("Scheduled Shoonya auto-login failed, will retry next cycle")


async def _coindcx_watchdog_worker(app: FastAPI) -> None:
    try:
        while True:
            for adapter in tuple(getattr(app.state, "coindcx_adapters", {}).values()):
                await adapter.start_watchdog()
                if adapter.connection_state.name == "MAX_RETRIES_EXCEEDED":
                    logger.error("CoinDCX watchdog exhausted retries; position sync is required")
            await asyncio.sleep(5)
    except asyncio.CancelledError:
        for adapter in tuple(getattr(app.state, "coindcx_adapters", {}).values()):
            await adapter.stop_watchdog()
        raise
    except Exception:
        logger.exception("CoinDCX watchdog worker failed")
        for adapter in tuple(getattr(app.state, "coindcx_adapters", {}).values()):
            await adapter.stop_watchdog()


async def _automation_scan_worker(app: FastAPI) -> None:
    await asyncio.sleep(10)
    database = app.state.database
    request = SimpleNamespace(app=app)
    while True:
        try:
            subjects = await database.list_automation_subjects(limit=100)
            markets = ["CRYPTO"]
            if is_india_market_open():
                markets.append("INDIA")
            for subject in subjects:
                record = await database.get_user_preferences(subject)
                automation_settings = (
                    (record.preferences or {}).get("automation", {})
                    if record and isinstance(record.preferences, dict)
                    else {}
                )
                if not isinstance(automation_settings, dict):
                    continue
                allowed_markets = automation_settings.get("allowedMarkets", "ALL")
                for market in markets:
                    if allowed_markets not in {"ALL", market}:
                        continue
                    try:
                        await automation.scan_for_opportunities(
                            automation.AutomationScanPayload(
                                market=market,
                                timeframe="15m",
                                limit=10,
                            ),
                            request,
                            subject,
                        )
                    except (
                        HTTPException,
                        RuntimeError,
                        ValueError,
                        OSError,
                        httpx.HTTPError,
                        aiohttp.ClientError,
                        asyncio.TimeoutError,
                        RedisError,
                    ):
                        logger.exception("Background %s market scan failed", market)
        except (RuntimeError, ValueError, OSError, SQLAlchemyError, RedisError):
            logger.exception("Background automation scan cycle failed")
        await asyncio.sleep(get_settings().background_scan_interval_seconds)


MASTER_STATUS_MARKETS = {
    "INDIA": ("araf", "auto_indian", "manual_mother"),
    "CRYPTO": ("aahil", "auto_crypto", "manual_father"),
}
MASTER_STATUS_STALE_GRACE_SECONDS = 120
BACKGROUND_SCANNER_REQUEST_CONCURRENCY = 3


def _update_master_market_statuses(
    app: FastAPI,
    market: str,
    *,
    status: str,
    state: str,
    updated_at: str,
    evaluation: dict | None = None,
    symbol: str | None = None,
    detail: str | None = None,
) -> None:
    auditor_names = {
        "araf": "Araf",
        "aahil": "Aahil",
        "auto_indian": "Auto Indian",
        "auto_crypto": "Auto Crypto",
        "manual_mother": "Manual Mother",
        "manual_father": "Manual Father",
    }
    auditors = (evaluation or {}).get("auditors") or {}
    statuses = getattr(app.state, "market_master_statuses", {})
    now = datetime.now(timezone.utc)
    for status_key in MASTER_STATUS_MARKETS[market]:
        previous = statuses.get(status_key, {})
        if status == "DEGRADED" and previous.get("status") == "ACTIVE":
            last_scan = previous.get("last_scan_at") or previous.get("updated_at")
            try:
                last_scan_at = datetime.fromisoformat(str(last_scan).replace("Z", "+00:00"))
                if last_scan_at.tzinfo is None:
                    last_scan_at = last_scan_at.replace(tzinfo=timezone.utc)
                age = (now - last_scan_at).total_seconds()
            except (TypeError, ValueError):
                age = MASTER_STATUS_STALE_GRACE_SECONDS + 1
            if (
                previous.get("state") in {"LIVE", "STALE"}
                and 0 <= age <= MASTER_STATUS_STALE_GRACE_SECONDS
            ):
                statuses[status_key] = {
                    **previous,
                    "state": "STALE",
                    "detail": detail or "Live scan delayed; retaining last successful status",
                    "updated_at": updated_at,
                }
                continue
        verdict = auditors.get(auditor_names[status_key], {})
        statuses[status_key] = {
            "status": status,
            "state": state,
            "eligible": verdict.get("eligible") is True,
            "score": verdict.get("confluence_pct"),
            "direction": verdict.get("direction"),
            "market": market,
            "symbol": symbol,
            "detail": detail,
            "updated_at": updated_at,
            "last_scan_at": updated_at,
        }
    app.state.market_master_statuses = statuses


async def _scan_master_market(app: FastAPI, market: str) -> None:
    lock = getattr(app.state, "master_scan_lock", None)
    if lock is None:
        lock = asyncio.Lock()
        app.state.master_scan_lock = lock
    async with lock:
        await _scan_master_market_once(app, market)


async def _scan_master_market_once(app: FastAPI, market: str) -> None:
    scanner = app.state.universe_scanner
    timestamp = datetime.now(timezone.utc).isoformat()
    try:
        if market == "CRYPTO":
            try:
                universe = await asyncio.wait_for(scanner.scan_crypto(20), timeout=20)
            except (RuntimeError, asyncio.TimeoutError) as exc:
                logger.warning(
                    "Crypto universe discovery unavailable; using BTCUSDT candle fallback: %s",
                    type(exc).__name__,
                )
                universe = []
            candidates = [item for item in universe if item.get("eligible", True)]
            candidate = next(
                (item for item in candidates if item.get("symbol") == "BTCUSDT"),
                candidates[0] if candidates else None,
            )
            symbol = str(candidate["symbol"]) if candidate else "BTCUSDT"
            if candidate is None:
                logger.warning(
                    "Crypto universe returned no eligible markets; checking BTCUSDT candles"
                )
            candles = await asyncio.wait_for(
                scanner.get_crypto_closed_candles(symbol, interval="5m", limit=120),
                timeout=20,
            )
        else:
            market_status = get_india_market_status()
            if not market_status["is_open"]:
                _update_master_market_statuses(
                    app,
                    market,
                    status="STANDBY",
                    state="MARKET_CLOSED",
                    updated_at=timestamp,
                    detail="Indian market is closed",
                )
                return
            universe = await asyncio.wait_for(
                scanner.scan_india_tradingview(None),
                timeout=20,
            )
            if not universe:
                raise RuntimeError("Indian scanner returned no instruments")
            settings = get_settings()
            if not all((
                settings.shoonya_api_key,
                settings.shoonya_user_id,
                settings.shoonya_password,
                settings.shoonya_totp_secret,
            )):
                raise RuntimeError("Shoonya market-data credentials are not configured")
            shoonya = ShoonyaAdapter(redis=getattr(app.state, "redis", None))
            await asyncio.wait_for(shoonya.login(), timeout=20)
            token, exchange = INDEX_SPOT_INSTRUMENTS["NIFTY"]
            symbol = "NIFTY"
            candles = await asyncio.wait_for(
                shoonya.get_historical_candles(
                    exchange,
                    token,
                    interval="5m",
                    limit=120,
                ),
                timeout=20,
            )

        evaluation = await run_cpu(
            getattr(app.state, "cpu_executor", None),
            evaluate_market_masters,
            market,
            candles,
        )
        _update_master_market_statuses(
            app,
            market,
            status="ACTIVE",
            state="LIVE",
            updated_at=datetime.now(timezone.utc).isoformat(),
            evaluation=evaluation,
            symbol=symbol,
        )
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning(
            "Background %s master scan did not complete: %s",
            market,
            type(exc).__name__,
        )
        _update_master_market_statuses(
            app,
            market,
            status="DEGRADED",
            state="FEED_LAG",
            updated_at=datetime.now(timezone.utc).isoformat(),
            detail=f"Live scan unavailable ({type(exc).__name__})",
        )


async def _master_scan_queue_worker(app: FastAPI) -> None:
    queue: asyncio.Queue[str] = app.state.scanner_queue
    while True:
        market = await queue.get()
        try:
            await _scan_master_market(app, market)
        finally:
            queue.task_done()


async def _universe_master_scan_worker(app: FastAPI) -> None:
    await asyncio.sleep(8)
    queue: asyncio.Queue[str] = app.state.scanner_queue
    while True:
        try:
            await queue.put("CRYPTO")
            await asyncio.sleep(3)
            await queue.put("INDIA")
            await queue.join()
            gc.collect()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Background universe master scan cycle failed")
        await asyncio.sleep(get_settings().background_scan_interval_seconds)


async def _run_master_scan_cycle(app: FastAPI) -> None:
    try:
        await _scan_master_market(app, "CRYPTO")
        await asyncio.sleep(1)
        await _scan_master_market(app, "INDIA")
    finally:
        gc.collect()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(15),
        limits=httpx.Limits(max_connections=10, max_keepalive_connections=10),
        headers={"User-Agent": "ARAF-Intelligence/1.0"},
    )
    app.state.external_request_semaphore = asyncio.Semaphore(10)
    app.state.cpu_executor = ThreadPoolExecutor(
        max_workers=4,
        thread_name_prefix="araf-cpu",
    )
    app.state.scanner_queue = asyncio.Queue(maxsize=2)
    app.state.master_scan_lock = asyncio.Lock()
    app.state.scanner_request_semaphore = asyncio.Semaphore(
        BACKGROUND_SCANNER_REQUEST_CONCURRENCY
    )
    instrument_catalogue.configure_runtime(
        app.state.http_client,
        app.state.external_request_semaphore,
    )
    catalogue_task = instrument_catalogue.start_background_refresh()
    app.state.redis = RedisCache()
    app.state.database = DatabaseHub()
    app.state.mongo = MongoHub()
    app.state.firebase = FirebaseHub()
    app.state.risk_guardian = risk_guardian
    app.state.opportunity_hub = OpportunityHub()
    app.state.paper_position_locks = {}
    app.state.paper_setup_locks = {}
    app.state.coindcx_adapters = {}
    app.state.master_auditor_cache = {}
    app.state.master_auditor_verdicts = {}
    app.state.market_master_statuses = {}
    startup_timestamp = datetime.now(timezone.utc).isoformat()
    for market in MASTER_STATUS_MARKETS:
        _update_master_market_statuses(
            app,
            market,
            status="SCANNING",
            state="STARTING",
            updated_at=startup_timestamp,
        )
    app.state.universe_scanner = UniverseScanner(
        http_client=app.state.http_client,
        request_semaphore=app.state.scanner_request_semaphore,
    )
    app.state.paper_lifecycle_ready = False
    app.state.news_engine = NewsEngine(
        get_settings(),
        redis=app.state.redis,
        database=app.state.database,
        mongo=app.state.mongo,
        firebase=app.state.firebase,
        http_client=app.state.http_client,
        request_semaphore=app.state.external_request_semaphore,
    )
    app.state.auto_trade_enabled = False
    # Initialize price feed manager
    price_feed_manager = get_price_feed_manager()
    app.state.price_feed_manager = price_feed_manager
    symbols_config = {
        "crypto": ["BTCUSDT", "ETHUSDT", "PAXGUSDT"],
        "india": ["NIFTY", "BANKNIFTY", "SENSEX", "BANKEX", "RELIANCE", "HDFCBANK", "TATAMOTORS", "TCS", "INFY"],
    }
    try:
        await price_feed_manager.start(symbols_config)
    except Exception as exc:
        logger.warning("Price feed manager start failed (continuing without quotes): %s", exc)
    try:
        await app.state.mongo.ensure_indexes()
    except PyMongoError:
        logger.exception("MongoDB history indexes could not be initialized")
    replication_task = (
        asyncio.create_task(_replication_worker(app.state.database))
        if app.state.database.sessions and app.state.database.backup_sessions
        else None
    )
    paper_task = (
        asyncio.create_task(_paper_position_worker(app))
        if app.state.database.enabled
        else None
    )
    news_task = (
        asyncio.create_task(_news_poll_worker(app.state.news_engine))
        if get_settings().news_auto_poll_enabled
        and get_settings().app_env.lower() == "production"
        else None
    )
    automation_task = (
        asyncio.create_task(_automation_scan_worker(app))
        if get_settings().background_scanning_enabled
        and app.state.database.enabled
        else None
    )
    scanner_queue_task = asyncio.create_task(_master_scan_queue_worker(app))
    universe_master_scan_task = asyncio.create_task(_universe_master_scan_worker(app))
    shoonya_login_task = (
        asyncio.create_task(_shoonya_login_worker(app))
        if get_settings().shoonya_daily_login_enabled
        and app.state.redis.enabled
        and all((
            get_settings().shoonya_api_key,
            get_settings().shoonya_user_id,
            get_settings().shoonya_password,
            get_settings().shoonya_totp_secret,
        ))
        else None
    )
    coindcx_watchdog_task = (
        asyncio.create_task(_coindcx_watchdog_worker(app))
        if get_settings().app_env.lower() == "production"
        and app.state.database.enabled
        else None
    )
    intraday_exit_task = (
        asyncio.create_task(_intraday_exit_worker(app))
        if get_settings().app_env.lower() != "development"
        and app.state.database.enabled
        and app.state.redis.enabled
        and get_settings().shoonya_api_key
        and get_settings().shoonya_user_id
        else None
    )
    telegram_task = (
        asyncio.create_task(telegram_callback_worker(app))
        if get_settings().telegram_bot_token
        and get_settings().telegram_admin_chat_id
        else None
    )
    # Initialize Telegram bot service and add webhook routes directly to main app
    telegram_bot_service = None
    if get_settings().telegram_bot_token:
        telegram_bot_service = get_telegram_bot_service(app)
    try:
        yield
    finally:
        for task in (
            catalogue_task,
            shoonya_login_task,
            coindcx_watchdog_task,
            automation_task,
            universe_master_scan_task,
            scanner_queue_task,
            telegram_task,
            intraday_exit_task,
        ):
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        if news_task:
            news_task.cancel()
            try:
                await news_task
            except asyncio.CancelledError:
                pass
        if paper_task:
            paper_task.cancel()
            try:
                await paper_task
            except asyncio.CancelledError:
                pass
        if replication_task:
            replication_task.cancel()
            try:
                await replication_task
            except asyncio.CancelledError:
                pass
        if telegram_bot_service:
            await telegram_bot_service.close()
        # Stop price feed manager
        if hasattr(app.state, "price_feed_manager"):
            await app.state.price_feed_manager.stop()
        await app.state.redis.close()
        await app.state.database.close()
        app.state.mongo.close()
        instrument_catalogue.configure_runtime(None, None)
        await app.state.http_client.aclose()
        await asyncio.to_thread(app.state.cpu_executor.shutdown, wait=True)


settings = get_settings()
app = FastAPI(
    title="ARAF Institutional Trading API",
    version="1.0.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

app.include_router(feeds.router)
app.include_router(ai_guardian.router)
app.include_router(ipo.router)
app.include_router(ipo.api_router)
app.include_router(terminal.router)
app.include_router(automation.router)
app.include_router(auth.router)
app.include_router(brokers.router)
app.include_router(notifications.router)
app.include_router(greeks.router)
app.include_router(engines.router)
app.include_router(risk.router)
app.include_router(scanner.router)
app.include_router(orders.router)
app.include_router(admin.router)
app.include_router(news.router)
app.include_router(preferences.router)
app.include_router(ghost_admin.router)
app.include_router(ghost_admin.activation_router)


@app.get("/health", include_in_schema=False)
async def healthcheck() -> dict:
    return {"status": "healthy", "service": "araf-intelligence"}


@app.get("/", include_in_schema=False)
async def frontend() -> FileResponse:
    return FileResponse(STATIC_ROOT / "index.html")


@app.get("/admin", include_in_schema=False)
async def admin_frontend() -> FileResponse:
    return FileResponse(LEGACY_BACKUP_ROOT / "admin index.html")


@app.get("/admin-ghost-control", include_in_schema=False)
async def ghost_admin_frontend() -> FileResponse:
    return FileResponse(_static_asset("admin-ghost-control.html"))


@app.get("/app.js", include_in_schema=False)
async def frontend_app_js() -> FileResponse:
    return FileResponse(STATIC_ROOT / "app.js", media_type="text/javascript")


@app.get("/engines.js", include_in_schema=False)
async def frontend_engines_js() -> FileResponse:
    return FileResponse(_static_asset("engines.js"), media_type="text/javascript")


@app.get("/ghost-admin.js", include_in_schema=False)
async def ghost_admin_script() -> FileResponse:
    return FileResponse(_static_asset("ghost-admin.js"), media_type="text/javascript")


@app.get("/style.css", include_in_schema=False)
async def frontend_stylesheet() -> FileResponse:
    return FileResponse(STATIC_ROOT / "style.css", media_type="text/css")


@app.get("/manifest.json", include_in_schema=False)
async def frontend_manifest() -> FileResponse:
    return FileResponse(_static_asset("manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js", include_in_schema=False)
async def frontend_service_worker() -> FileResponse:
    return FileResponse(_static_asset("sw.js"), media_type="text/javascript")
