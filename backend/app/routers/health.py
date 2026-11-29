from fastapi import APIRouter
from datetime import datetime, timezone

from ..config import get_settings
from ..schemas import HealthResponse
from ..services.scheduler import (
    is_india_market_open,
    get_india_market_status,
    get_known_holidays,
    INDIA_TIMEZONE,
)

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings = get_settings()
    # Bug fix: Wire Binance WS status independently of live_trading_enabled
    # so Admin Cockpit shows Binance WS 🟢 LIVE even in Paper mode!
    binance_ws_connected = False
    try:
        price_feed_manager = getattr(request.app.state, "price_feed_manager", None)
        if price_feed_manager:
            workers = price_feed_manager.get_worker_stats()
            for worker in workers:
                if worker.get("name") == "binance_spot":
                    binance_ws_connected = worker.get("connected", False)
                    break
    except Exception:
        binance_ws_connected = False
    return HealthResponse(
        status="ok",
        environment=settings.app_env,
        live_trading_enabled=settings.live_trading_enabled,
        binance_ws_connected=binance_ws_connected,
    )


@router.get("/market/status")
async def market_status() -> dict:
    return get_india_market_status()


@router.get("/market/holidays")
async def market_holidays(year: int | None = None) -> dict:
    return get_known_holidays(year)
