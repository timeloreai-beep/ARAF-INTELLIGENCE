import asyncio
from datetime import datetime, timedelta, timezone

from backend.app.services.price_feeds import PriceBus, PriceTick


def test_price_bus_retains_cached_price_with_accurate_stale_quality():
    bus = PriceBus()
    tick = PriceTick(
        symbol="BTCUSDT",
        price=50000,
        timestamp=datetime.now(timezone.utc) - timedelta(seconds=20),
    )
    asyncio.run(bus.publish(tick))

    cached = bus.get_latest("BTCUSDT")

    assert cached is not tick
    assert cached.price == 50000
    assert cached.quality == "STALE"
    assert tick.quality == "LIVE"

    tick.timestamp -= timedelta(seconds=50)
    assert bus.get_latest("BTCUSDT").quality == "OFFLINE"
