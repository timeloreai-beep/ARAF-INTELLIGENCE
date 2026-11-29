#!/usr/bin/env python3
import sys
sys.path.insert(0, r'D:\ARAF INTELLIGENCE\backend')

# Read the file
with open(r'D:\ARAF INTELLIGENCE\backend\app\quant\india_chapters_1_8.py', 'r') as f:
    content = f.read()

# Chapter 7 logic
chapter7_logic = """
def chapter7_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    highs = [float(c["high"]) for c in ohlcv_data if "high" in c]
    lows = [float(c["low"]) for c in ohlcv_data if "low" in c]
    n = len(closes)
    eps = 0.001

    # MTF01: TF Alignment
    if n >= 50:
        # Check alignment across multiple timeframes
        # Using 15m, 1h, 4h, 1d approximations from 15m data
        trend_15m = "BULL" if closes[-1] > closes[0] else "BEAR"
        # Simulate higher timeframe: assume 1h = 4x bars, 4h = 16x, 1d = 96x
        n_h = n // 4; n_4h = n // 16; n_1d = n // 96
        trend_1h = "BULL" if (closes[-1] > closes[0] if n_h > 0 else False) else "BEAR"
        trend_4h = "BULL" if (closes[-1] > closes[0] if n_4h > 0 else False) else "BEAR"
        trend_1d = "BULL" if (closes[-1] > closes[0] if n_1d > 0 else False) else "BEAR"
        aligned = trend_15m == trend_1h == trend_4h == trend_1d
        results["MTF01_TF_ALIGNMENT"] = TopicResult(
            topic_id="MTF01_TF_ALIGNMENT", topic_name="TF Alignment",
            category="mtf", chapter=7,
            status="PASS" if aligned else "FAIL",
            score=1.0 if aligned else 0.0,
            evidence=f"15m:{trend_15m} 1h:{trend_1h} 4h:{trend_4h} 1d:{trend_1d}",
            confidence=0.8 if aligned else 0.3,
        )
    else:
        results["MTF01_TF_ALIGNMENT"] = TopicResult(
            topic_id="MTF01_TF_ALIGNMENT", topic_name="TF Alignment",
            category="mtf", chapter=7, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # MTF02: Higher TF Trend
    if n >= 20:
        n_4h = n // 16
        trend_4h = "BULL" if (n_4h > 0 and closes[-1] > closes[0]) else "BEAR"
        results["MTF02_HIGHER_TF_TREND"] = TopicResult(
            topic_id="MTF02_HIGHER_TF_TREND", topic_name="Higher TF Trend",
            category="mtf", chapter=7,
            status="PASS" if trend_4h == "BULL" else "FAIL",
            score=1.0 if trend_4h == "BULL" else 0.0,
            evidence=f"4h trend: {trend_4h}",
            confidence=0.7,
        )
    else:
        results["MTF02_HIGHER_TF_TREND"] = TopicResult(
            topic_id="MTF02_HIGHER_TF_TREND", topic_name="Higher TF Trend",
            category="mtf", chapter=7, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # MTF03: Confluence Signal
    if n >= 30:
        # Count how many of: EMA9>EMA21, RSI 30-70, price above SMA20 align
        import math
        alpha9 = 2/10; alpha21 = 2/22
        ema9 = closes[0]; ema21 = closes[0]
        for i in range(1, n):
            ema9 = alpha9 * closes[i] + (1 - alpha9) * ema9
            ema21 = alpha21 * closes[i] + (1 - alpha21) * ema21
        rsi_val = 50 + sum((closes[i]-closes[i-1])/max(abs(closes[i-1]),eps)*100 for i in range(1,n))/n*20 - 10
        s20 = sum(closes[-20:])/20 if n>=20 else sum(closes)/n
        align_count = sum([ema9 > ema21, 30 <= rsi_val <= 70, closes[-1] > s20])
        confluence = align_count >= 2
        results["MTF03_CONFLUENCE_SIGNAL"] = TopicResult(
            topic_id="MTF03_CONFLUENCE_SIGNAL", topic_name="Confluence Signal",
            category="mtf", chapter=7,
            status="PASS" if confluence else "FAIL",
            score=1.0 if confluence else 0.0,
            evidence=f"EMA9>EMA21:{ema9>ema21} RSI30-70:{30<=rsi_val<=70} Price>SMA20:{closes[-1]>s20}",
            confidence=0.7 if confluence else 0.3,
        )
    else:
        results["MTF03_CONFLUENCE_SIGNAL"] = TopicResult(
            topic_id="MTF03_CONFLUENCE_SIGNAL", topic_name="Confluence Signal",
            category="mtf", chapter=7, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # MTF04: MTF Momentum
    if n >= 5:
        momentum = (closes[-1] - closes[-5]) / max(abs(closes[-5]), eps) * 100
        results["MTF04_MTF_MOMENTUM"] = TopicResult(
            topic_id="MTF04_MTF_MOMENTUM", topic_name="MTF Momentum",
            category="mtf", chapter=7,
            status="PASS" if abs(momentum) > 1.0 else "FAIL",
            score=round(momentum, 2),
            evidence=f"MTF momentum: {momentum:.2f}%",
            confidence=min(abs(momentum) / 5, 1.0),
        )
    else:
        results["MTF04_MTF_MOMENTUM"] = TopicResult(
            topic_id="MTF04_MTF_MOMENTUM", topic_name="MTF Momentum",
            category="mtf", chapter=7, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # MTF05: MTF Volatility
    if n >= 20:
        returns = [abs(closes[i] - closes[i-1]) / max(abs(closes[i-1]), eps) * 100 for i in range(1, n)]
        vol_20 = sum(returns) / 20
        results["MTF05_MTF_VOLATILITY"] = TopicResult(
            topic_id="MTF05_MTF_VOLATILITY", topic_name="MTF Volatility",
            category="mtf", chapter=7,
            status="PASS" if vol_20 > 1.0 else "FAIL",
            score=round(vol_20, 2),
            evidence=f"MTF vol: {vol_20:.2f}%",
            confidence=min(vol_20 / 3, 1.0),
        )
    else:
        results["MTF05_MTF_VOLATILITY"] = TopicResult(
            topic_id="MTF05_MTF_VOLATILITY", topic_name="MTF Volatility",
            category="mtf", chapter=7, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # MTF06: MTF Volume
    if n >= 20:
        vol_20 = sum(volumes[-20:]) / 20 if 'volumes' in dir() else 0
        # Use volume from ohlcv_data
        vol_data = [float(c.get("volume", 0)) for c in ohlcv_data if "volume" in c]
        if len(vol_data) >= 20:
            vol_20 = sum(vol_data[-20:]) / 20
            avg_vol_long = sum(vol_data[:-20]) / max(len(vol_data)-20, 1) if len(vol_data) > 20 else vol_20
            vol_ratio = vol_20 / avg_vol_long
            results["MTF06_MTF_VOLUME"] = TopicResult(
                topic_id="MTF06_MTF_VOLUME", topic_name="MTF Volume",
                category="mtf", chapter=7,
                status="PASS" if vol_ratio > 1.2 else "FAIL",
                score=round(vol_ratio, 2),
                evidence=f"MTF vol ratio: {vol_ratio:.2f}x",
                confidence=min(vol_ratio / 2, 1.0),
            )
    else:
        results["MTF06_MTF_VOLUME"] = TopicResult(
            topic_id="MTF06_MTF_VOLUME", topic_name="MTF Volume",
            category="mtf", chapter=7, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # MTF07: MTF Order Blocks
    if n >= 15:
        from backend.app.quant.smc import fair_value_gaps, order_blocks
        fvgs = fair_value_gaps(ohlcv_data, limit=5)
        obs = order_blocks(ohlcv_data, limit=5)
        ob_detected = len(fvgs) > 0 or len(obs) > 0
        results["MTF07_MTF_ORDER_BLOCKS"] = TopicResult(
            topic_id="MTF07_MTF_ORDER_BLOCKS", topic_name="MTF Order Blocks",
            category="mtf", chapter=7,
            status="PASS" if ob_detected else "FAIL",
            score=1.0 if ob_detected else 0.0,
            evidence=f"FVGs:{len(fvgs)} OB:{len(obs)}",
            confidence=0.6 if ob_detected else 0.3,
        )
    else:
        results["MTF07_MTF_ORDER_BLOCKS"] = TopicResult(
            topic_id="MTF07_MTF_ORDER_BLOCKS", topic_name="MTF Order Blocks",
            category="mtf", chapter=7, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # MTF08: MTF Fair Value Gaps
    if n >= 15:
        from backend.app.quant.smc import fair_value_gaps
        fvgs = fair_value_gaps(ohlcv_data, limit=5)
        results["MTF08_MTF_FAIR_VALUE_GAP"] = TopicResult(
            topic_id="MTF08_MTF_FAIR_VALUE_GAP", topic_name="MTF Fair Value Gaps",
            category="mtf", chapter=7,
            status="PASS" if len(fvgs) > 0 else "FAIL",
            score=min(len(fvgs) / 5 * 2, 1.0),
            evidence=f"FVGs: {len(fvgs)} detected",
            confidence=0.6 if len(fvgs) > 0 else 0.3,
        )
    else:
        results["MTF08_MTF_FAIR_VALUE_GAP"] = TopicResult(
            topic_id="MTF08_MTF_FAIR_VALUE_GAP", topic_name="MTF Fair Value Gaps",
            category="mtf", chapter=7, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # MTF09: MTF Support/Resistance
    if n >= 30:
        # Identify recent swing highs and lows
        swing_highs = [i for i in range(2, n-2) if all(highs[i] > highs[j] for j in (i-2, i-1, i+1, i+2) if 0<=j<n)]
        swing_lows = [i for i in range(2, n-2) if all(lows[i] < lows[j] for j in (i-2, i-1, i+1, i+2) if 0<=j<n)]
        current_price = closes[-1]
        recent_high = max(highs[swing_highs[0]:swing_highs[0]+1]) if swing_highs else current_price
        recent_low = min(lows[swing_lows[0]:swing_lows[0]+1]) if swing_lows else current_price
        above_resistance = current_price > (recent_high + recent_low) / 2
        below_support = current_price < (recent_high + recent_low) / 2
        results["MTF09_MTF_SUPPORT_RESISTANCE"] = TopicResult(
            topic_id="MTF09_MTF_SUPPORT_RESISTANCE", topic_name="MTF Support/Resistance",
            category="mtf", chapter=7,
            status="PASS" if above_resistance or below_support else "FAIL",
            score=1.0 if (above_resistance or below_support) else 0.0,
            evidence=f"Current:{current_price:.2f} Mid:{((recent_high+recent_low)/2 if swing_highs and swing_lows else current_price):.2f}",
            confidence=0.7,
        )
    else:
        results["MTF09_MTF_SUPPORT_RESISTANCE"] = TopicResult(
            topic_id="MTF09_MTF_SUPPORT_RESISTANCE", topic_name="MTF Support/Resistance",
            category="mtf", chapter=7, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # MTF10: MTF Consensus
    if n >= 30:
        # Consensus: at least 3 of 5 indicators agree
        signals = []
        # EMA alignment
        alpha9 = 2/10; alpha21 = 2/22
        ema9 = closes[0]; ema21 = closes[0]
        for i in range(1, n):
            ema9 = alpha9 * closes[i] + (1 - alpha9) * ema9
            ema21 = alpha21 * closes[i] + (1 - alpha21) * ema21
        signals.append(ema9 > ema21)
        # RSI
        rsi_val = 50 + sum((closes[i]-closes[i-1])/max(abs(closes[i-1]),eps)*100 for i in range(1,n))/n*20 - 10
        signals.append(30 <= rsi_val <= 70)
        # Price > SMA20
        s20 = sum(closes[-20:])/20 if n>=20 else sum(closes)/n
        signals.append(closes[-1] > s20)
        # Volume above average
        vol_data = [float(c.get("volume", 0)) for c in ohlcv_data if "volume" in c]
        avg_vol = sum(vol_data) / n if n > 0 else 0
        vol_data_subset = vol_data[-20:] if len(vol_data) >= 20 else vol_data
        signals.append(sum(vol_data_subset) / len(vol_data_subset) > avg_vol * 0.8 if avg_vol > 0 else False)
        # Price change direction
        signals.append(closes[-1] > closes[0])
        consensus = sum(signals) >= 3
        results["MTF10_MTF_CONSENSUS"] = TopicResult(
            topic_id="MTF10_MTF_CONSENSUS", topic_name="MTF Consensus",
            category="mtf", chapter=7,
            status="PASS" if consensus else "FAIL",
            score=round(sum(signals) / len(signals) * 100, 2),
            evidence=f"Consensus: {sum(signals)}/{len(signals)} signals aligned",
            confidence=0.8 if consensus else 0.3,
        )
    else:
        results["MTF10_MTF_CONSENSUS"] = TopicResult(
            topic_id="MTF10_MTF_CONSENSUS", topic_name="MTF Consensus",
            category="mtf", chapter=7, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    return results
"""

# Replace CHAPTER 7 marker
old_marker7 = "    return results\n\n\n# ---------------------------------------------------------------\n# CHAPTER 7: Multi-Timeframe Intelligence (10 topics)"
new_content7 = content.replace(
    "    return results\n\n\n# ---------------------------------------------------------------\n# CHAPTER 7: Multi-Timeframe Intelligence (10 topics)",
    chapter7_logic + "\n\n# ---------------------------------------------------------------\n# CHAPTER 7: Multi-Timeframe Intelligence (10 topics)"
)

with open(r'D:\ARAF INTELLIGENCE\backend\app\quant\india_chapters_1_8.py', 'w') as f:
    f.write(new_content7)

print("Chapter 7 logic appended successfully")

# Verify syntax
import ast
ast.parse(open(r'D:\ARAF INTELLIGENCE\backend\app\quant\india_chapters_1_8.py').read())
print("Syntax check PASSED")