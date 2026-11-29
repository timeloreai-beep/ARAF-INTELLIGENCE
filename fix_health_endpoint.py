with open('D:\\ARAF INTELLIGENCE\\backend\\app\\routers\\health.py', 'r') as f:
    content = f.read()

# Modify the health endpoint to include Binance WS status independently of live_trading_enabled
old_health = '''@router.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    settings = get_settings()
    return HealthResponse(
        status="ok",
        environment=settings.app_env,
        live_trading_enabled=settings.live_trading_enabled,
    )'''

new_health = '''@router.get("/health", response_model=HealthResponse)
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
    )'''

if old_health in content:
    content = content.replace(old_health, new_health)
    print('Fixed /health endpoint: Binance WS status independent of live_trading_enabled')
else:
    print('WARNING: Could not find health endpoint pattern')
    # Show actual content
    print(content[:500])

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\routers\\health.py', 'w') as f:
    f.write(content)

print('Health endpoint fixes applied')
