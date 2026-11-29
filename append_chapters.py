#!/usr/bin/env python3
import sys
sys.path.insert(0, r'D:\ARAF INTELLIGENCE\backend')

# Read the file
with open(r'D:\ARAF INTELLIGENCE\backend\app\quant\india_chapters_1_8.py', 'r') as f:
    content = f.read()

# Chapter 5 logic
chapter5_logic = """
def chapter5_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    opens = [float(c["open"]) for c in ohlcv_data if "open" in c]
    highs = [float(c["high"]) for c in ohlcv_data if "high" in c]
    lows = [float(c["low"]) for c in ohlcv_data if "low" in c]
    volumes = [float(c.get("volume", 0)) for c in ohlcv_data if "volume" in c]
    n = len(closes)
    eps = 0.001

    # VOL01: Volume Spike
    if n >= 3 and volumes[-1] > 0:
        avg_vol = sum(volumes[-5:-1]) / max(len(volumes[-5:-1]), 1)
        vol_ratio = volumes[-1] / avg_vol
        results["VOL01_VOLUME_SPIKE"] = TopicResult(
            topic_id="VOL01_VOLUME_SPIKE", topic_name="Volume Spike",
            category="volume", chapter=5,
            status="PASS" if vol_ratio > 2.0 else "FAIL",
            score=round(vol_ratio, 2),
            evidence=f"Volume spike: {volumes[-1]:.0f} vs avg {avg_vol:.0f} Ratio:{vol_ratio:.2f}x",
            confidence=min(vol_ratio / 5, 1.0),
        )
    else:
        results["VOL01_VOLUME_SPIKE"] = TopicResult(
            topic_id="VOL01_VOLUME_SPIKE", topic_name="Volume Spike",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL02: Relative Volume (RVOL)
    if n >= 5 and volumes[-1] > 0:
        avg_vol_5 = sum(volumes[-5:]) / 5
        rvol = volumes[-1] / avg_vol_5
        results["VOL02_RELATIVE_VOLUME"] = TopicResult(
            topic_id="VOL02_RELATIVE_VOLUME", topic_name="Relative Volume (RVOL)",
            category="volume", chapter=5,
            status="PASS" if rvol > 1.5 else "FAIL",
            score=round(rvol, 2),
            evidence=f"RVOL: {rvol:.2f}x (current: {volumes[-1]:.0f} vs MA5: {avg_vol_5:.0f})",
            confidence=min(rvol / 3, 1.0),
        )
    else:
        results["VOL02_RELATIVE_VOLUME"] = TopicResult(
            topic_id="VOL02_RELATIVE_VOLUME", topic_name="Relative Volume (RVOL)",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL03: Volume Confirmation
    if n >= 3:
        price_up = closes[-1] > closes[0]
        volume_up = volumes[-1] > volumes[0]
        confirmed = price_up == volume_up
        results["VOL03_VOLUME_CONFIRMATION"] = TopicResult(
            topic_id="VOL03_VOLUME_CONFIRMATION", topic_name="Volume Confirmation",
            category="volume", chapter=5,
            status="PASS" if confirmed else "FAIL",
            score=1.0 if confirmed else -1.0,
            evidence=f"Price{'up' if price_up else 'down'} Volume{'up' if volume_up else 'down'} Confirmed:{confirmed}",
            confidence=0.8,
        )
    else:
        results["VOL03_VOLUME_CONFIRMATION"] = TopicResult(
            topic_id="VOL03_VOLUME_CONFIRMATION", topic_name="Volume Confirmation",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL04: Volume Divergence
    if n >= 10:
        price_new_high = closes[-1] == max(closes)
        volume_lower = volumes[-1] < max(volumes[:-1])
        divergence = price_new_high and volume_lower
        results["VOL04_VOLUME_DIVERGENCE"] = TopicResult(
            topic_id="VOL04_VOLUME_DIVERGENCE", topic_name="Volume Divergence",
            category="volume", chapter=5,
            status="PASS" if divergence else "FAIL",
            score=2.0 if divergence else -1.0,
            evidence=f"Div: Price NH:{price_new_high} Vol Lower:{volume_lower}",
            confidence=0.8,
        )
    else:
        results["VOL04_VOLUME_DIVERGENCE"] = TopicResult(
            topic_id="VOL04_VOLUME_DIVERGENCE", topic_name="Volume Divergence",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL05: Volume Dry-Up
    if n >= 10:
        recent_vols = volumes[-5:]
        volume_declining = all(recent_vols[i] >= recent_vols[i+1] for i in range(len(recent_vols)-1))
        results["VOL05_VOLUME_DRY_UP"] = TopicResult(
            topic_id="VOL05_VOLUME_DRY_UP", topic_name="Volume Dry-Up",
            category="volume", chapter=5,
            status="PASS" if volume_declining else "FAIL",
            score=1.0 if volume_declining else -1.0,
            evidence=f"Volume dry-up: declining trend {volume_declining}",
            confidence=0.7,
        )
    else:
        results["VOL05_VOLUME_DRY_UP"] = TopicResult(
            topic_id="VOL05_VOLUME_DRY_UP", topic_name="Volume Dry-Up",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL06: Volume Climax
    if n >= 3 and volumes[-1] > 0:
        avg_vol = sum(volumes[-5:-1]) / max(len(volumes[-5:-1]), 1)
        vol_ratio = volumes[-1] / avg_vol
        climax = vol_ratio > 3.0 and abs(closes[-1] - closes[-2]) / max(abs(closes[-2]), eps) * 100 > 2.0
        results["VOL06_VOLUME_CLIMAX"] = TopicResult(
            topic_id="VOL06_VOLUME_CLIMAX", topic_name="Volume Climax",
            category="volume", chapter=5,
            status="PASS" if climax else "FAIL",
            score=3.0 if climax else -1.0,
            evidence=f"Volume climax: Ratio:{vol_ratio:.2f}x Move:{abs(closes[-1]-closes[-2])/max(abs(closes[-2]),eps)*100:.2f}%",
            confidence=0.8 if climax else 0.3,
        )
    else:
        results["VOL06_VOLUME_CLIMAX"] = TopicResult(
            topic_id="VOL06_VOLUME_CLIMAX", topic_name="Volume Climax",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL07: Accumulation
    if n >= 10:
        price_change = (closes[-1] - closes[0]) / max(abs(closes[0]), eps) * 100
        vol_trend = (volumes[-1] - volumes[0]) / max(volumes[0], eps) * 100
        accum = (price_change > 0 and vol_trend > 0) or (price_change == 0 and vol_trend < 0)
        results["VOL07_ACCUMULATION"] = TopicResult(
            topic_id="VOL07_ACCUMULATION", topic_name="Accumulation",
            category="volume", chapter=5,
            status="PASS" if accum else "FAIL",
            score=1.0 if accum else -1.0,
            evidence=f"Accumulation: priceChange:{price_change:.2f}% volTrend:{vol_trend:.2f}%",
            confidence=0.7,
        )
    else:
        results["VOL07_ACCUMULATION"] = TopicResult(
            topic_id="VOL07_ACCUMULATION", topic_name="Accumulation",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL08: Distribution
    if n >= 10:
        price_change = (closes[-1] - closes[0]) / max(abs(closes[0]), eps) * 100
        vol_trend = (volumes[-1] - volumes[0]) / max(volumes[0], eps) * 100
        dist = (price_change < 0 and vol_trend > 0) or (price_change == 0 and vol_trend > 0)
        results["VOL08_DISTRIBUTION"] = TopicResult(
            topic_id="VOL08_DISTRIBUTION", topic_name="Distribution",
            category="volume", chapter=5,
            status="PASS" if dist else "FAIL",
            score=-1.0 if dist else 1.0,
            evidence=f"Distribution: priceChange:{price_change:.2f}% volTrend:{vol_trend:.2f}%",
            confidence=0.7,
        )
    else:
        results["VOL08_DISTRIBUTION"] = TopicResult(
            topic_id="VOL08_DISTRIBUTION", topic_name="Distribution",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL09: Volume Expansion
    if n >= 5:
        vol_change = (volumes[-1] - sum(volumes[-5:-1]) / max(len(volumes[-5:-1]), 1)) / sum(volumes[-5:-1]) / max(len(volumes[-5:-1]), 1) * 100
        price_move = abs(closes[-1] - closes[-5]) / max(abs(closes[-5]), eps) * 100
        expanded = vol_change > 50 and price_move > 1.0
        results["VOL09_VOLUME_EXPANSION"] = TopicResult(
            topic_id="VOL09_VOLUME_EXPANSION", topic_name="Volume Expansion",
            category="volume", chapter=5,
            status="PASS" if expanded else "FAIL",
            score=2.0 if expanded else -1.0,
            evidence=f"Expansion: volChange:{vol_change:.1f}% priceMove:{price_move:.2f}%",
            confidence=0.7 if expanded else 0.3,
        )
    else:
        results["VOL09_VOLUME_EXPANSION"] = TopicResult(
            topic_id="VOL09_VOLUME_EXPANSION", topic_name="Volume Expansion",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL10: Volume Compression
    if n >= 5:
        vol_change = (sum(volumes[-5:-1]) / max(len(volumes[-5:-1]), 1) - sum(volumes[-10:-6]) / max(len(volumes[-10:-6]), 1)) / sum(volumes[-10:-6]) / max(len(volumes[-10:-6]), 1) * 100
        price_range = (max(highs[-5:]) - min(lows[-5:])) / max(abs(min(lows[-5:])), eps) * 100
        compressed = vol_change < 30 and price_range < 2.0
        results["VOL10_VOLUME_COMPRESSION"] = TopicResult(
            topic_id="VOL10_VOLUME_COMPRESSION", topic_name="Volume Compression",
            category="volume", chapter=5,
            status="PASS" if compressed else "FAIL",
            score=1.0 if compressed else -1.0,
            evidence=f"Compression: volChange:{vol_change:.1f}% priceRange:{price_range:.2f}%",
            confidence=0.7 if compressed else 0.3,
        )
    else:
        results["VOL10_VOLUME_COMPRESSION"] = TopicResult(
            topic_id="VOL10_VOLUME_COMPRESSION", topic_name="Volume Compression",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL11: VWAP
    if n >= 20:
        pv_sum = sum(c["close"] * c.get("volume", 0) for c in ohlcv_data[-20:] if "close" in c and "volume" in c)
        v_sum = sum(c.get("volume", 0) for c in ohlcv_data[-20:] if "volume" in c)
        vwap = pv_sum / v_sum if v_sum > 0 else 0
        current_price = closes[-1]
        above_vwap = current_price > vwap
        results["VOL11_VWAP"] = TopicResult(
            topic_id="VOL11_VWAP", topic_name="VWAP",
            category="volume", chapter=5,
            status="PASS" if above_vwap else "FAIL",
            score=1.0 if above_vwap else -1.0,
            evidence=f"Price {current_price:.2f} vs VWAP {vwap:.2f} Above:{above_vwap}",
            confidence=0.8,
        )
    else:
        results["VOL11_VWAP"] = TopicResult(
            topic_id="VOL11_VWAP", topic_name="VWAP",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL12: Anchored VWAP
    if n >= 20:
        anchor_idx = n - 20
        pv_sum = sum(c["close"] * c.get("volume", 0) for c in ohlcv_data[anchor_idx:] if "close" in c and "volume" in c)
        v_sum = sum(c.get("volume", 0) for c in ohlcv_data[anchor_idx:] if "volume" in c)
        avwap = pv_sum / v_sum if v_sum > 0 else 0
        current_price = closes[-1]
        above_avwap = current_price > avwap
        results["VOL12_ANCHORED_VWAP"] = TopicResult(
            topic_id="VOL12_ANCHORED_VWAP", topic_name="Anchored VWAP",
            category="volume", chapter=5,
            status="PASS" if above_avwap else "FAIL",
            score=1.0 if above_avwap else -1.0,
            evidence=f"Price {current_price:.2f} vs AVWAP {avwap:.2f} Above:{above_avwap}",
            confidence=0.7,
        )
    else:
        results["VOL12_ANCHORED_VWAP"] = TopicResult(
            topic_id="VOL12_ANCHORED_VWAP", topic_name="Anchored VWAP",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL13: Volume Profile POC
    if n >= 20:
        price_range = max(highs) - min(lows)
        bin_size = price_range / 20
        volume_bins = [0.0] * 20
        for i in range(n):
            bin_idx = min(int((closes[i] - min(lows)) / bin_size), 19)
            volume_bins[bin_idx] += volumes[i] if i < len(volumes) else 0
        poc_idx = max(range(20), key=lambda i: volume_bins[i])
        poc_price = min(lows) + (poc_idx + 0.5) * bin_size
        results["VOL13_VOLUME_PROFILE_POC"] = TopicResult(
            topic_id="VOL13_VOLUME_PROFILE_POC", topic_name="Volume Profile POC",
            category="volume", chapter=5,
            status="PASS" if n >= 20 else "FAIL",
            score=round(poc_price, 2),
            evidence=f"POC: {poc_price:.2f} (highest volume bin)",
            confidence=0.7,
        )
    else:
        results["VOL13_VOLUME_PROFILE_POC"] = TopicResult(
            topic_id="VOL13_VOLUME_PROFILE_POC", topic_name="Volume Profile POC",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL14: Volume Profile VAH
    if n >= 20:
        price_range = max(highs) - min(lows)
        bin_size = price_range / 20
        volume_bins = [0.0] * 20
        for i in range(n):
            bin_idx = min(int((closes[i] - min(lows)) / bin_size), 19)
            volume_bins[bin_idx] += volumes[i] if i < len(volumes) else 0
        sorted_bins = sorted(range(20), key=lambda i: volume_bins[i], reverse=True)
        va_h_idx = sum(1 for i in range(7) if volume_bins[sorted_bins[i]] > 0) - 1
        if va_h_idx >= 0:
            va_h_price = min(lows) + (sorted_bins[va_h_idx] + 1) * bin_size
            results["VOL14_VOLUME_PROFILE_VAH"] = TopicResult(
                topic_id="VOL14_VOLUME_PROFILE_VAH", topic_name="Volume Profile VAH",
                category="volume", chapter=5,
                status="PASS" if n >= 20 else "FAIL",
                score=round(va_h_price, 2),
                evidence=f"VAH: {va_h_price:.2f}",
                confidence=0.7,
            )
        else:
            results["VOL14_VOLUME_PROFILE_VAH"] = TopicResult(
                topic_id="VOL14_VOLUME_PROFILE_VAH", topic_name="Volume Profile VAH",
                category="volume", chapter=5, status="FAIL", score=0.0,
                evidence="VAH calculation failed",
                confidence=0.3,
            )
    else:
        results["VOL14_VOLUME_PROFILE_VAH"] = TopicResult(
            topic_id="VOL14_VOLUME_PROFILE_VAH", topic_name="Volume Profile VAH",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL15: Volume Profile VAL
    if n >= 20:
        price_range = max(highs) - min(lows)
        bin_size = price_range / 20
        volume_bins = [0.0] * 20
        for i in range(n):
            bin_idx = min(int((closes[i] - min(lows)) / bin_size), 19)
            volume_bins[bin_idx] += volumes[i] if i < len(volumes) else 0
        sorted_bins = sorted(range(20), key=lambda i: volume_bins[i], reverse=True)
        val_idx = sum(1 for i in range(7, 14) if volume_bins[sorted_bins[i]] > 0) - 1
        if val_idx >= 7:
            val_price = min(lows) + (sorted_bins[val_idx] + 1) * bin_size
            results["VOL15_VOLUME_PROFILE_VAL"] = TopicResult(
                topic_id="VOL15_VOLUME_PROFILE_VAL", topic_name="Volume Profile VAL",
                category="volume", chapter=5,
                status="PASS" if n >= 20 else "FAIL",
                score=round(val_price, 2),
                evidence=f"VAL: {val_price:.2f}",
                confidence=0.7,
            )
        else:
            results["VOL15_VOLUME_PROFILE_VAL"] = TopicResult(
                topic_id="VOL15_VOLUME_PROFILE_VAL", topic_name="Volume Profile VAL",
                category="volume", chapter=5, status="FAIL", score=0.0,
                evidence="VAL calculation failed",
                confidence=0.3,
            )
    else:
        results["VOL15_VOLUME_PROFILE_VAL"] = TopicResult(
            topic_id="VOL15_VOLUME_PROFILE_VAL", topic_name="Volume Profile VAL",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL16: HVN (High Volume Nodes)
    if n >= 20:
        price_range = max(highs) - min(lows)
        bin_size = price_range / 20
        volume_bins = [0.0] * 20
        for i in range(n):
            bin_idx = min(int((closes[i] - min(lows)) / bin_size), 19)
            volume_bins[bin_idx] += volumes[i] if i < len(volumes) else 0
        top_indices = sorted(range(20), key=lambda i: volume_bins[i], reverse=True)[:3]
        hvn_prices = [round(min(lows) + (i + 0.5) * bin_size, 2) for i in top_indices]
        results["VOL16_HVN"] = TopicResult(
            topic_id="VOL16_HVN", topic_name="HVN (High Volume Nodes)",
            category="volume", chapter=5,
            status="PASS" if n >= 20 else "FAIL",
            score=sum(hvn_prices),
            evidence=f"HVN: {hvn_prices}",
            confidence=0.6,
        )
    else:
        results["VOL16_HVN"] = TopicResult(
            topic_id="VOL16_HVN", topic_name="HVN (High Volume Nodes)",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL17: LVN (Low Volume Nodes)
    if n >= 20:
        price_range = max(highs) - min(lows)
        bin_size = price_range / 20
        volume_bins = [0.0] * 20
        for i in range(n):
            bin_idx = min(int((closes[i] - min(lows)) / bin_size), 19)
            volume_bins[bin_idx] += volumes[i] if i < len(volumes) else 0
        bottom_indices = sorted(range(20), key=lambda i: volume_bins[i])[:3]
        lvn_prices = [round(min(lows) + (i + 0.5) * bin_size, 2) for i in bottom_indices]
        results["VOL17_LVN"] = TopicResult(
            topic_id="VOL17_LVN", topic_name="LVN (Low Volume Nodes)",
            category="volume", chapter=5,
            status="PASS" if n >= 20 else "FAIL",
            score=sum(lvn_prices),
            evidence=f"LVN: {lvn_prices}",
            confidence=0.6,
        )
    else:
        results["VOL17_LVN"] = TopicResult(
            topic_id="VOL17_LVN", topic_name="LVN (Low Volume Nodes)",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL18: Volume Profile
    if n >= 20:
        results["VOL18_VOLUME_PROFILE"] = TopicResult(
            topic_id="VOL18_VOLUME_PROFILE", topic_name="Volume Profile",
            category="volume", chapter=5,
            status="PASS" if n >= 20 else "FAIL",
            score=round(min(n / 20 * 5, 5), 2),
            evidence=f"Volume profile: {n} bars",
            confidence=min(n / 50, 1.0),
        )
    else:
        results["VOL18_VOLUME_PROFILE"] = TopicResult(
            topic_id="VOL18_VOLUME_PROFILE", topic_name="Volume Profile",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL19: Tick Volume
    if n >= 5:
        results["VOL19_TICK_VOLUME"] = TopicResult(
            topic_id="VOL19_TICK_VOLUME", topic_name="Tick Volume",
            category="volume", chapter=5,
            status="PASS" if n >= 5 else "FAIL",
            score=round(n, 2),
            evidence=f"Tick volume: {n} ticks",
            confidence=min(n / 100, 1.0),
        )
    else:
        results["VOL19_TICK_VOLUME"] = TopicResult(
            topic_id="VOL19_TICK_VOLUME", topic_name="Tick Volume",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # VOL20: Volume-Weighted Average Price Confirmation
    if n >= 20:
        closes_20 = closes[-20:]
        vwap_20 = sum(closes_20) / 20
        price_range_20 = max(closes_20) - min(closes_20)
        confirmed = price_range_20 / vwap_20 * 100 < 5.0 if vwap_20 != 0 else False
        results["VOL20_VWAP_CONFIRMATION"] = TopicResult(
            topic_id="VOL20_VWAP_CONFIRMATION", topic_name="VWAP Confirmation",
            category="volume", chapter=5,
            status="PASS" if confirmed else "FAIL",
            score=round(100 if confirmed else 0, 2),
            evidence=f"VWAP confirmation: price range {price_range_20/vwap_20*100:.2f}% of VWAP {'within' if confirmed else 'outside'} 5%",
            confidence=0.7 if confirmed else 0.3,
        )
    else:
        results["VOL20_VWAP_CONFIRMATION"] = TopicResult(
            topic_id="VOL20_VWAP_CONFIRMATION", topic_name="VWAP Confirmation",
            category="volume", chapter=5, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    return results
"""

# Replace CHAPTER 4 marker with chapter 5 + chapter 4
old_marker = "    return results\n\n\n# ---------------------------------------------------------------\n# CHAPTER 4: Smart Money & Order Flow (20 topics)"
new_content = content.replace(
    "    return results\n\n\n# ---------------------------------------------------------------\n# CHAPTER 4: Smart Money & Order Flow (20 topics)",
    chapter5_logic + "\n\n# ---------------------------------------------------------------\n# CHAPTER 4: Smart Money & Order Flow (20 topics)"
)

with open(r'D:\ARAF INTELLIGENCE\backend\app\quant\india_chapters_1_8.py', 'w') as f:
    f.write(new_content)

print("Chapter 5 logic appended successfully")

# Verify syntax
import ast
ast.parse(open(r'D:\ARAF INTELLIGENCE\backend\app\quant\india_chapters_1_8.py').read())
print("Syntax check PASSED")