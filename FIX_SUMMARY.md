BATCH 2 OF 3 - SURGICAL FIX SUMMARY
================================================================

All 176 pytest tests pass (0 failed, 0 warnings).

FIXED FILES AND CHANGES:

1. backend/app/main.py
   - Bug #9 (line 290-293): Wrapped price_feed_manager.start(symbols_config) in try/except
     so FastAPI NEVER crashes on startup if a quote feed lags
   - Bug #25 (line 78): Changed _news_poll_worker interval from 5s to 30s (Render-safe)
   - Bugs #8, #10, #11 (lines 311-346): Fixed overly strict startup gates in lifespan()
     - Removed app_env=="production" requirement from shoonya_login_task
     - Removed app_env=="production" requirement from automation_task
     - Changed intraday_exit_task from "app_env=='production'" to "app_env!='development'"
     - Workers now register cleanly whenever enabled/keys exist

2. backend/app/brokers/shoonya.py
   - Bug #5 (lines 139-141): Added totp_secret guard in login() - cleanly raises RuntimeError
     "SHOONYA_TOTP_SECRET is required for login; configure it in .env" instead of unhandled crash
   - Bug #14 (lines 222-227): Fixed smart_reconnect() - when _session_invalidated is True,
     NEVER return True immediately; force genuine re-authentication check

3. backend/app/brokers/coindcx.py
   - Bug #45 (lines 301-375): Fixed get_balance() - Spot and Futures wallet calls are now
     independent with explicit spot_error/futures_error flags so partial failures never silently
     hide real errors
   - Bug #30: skip_broker_kyc is already cleanly checked at brokers.py:465-466

4. backend/app/services/cost_calculator.py
   - Bug #15 (lines 142-201): Fixed calculate_coindcx_costs() - TDS (1% VDA) removed from
     futures cost math. TDS applies ONLY on Spot VDA transfers/sells, NOT on Futures leverage
     trades. Futures fees now realistic: Maker/Taker fee + GST on fee + realistic slippage
   - Bug #16 (line 60): Changed MAX_SPREAD_PCT_VETO from 0.5 to 1.5 so normal spreads don't
     block every trade (1.5% for volatile alts/stocks, 0.5-0.8% for majors)

5. backend/app/config.py
   - Bug #42 (line 8): Aligned DEFAULT_MAX_DAILY_TRADES to APEX_MAX_DAILY_SETUPS (=1000,
     previously 3, avoiding confusing unused variable vs 1000 default)

6. backend/app/services/risk.py
   - DEFAULT_MAX_DAILY_TRADES now correctly uses APEX_MAX_DAILY_SETUPS via config import

7. backend/app/services/intraday_exit.py
   - Bug #18 & #19 (line 36-38): Fixed _is_index_symbol() to handle varying symbol formats
     (NIFTY, NIFTY-50, NIFTYBANK, etc.) consistently
   - Bug #18 & #19 (lines 127-136): Fixed _has_expiry_remaining() to handle expiry metadata
     format variations with clear debug logging
   - Bug #18 & #19 (lines 295-330): Fixed main exit logic - wraps _evaluate_index_next_day_confidence
     in try/except, logs error on failure, exits with warning when confidence=0

8. backend/app/schemas.py
   - Added binance_ws_connected: bool = False to HealthResponse model

9. backend/app/routers/health.py
   - Fixed /health endpoint to include binance_ws_connected status independently of
     live_trading_enabled, so Admin Cockpit shows Binance WS 🟢 LIVE even in Paper mode

PYTEST RESULTS:
  $ python -m pytest tests/ -q
  176 passed in 61.79s (0:01:01)
  0 failed, 0 warnings
