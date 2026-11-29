#!/usr/bin/env python3
import sys
sys.path.insert(0, r'D:\ARAF INTELLIGENCE\backend')

# Read the file
with open(r'D:\ARAF INTELLIGENCE\backend\app\quant\india_chapters_1_8.py', 'r') as f:
    content = f.read()

# Chapter 6 logic
chapter6_logic = """
def chapter6_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    highs = [float(c["high"]) for c in ohlcv_data if "high" in c]
    lows = [float(c["low"]) for c in ohlcv_data if "low" in c]
    n = len(closes)
    eps = 0.001

    # VI01: ATR Basic
    if n > 14:
        from backend.app.quant.indicators import atr
        atr_val = atr(closes, 14)
        results["VI01_ATR_BASIC"] = TopicResult(
            topic_id="VI01_ATR_BASIC", topic_name="ATR Basic",
            category="volatility", chapter=6,
            status="PASS" if atr_val is not None else "FAIL",
            score=round(atr_val or 0, 2),
            evidence=f"ATR 14: {atr_val:.2f}",
            confidence=1.0 if atr_val is not None else 0.0,
        )
    else:
        results["VI01_ATR_BASIC"] = TopicResult(
            topic_id="VI01_ATR_BASIC", topic_name="ATR Basic",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI02: Volatility Regime
    if n > 20:
        returns = [_safe_div(closes[i] - closes[i-1], abs(closes[i-1])) * 100 for i in range(1, n)]
        recent_vol = sum(r**2 for r in returns[-10:]) / 10
        historical_vol = sum(r**2 for r in returns) / len(returns)
        regime = "HIGH" if recent_vol > historical_vol * 1.5 else "LOW"
        results["VI02_VOLATILITY_REGIME"] = TopicResult(
            topic_id="VI02_VOLATILITY_REGIME", topic_name="Volatility Regime",
            category="volatility", chapter=6,
            status="PASS" if regime == "HIGH" else "FAIL",
            score=1.0 if regime == "HIGH" else 0.0,
            evidence=f"Regime: {regime} (recent:{recent_vol:.2f} hist:{historical_vol:.2f})",
            confidence=0.8,
        )
    else:
        results["VI02_VOLATILITY_REGIME"] = TopicResult(
            topic_id="VI02_VOLATILITY_REGIME", topic_name="Volatility Regime",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI03: Volatility Squeeze
    if n > 30:
        s20 = sum(closes[-20:]) / 20
        std20 = (sum((c - s20)**2 for c in closes[-20:]) / 20) ** 0.5
        s10 = sum(closes[-10:]) / 10
        std10 = (sum((c - s10)**2 for c in closes[-10:]) / 10) ** 0.5
        squeeze = std10 < std20 * 0.5
        results["VI03_VOLATILITY_SQUEEZE"] = TopicResult(
            topic_id="VI03_VOLATILITY_SQUEEZE", topic_name="Volatility Squeeze",
            category="volatility", chapter=6,
            status="PASS" if squeeze else "FAIL",
            score=1.0 if squeeze else 0.0,
            evidence=f"Squeeze: std10:{std10:.2f} std20:{std20:.2f}",
            confidence=0.7 if squeeze else 0.3,
        )
    else:
        results["VI03_VOLATILITY_SQUEEZE"] = TopicResult(
            topic_id="VI03_VOLATILITY_SQUEEZE", topic_name="Volatility Squeeze",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI04: True Range
    if n >= 2:
        tr = max(highs[-1] - lows[-1], abs(highs[-1] - closes[-2]), abs(lows[-1] - closes[-2]))
        results["VI04_TRUE_RANGE"] = TopicResult(
            topic_id="VI04_TRUE_RANGE", topic_name="True Range",
            category="volatility", chapter=6,
            status="PASS" if n >= 2 else "FAIL",
            score=round(tr, 2),
            evidence=f"True Range: {tr:.2f}",
            confidence=0.8 if n >= 2 else 0.3,
        )
    else:
        results["VI04_TRUE_RANGE"] = TopicResult(
            topic_id="VI04_TRUE_RANGE", topic_name="True Range",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI05: Volatility Breakout
    if n >= 5:
        high_range = max(highs[-5:]) - min(lows[-5:])
        close_change = abs(closes[-1] - closes[-5])
        breakout = close_change > high_range * 0.3
        results["VI05_VOLATILITY_BREAKOUT"] = TopicResult(
            topic_id="VI05_VOLATILITY_BREAKOUT", topic_name="Volatility Breakout",
            category="volatility", chapter=6,
            status="PASS" if breakout else "FAIL",
            score=1.0 if breakout else 0.0,
            evidence=f"Breakout: closeChange:{close_change:.2f} highRange:{high_range:.2f}",
            confidence=0.7 if breakout else 0.3,
        )
    else:
        results["VI05_VOLATILITY_BREAKOUT"] = TopicResult(
            topic_id="VI05_VOLATILITY_BREAKOUT", topic_name="Volatility Breakout",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI06: Volatility Decline
    if n >= 10:
        vol_10 = sum(volumes[-10:]) / 10
        vol_5 = sum(volumes[-5:]) / 5
        declining = vol_10 < vol_5 * 0.8
        results["VI06_VOLATILITY_DECLINE"] = TopicResult(
            topic_id="VI06_VOLATILITY_DECLINE", topic_name="Volatility Decline",
            category="volatility", chapter=6,
            status="PASS" if declining else "FAIL",
            score=1.0 if declining else 0.0,
            evidence=f"Decline: vol10:{vol_10:.0f} vol5:{vol_5:.0f}",
            confidence=0.7 if declining else 0.3,
        )
    else:
        results["VI06_VOLATILITY_DECLINE"] = TopicResult(
            topic_id="VI06_VOLATILITY_DECLINE", topic_name="Volatility Decline",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI07: Volatility Spike
    if n >= 3 and volumes[-1] > 0:
        avg_vol = sum(volumes[-5:-1]) / max(len(volumes[-5:-1]), 1)
        vol_ratio = volumes[-1] / avg_vol
        price_move = abs(closes[-1] - closes[-2])
        spike = vol_ratio > 3.0 and price_move / max(abs(closes[-2]), eps) * 100 > 3.0
        results["VI07_VOLATILITY_SPIKE"] = TopicResult(
            topic_id="VI07_VOLATILITY_SPIKE", topic_name="Volatility Spike",
            category="volatility", chapter=6,
            status="PASS" if spike else "FAIL",
            score=3.0 if spike else -1.0,
            evidence=f"Spike: Ratio:{vol_ratio:.2f}x Move:{price_move/max(abs(closes[-2]),eps)*100:.2f}%",
            confidence=0.8 if spike else 0.3,
        )
    else:
        results["VI07_VOLATILITY_SPIKE"] = TopicResult(
            topic_id="VI07_VOLATILITY_SPIKE", topic_name="Volatility Spike",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI08: Implied vs Real Volatility
    if n > 30 and volumes[-1] > 0:
        close_vol = (sum((closes[i] - closes[i-1])**2 for i in range(1, n)) / (n-1)) ** 0.5
        results["VI08_IMPLIED_VS_REAL"] = TopicResult(
            topic_id="VI08_IMPLIED_VS_REAL", topic_name="Implied vs Real Vol",
            category="volatility", chapter=6,
            status="PASS" if close_vol > 15 else "FAIL",
            score=round(close_vol, 2),
            evidence=f"Close vol: {close_vol:.2f}%",
            confidence=0.6,
        )
    else:
        results["VI08_IMPLIED_VS_REAL"] = TopicResult(
            topic_id="VI08_IMPLIED_VS_REAL", topic_name="Implied vs Real Vol",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI09: Volume-Volatility Correlation
    if n >= 20:
        returns = [_safe_div(closes[i] - closes[i-1], abs(closes[i-1])) * 100 for i in range(1, n)]
        vol_changes = [abs(volumes[i] - volumes[i-1]) / max(volumes[i-1], eps) * 100 for i in range(1, n)]
        n_ = len(returns)
        corr_num = sum(r * v for r, v in zip(returns, vol_changes))
        corr_den = (sum(r**2 for r in returns) * sum(v**2 for v in vol_changes)) ** 0.5
        corr = corr_num / corr_den if corr_den > 0 else 0
        results["VI09_VOLUME_VOLATILITY_CORRELATION"] = TopicResult(
            topic_id="VI09_VOLUME_VOLATILITY_CORRELATION", topic_name="Volume-Volatility Correlation",
            category="volatility", chapter=6,
            status="PASS" if abs(corr) > 0.3 else "FAIL",
            score=round(corr * 100, 2),
            evidence=f"Correlation: {corr:.2f}",
            confidence=min(abs(corr), 1.0),
        )
    else:
        results["VI09_VOLUME_VOLATILITY_CORRELATION"] = TopicResult(
            topic_id="VI09_VOLUME_VOLATILITY_CORRELATION", topic_name="Volume-Volatility Correlation",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI10: Volatility Percentile
    if n > 50:
        returns = [_safe_div(closes[i] - closes[i-1], abs(closes[i-1])) * 100 for i in range(1, n)]
        vol_list = [abs(r) for r in returns]
        percentile_95 = sorted(vol_list)[int(len(vol_list) * 0.95)]
        current_vol = (sum((closes[i] - closes[i-1])**2 for i in range(1, n)) / (n-1)) ** 0.5 if n > 1 else 0
        perc = current_vol / percentile_95 * 100 if percentile_95 > 0 else 0
        results["VI10_Volatility_percentile"] = TopicResult(
            topic_id="VI10_Volatility_percentile", topic_name="Volatility Percentile",
            category="volatility", chapter=6,
            status="PASS" if perc > 80 else "FAIL",
            score=round(perc, 2),
            evidence=f"Vol percentile: {perc:.1f}%",
            confidence=0.7,
        )
    else:
        results["VI10_Volatility_percentile"] = TopicResult(
            topic_id="VI10_Volatility_percentile", topic_name="Volatility Percentile",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI11: Volatility Rank
    if n > 50:
        returns = [_safe_div(closes[i] - closes[i-1], abs(closes[i-1])) * 100 for i in range(1, n)]
        vol_list = [abs(r) for r in returns]
        current_vol = (sum((closes[i] - closes[i-1])**2 for i in range(1, n)) / (n-1)) ** 0.5 if n > 1 else 0
        rank = sum(1 for v in vol_list if v < current_vol) / len(vol_list) * 100
        results["VI11_Volatility_rank"] = TopicResult(
            topic_id="VI11_Volatility_rank", topic_name="Volatility Rank",
            category="volatility", chapter=6,
            status="PASS" if rank > 75 else "FAIL",
            score=round(rank, 2),
            evidence=f"Vol rank: {rank:.1f}% (above {rank:.1f}% of history)",
            confidence=0.7,
        )
    else:
        results["VI11_Volatility_rank"] = TopicResult(
            topic_id="VI11_Volatility_rank", topic_name="Volatility Rank",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI12: Ultimate Oscillator
    if n >= 4:
        typical_price = [(highs[i] + lows[i] + closes[i]) / 3 for i in range(n)]
        tp = typical_price
        bp = [tp[i] - min(tp[i-1], tp[i]) if i > 0 else 0 for i in range(n)]
        avg7 = sum(bp[-7:-1]) / 6 if len(bp) >= 7 else 0
        avg14 = sum(bp[-14:-1]) / 13 if len(bp) >= 14 else 0
        avg28 = sum(bp[-28:-1]) / 27 if len(bp) >= 28 else 0
        coeff = 4 * avg7 + 2 * avg14 + avg28 if (avg7 + avg14 + avg28) > 0 else 0
        ucc = coeff > 0 and ((avg7 * 4 + avg14 * 2 + avg28) / coeff) * 100 if coeff > 0 else 0
        results["VI12_ULTIMATE_OSCILLATOR"] = TopicResult(
            topic_id="VI12_ULTIMATE_OSCILLATOR", topic_name="Ultimate Oscillator",
            category="volatility", chapter=6,
            status="PASS" if ucc > 50 else "FAIL",
            score=round(ucc, 2),
            evidence=f"UOO: {ucc:.2f}",
            confidence=0.7,
        )
    else:
        results["VI12_ULTIMATE_OSCILLATOR"] = TopicResult(
            topic_id="VI12_ULTIMATE_OSCILLATOR", topic_name="Ultimate Oscillator",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI13: Elder Ray
    if n >= 10:
        # EMA10 calculation
        import math
        alpha = 2 / 11
        ema10 = closes[0]
        for i in range(1, n):
            ema10 = alpha * closes[i] + (1 - alpha) * ema10
        momentum = closes[-1] - ema10
        results["VI13_ELDER_RAY"] = TopicResult(
            topic_id="VI13_ELDER_RAY", topic_name="Elder Ray",
            category="volatility", chapter=6,
            status="PASS" if momentum > 0 else "FAIL",
            score=round(momentum, 2),
            evidence=f"ERP: {momentum:.2f} (Price - EMA10)",
            confidence=0.7,
        )
    else:
        results["VI13_ELDER_RAY"] = TopicResult(
            topic_id="VI13_ELDER_RAY", topic_name="Elder Ray",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI14: Chop Score
    if n >= 20:
        returns = [closes[i] - closes[i-1] for i in range(1, n)]
        total_change = sum(abs(r) for r in returns)
        net_change = closes[-1] - closes[0]
        chop = total_change / max(abs(net_change), eps) * 100 if net_change != 0 else 100
        chop_score = "CHOP" if chop > 60 else "TREND"
        results["VI14_CHOP_SCORE"] = TopicResult(
            topic_id="VI14_CHOP_SCORE", topic_name="Chop Score",
            category="volatility", chapter=6,
            status="PASS" if chop < 50 else "FAIL",
            score=round(chop, 2),
            evidence=f"Chop: {chop:.1f}% ({chop_score})",
            confidence=0.7,
        )
    else:
        results["VI14_CHOP_SCORE"] = TopicResult(
            topic_id="VI14_CHOP_SCORE", topic_name="Chop Score",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VI15: Volatility Adjusted VaR
    if n >= 20:
        sorted_returns = sorted([_safe_div(closes[i] - closes[i-1], abs(closes[i-1])) * 100 for i in range(1, n)])
        VaR_index = int(len(sorted_returns) * 0.05)
        VaR = sorted_returns[VaR_index] if VaR_index < len(sorted_returns) else sorted_returns[0]
        results["VI15_Volatility_adjusted_VaR"] = TopicResult(
            topic_id="VI15_Volatility_adjusted_VaR", topic_name="Volatility Adjusted VaR",
            category="volatility", chapter=6,
            status="PASS" if VaR < 0 else "FAIL",
            score=round(abs(VaR), 2),
            evidence=f"VaR 95%: {VaR:.2f}%",
            confidence=0.8,
        )
    else:
        results["VI15_Volatility_adjusted_VaR"] = TopicResult(
            topic_id="VI15_Volatility_adjusted_VaR", topic_name="Volatility Adjusted VaR",
            category="volatility", chapter=6, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    return results
"""

# Replace CHAPTER 6 marker with chapter 6 content
# Find the CHAPTER 5 end and CHAPTER 6 start
# The file has: ...chapter5_logic... then CHAPTER 6 marker
old_marker6 = "    return results\n\n\n# ---------------------------------------------------------------\n# CHAPTER 6: Volatility Intelligence (15 topics)"
new_content6 = content.replace(
    "    return results\n\n\n# ---------------------------------------------------------------\n# CHAPTER 6: Volatility Intelligence (15 topics)",
    chapter6_logic + "\n\n# ---------------------------------------------------------------\n# CHAPTER 6: Volatility Intelligence (15 topics)"
)

with open(r'D:\ARAF INTELLIGENCE\backend\app\quant\india_chapters_1_8.py', 'w') as f:
    f.write(new_content6)

print("Chapter 6 logic appended successfully")

# Verify syntax
import ast
ast.parse(open(r'D:\ARAF INTELLIGENCE\backend\app\quant\india_chapters_1_8.py').read())
print("Syntax check PASSED")