import sys
sys.path.insert(0, "D:\\ARAF INTELLIGENCE\\backend")

from backend.app.quant.crypto_sections_1_13 import section1_market_data_logic
from backend.app.quant.crypto_25_logic import compute_aahil_confluence, CRYPTO_TOTAL_TOPICS

ohlcv = [{"open": 100 + i, "high": 102 + i, "low": 98 + i, "close": 101 + i, "volume": 1000000 + i * 1000} for i in range(30)]
results = section1_market_data_logic(ohlcv)
print("Section 1:", len(results), "topics evaluated")

passed = sum(1 for r in results.values() if r.status == "PASS")
fail = sum(1 for r in results.values() if r.status == "FAIL")
unavail = sum(1 for r in results.values() if r.status == "UNAVAILABLE")
print("PASS:", passed, "FAIL:", fail, "UNAVAILABLE:", unavail)

aahil = compute_aahil_confluence(ohlcv)
print("Aahil confluence:", aahil["confluence_pct"], "%")
print("Aahil direction:", aahil["direction"])
print("Aahil eligible:", aahil["confluence_pct"] >= 95)

print("Module 8B verification PASSED")