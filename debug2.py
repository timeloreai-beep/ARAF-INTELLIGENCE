import sys
sys.path.insert(0, 'D:\\ARAF INTELLIGENCE')

from backend.app.config import APEX_MAX_DAILY_SETUPS, DEFAULT_MAX_DAILY_TRADES, get_settings
from backend.app.services.risk import RiskGuardian

print(f"APEX_MAX_DAILY_SETUPS = {APEX_MAX_DAILY_SETUPS}")
print(f"DEFAULT_MAX_DAILY_TRADES = {DEFAULT_MAX_DAILY_TRADES}")
print(f"settings.max_daily_trades = {get_settings().max_daily_trades}")

guardian = RiskGuardian()
print(f"guardian.max_daily_trades = {guardian.max_daily_trades}")

state = guardian.get_state("default-cap-user")
print(f"state.max_trades_per_day = {state.max_trades_per_day}")
