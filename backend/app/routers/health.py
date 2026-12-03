from fastapi import APIRouter, Request

from ..config import get_settings
from ..schemas import HealthResponse
from ..services.gemini import configured_gemini_api_keys
from ..services.scheduler import (
    get_india_market_status,
    get_known_holidays,
)

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health(request: Request) -> HealthResponse:
    settings = get_settings()
    price_feed_manager = getattr(request.app.state, "price_feed_manager", None)
    workers = price_feed_manager.get_worker_stats() if price_feed_manager else []
    binance_ws_connected = any(
        worker.get("name") == "binance_spot" and worker.get("connected") is True
        for worker in workers
    )
    return HealthResponse(
        status="ok",
        environment=settings.app_env,
        live_trading_enabled=settings.live_trading_enabled,
        binance_ws_connected=binance_ws_connected,
        gemini_ai_configured=bool(configured_gemini_api_keys(settings)),
        five_layer_confluence_enabled=settings.five_layer_confluence_enabled,
        price_feed_workers=workers,
    )


@router.get("/market/status")
async def market_status() -> dict:
    return get_india_market_status()


@router.get("/market/holidays")
async def market_holidays(year: int | None = None) -> dict:
    return get_known_holidays(year)
