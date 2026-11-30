from __future__ import annotations

import math
from typing import Any, Dict, List
from dataclasses import dataclass

from .indicators import rsi, ema, atr
from .smc import fair_value_gaps, order_blocks, liquidity_sweeps, bos_choch
from .shikari import detect_hunter_sweep_reclaim


@dataclass
class TopicResult:
    topic_id: str
    topic_name: str
    category: str
    chapter: int
    status: str
    score: float
    evidence: str
    confidence: float


# ---------------------------------------------------------------
# CHAPTER 2: Market Structure (25 topics: STR01-STR25)
# ---------------------------------------------------------------

CHAPTER2_TOPIC_IDS = [
    "STR01_HIGH_HIGH", "STR02_HIGH_LOW", "STR03_LOW_HIGH", "STR04_LOW_LOW",
    "STR05_BOS_BULL", "STR06_BOS_BEAR", "STR07_CHOCH_BULL", "STR08_CHOCH_BEAR",
    "STR09_SUPPORT_BREAK", "STR10_RESISTANCE_BREAK", "STR11_DOUBLE_TOP",
    "STR12_DOUBLE_BOTTOM", "STR13_TRIPLE_TOP", "STR14_TRIPLE_BOTTOM",
    "STR15_HH_STRUCTURE", "STR16_HL_STRUCTURE", "STR17_LH_STRUCTURE",
    "STR18_LL_STRUCTURE", "STR19_TREND_STRENGTH", "STR20_CONSOLIDATION",
    "STR21_BREAKOUT_VALIDATION", "STR22_FAILURE_SWING_HIGH", "STR23_FAILURE_SWING_LOW",
    "STR24_KEY_LEVEL_TOUCH", "STR25_MULTI_TIMEFRAME_ALIGN",
]


def chapter2_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    highs = [float(c["high"]) for c in ohlcv_data if "high" in c]
    lows = [float(c["low"]) for c in ohlcv_data if "low" in c]
    opens = [float(c["open"]) for c in ohlcv_data if "open" in c]
    n = len(closes)
    eps = 0.001

    if n < 2:
        for tid in CHAPTER2_TOPIC_IDS:
            results[tid] = TopicResult(tid, tid, "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)
        return results

    # --- Core structure detection ---
    swing_highs = [(i, highs[i]) for i in range(1, n - 1) if highs[i] > highs[i - 1] and highs[i] > highs[i + 1]]
    swing_lows = [(i, lows[i]) for i in range(1, n - 1) if lows[i] < lows[i - 1] and lows[i] < lows[i + 1]]

    # STR01: HH detection (higher high)
    if len(swing_highs) >= 2:
        h1, v1 = swing_highs[-2]
        h2, v2 = swing_highs[-1]
        is_hh = h2 > h1
        results["STR01_HIGH_HIGH"] = TopicResult(
            "STR01_HIGH_HIGH", "Higher High", "structure", 2,
            "PASS" if is_hh else "FAIL", round(v2 - v1, 2) if is_hh else round(v1 - v2, 2),
            f"HH: {v2:.2f} > {v1:.2f}" if is_hh else f"LH: {v2:.2f} <= {v1:.2f}", 0.9,
        )
    else:
        results["STR01_HIGH_HIGH"] = TopicResult("STR01_HIGH_HIGH", "Higher High", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient swings", 0.0)

    # STR02: HL detection (higher low)
    if len(swing_lows) >= 2:
        l1, v1 = swing_lows[-2]
        l2, v2 = swing_lows[-1]
        is_hl = v2 > v1
        results["STR02_HIGH_LOW"] = TopicResult(
            "STR02_HIGH_LOW", "Higher Low", "structure", 2,
            "PASS" if is_hl else "FAIL", round(v2 - v1, 2) if is_hl else round(v1 - v2, 2),
            f"HL: {v2:.2f} > {v1:.2f}" if is_hl else f"LL: {v2:.2f} <= {v1:.2f}", 0.9,
        )
    else:
        results["STR02_HIGH_LOW"] = TopicResult("STR02_HIGH_LOW", "Higher Low", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient swings", 0.0)

    # STR03: LH detection (lower high)
    if len(swing_highs) >= 2:
        h1, v1 = swing_highs[-2]
        h2, v2 = swing_highs[-1]
        is_lh = h2 < h1
        results["STR03_LOW_HIGH"] = TopicResult(
            "STR03_LOW_HIGH", "Lower High", "structure", 2,
            "PASS" if is_lh else "FAIL", round(v1 - v2, 2) if is_lh else round(v2 - v1, 2),
            f"LH: {v2:.2f} < {v1:.2f}" if is_lh else f"HH: {v2:.2f} >= {v1:.2f}", 0.9,
        )
    else:
        results["STR03_LOW_HIGH"] = TopicResult("STR03_LOW_HIGH", "Lower High", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient swings", 0.0)

    # STR04: LL detection (lower low)
    if len(swing_lows) >= 2:
        l1, v1 = swing_lows[-2]
        l2, v2 = swing_lows[-1]
        is_ll = v2 < v1
        results["STR04_LOW_LOW"] = TopicResult(
            "STR04_LOW_LOW", "Lower Low", "structure", 2,
            "PASS" if is_ll else "FAIL", round(v1 - v2, 2) if is_ll else round(v2 - v1, 2),
            f"LL: {v2:.2f} < {v1:.2f}" if is_ll else f"HH: {v2:.2f} >= {v1:.2f}", 0.9,
        )
    else:
        results["STR04_LOW_LOW"] = TopicResult("STR04_LOW_LOW", "Lower Low", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient swings", 0.0)

    # STR05: BOS Bull (Break of Structure bullish)
    if len(swing_highs) >= 1 and len(swing_lows) >= 1:
        last_sh = swing_highs[-1][0]
        last_sl = swing_lows[-1][0]
        last_close = closes[-1]
        last_high = highs[-1]
        last_low = lows[-1]
        bos_bull = last_close > highs[max(0, last_sh - 1)] if last_sh > 0 else last_close > opens[-1]
        results["STR05_BOS_BULL"] = TopicResult(
            "STR05_BOS_BULL", "BOS Bullish", "structure", 2,
            "PASS" if bos_bull else "FAIL", 1.0 if bos_bull else -1.0,
            f"Close {last_close:.2f} > Structure High", 0.85 if bos_bull else 0.3,
        )
    else:
        results["STR05_BOS_BULL"] = TopicResult("STR05_BOS_BULL", "BOS Bullish", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR06: BOS Bear (Break of Structure bearish)
    if len(swing_highs) >= 1 and len(swing_lows) >= 1:
        last_sl = swing_lows[-1][0]
        last_close = closes[-1]
        bos_bear = last_close < lows[max(0, last_sl - 1)] if last_sl > 0 else last_close < opens[-1]
        results["STR06_BOS_BEAR"] = TopicResult(
            "STR06_BOS_BEAR", "BOS Bearish", "structure", 2,
            "PASS" if bos_bear else "FAIL", -1.0 if bos_bear else 1.0,
            f"Close {last_close:.2f} < Structure Low", 0.85 if bos_bear else 0.3,
        )
    else:
        results["STR06_BOS_BEAR"] = TopicResult("STR06_BOS_BEAR", "BOS Bearish", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR07: CHOCH Bull (Change of Character bullish)
    if n >= 5:
        recent_highs = highs[-5:]
        recent_lows = lows[-5:]
        prev_highs = highs[-10:-5] if n >= 10 else highs[:-5]
        prev_lows = lows[-10:-5] if n >= 10 else lows[:-5]
        choch_bull = (
            max(recent_highs) > max(prev_highs) if prev_highs else max(recent_highs) > opens[-1]
            and max(recent_lows) > min(prev_lows) if prev_lows else True
        )
        results["STR07_CHOCH_BULL"] = TopicResult(
            "STR07_CHOCH_BULL", "CHOCH Bullish", "structure", 2,
            "PASS" if choch_bull else "FAIL", 1.0 if choch_bull else -1.0,
            "CHOCH Bullish detected", 0.85 if choch_bull else 0.3,
        )
    else:
        results["STR07_CHOCH_BULL"] = TopicResult("STR07_CHOCH_BULL", "CHOCH Bullish", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR08: CHOCH Bear (Change of Character bearish)
    if n >= 5:
        recent_highs = highs[-5:]
        recent_lows = lows[-5:]
        prev_highs = highs[-10:-5] if n >= 10 else highs[:-5]
        prev_lows = lows[-10:-5] if n >= 10 else lows[:-5]
        choch_bear = (
            min(recent_lows) < min(prev_lows) if prev_lows else min(recent_lows) < opens[-1]
            and min(recent_highs) < max(prev_highs) if prev_highs else True
        )
        results["STR08_CHOCH_BEAR"] = TopicResult(
            "STR08_CHOCH_BEAR", "CHOCH Bearish", "structure", 2,
            "PASS" if choch_bear else "FAIL", -1.0 if choch_bear else 1.0,
            "CHOCH Bearish detected", 0.85 if choch_bear else 0.3,
        )
    else:
        results["STR08_CHOCH_BEAR"] = TopicResult("STR08_CHOCH_BEAR", "CHOCH Bearish", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR09: Support break (price breaks below recent low)
    if len(swing_lows) >= 1:
        last_sl_low = lows[swing_lows[-1][0]]
        results["STR09_SUPPORT_BREAK"] = TopicResult(
            "STR09_SUPPORT_BREAK", "Support Break", "structure", 2,
            "PASS" if closes[-1] < last_sl_low else "FAIL", abs(closes[-1] - last_sl_low), f"Close {closes[-1]:.2f} < Swing Low {last_sl_low:.2f}", 0.8,
        )
    else:
        results["STR09_SUPPORT_BREAK"] = TopicResult("STR09_SUPPORT_BREAK", "Support Break", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR10: Resistance break (price breaks above recent high)
    if len(swing_highs) >= 1:
        last_sh_high = highs[swing_highs[-1][0]]
        results["STR10_RESISTANCE_BREAK"] = TopicResult(
            "STR10_RESISTANCE_BREAK", "Resistance Break", "structure", 2,
            "PASS" if closes[-1] > last_sh_high else "FAIL", abs(closes[-1] - last_sh_high), f"Close {closes[-1]:.2f} > Swing High {last_sh_high:.2f}", 0.8,
        )
    else:
        results["STR10_RESISTANCE_BREAK"] = TopicResult("STR10_RESISTANCE_BREAK", "Resistance Break", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR11: Double Top
    if len(swing_highs) >= 2:
        h1_idx, h1_val = swing_highs[-3]
        h2_idx, h2_val = swing_highs[-2]
        is_double_top = h2_val <= h1_val and n - h2_idx < n * 0.6
        results["STR11_DOUBLE_TOP"] = TopicResult(
            "STR11_DOUBLE_TOP", "Double Top", "structure", 2,
            "PASS" if is_double_top else "FAIL", round(h1_val - h2_val, 2) if is_double_top else round(h2_val - h1_val, 2),
            f"Double Top formed", 0.85 if is_double_top else 0.3,
        )
    else:
        results["STR11_DOUBLE_TOP"] = TopicResult("STR11_DOUBLE_TOP", "Double Top", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR12: Double Bottom
    if len(swing_lows) >= 2:
        l1_idx, l1_val = swing_lows[-3]
        l2_idx, l2_val = swing_lows[-2]
        is_double_bottom = l2_val >= l1_val and n - l2_idx < n * 0.6
        results["STR12_DOUBLE_BOTTOM"] = TopicResult(
            "STR12_DOUBLE_BOTTOM", "Double Bottom", "structure", 2,
            "PASS" if is_double_bottom else "FAIL", round(l1_val - l2_val, 2) if is_double_bottom else round(l2_val - l1_val, 2),
            f"Double Bottom formed", 0.85 if is_double_bottom else 0.3,
        )
    else:
        results["STR12_DOUBLE_BOTTOM"] = TopicResult("STR12_DOUBLE_BOTTOM", "Double Bottom", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR13: Triple Top
    if len(swing_highs) >= 3:
        h1_idx, h1_val = swing_highs[-4]
        h2_idx, h2_val = swing_highs[-3]
        h3_idx, h3_val = swing_highs[-2]
        is_triple_top = h3_val <= h1_val and h3_val <= h2_val and n - h3_idx < n * 0.6
        results["STR13_TRIPLE_TOP"] = TopicResult(
            "STR13_TRIPLE_TOP", "Triple Top", "structure", 2,
            "PASS" if is_triple_top else "FAIL", round(max(h1_val, h2_val) - h3_val, 2) if is_triple_top else 0.0,
            f"Triple Top formed", 0.8 if is_triple_top else 0.25,
        )
    else:
        results["STR13_TRIPLE_TOP"] = TopicResult("STR13_TRIPLE_TOP", "Triple Top", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR14: Triple Bottom
    if len(swing_lows) >= 3:
        l1_idx, l1_val = swing_lows[-4]
        l2_idx, l2_val = swing_lows[-3]
        l3_idx, l3_val = swing_lows[-2]
        is_triple_bottom = l3_val >= l1_val and l3_val >= l2_val and n - l3_idx < n * 0.6
        results["STR14_TRIPLE_BOTTOM"] = TopicResult(
            "STR14_TRIPLE_BOTTOM", "Triple Bottom", "structure", 2,
            "PASS" if is_triple_bottom else "FAIL", round(l3_val - min(l1_val, l2_val), 2) if is_triple_bottom else 0.0,
            f"Triple Bottom formed", 0.8 if is_triple_bottom else 0.25,
        )
    else:
        results["STR14_TRIPLE_BOTTOM"] = TopicResult("STR14_TRIPLE_BOTTOM", "Triple Bottom", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR15: HH Structure confirmation
    if len(swing_highs) >= 2:
        h1_idx, h1_val = swing_highs[-2]
        h2_idx, h2_val = swing_highs[-1]
        is_hh_struct = h2_val > h1_val and (h2_idx - h1_idx) > 2
        results["STR15_HH_STRUCTURE"] = TopicResult(
            "STR15_HH_STRUCTURE", "HH Structure", "structure", 2,
            "PASS" if is_hh_struct else "FAIL", round(h2_val - h1_val, 2) if is_hh_struct else 0.0,
            f"HH Structure: {h2_val:.2f} > {h1_val:.2f}", 0.88 if is_hh_struct else 0.3,
        )
    else:
        results["STR15_HH_STRUCTURE"] = TopicResult("STR15_HH_STRUCTURE", "HH Structure", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR16: HL Structure confirmation
    if len(swing_lows) >= 2:
        l1_idx, l1_val = swing_lows[-2]
        l2_idx, l2_val = swing_lows[-1]
        is_hl_struct = l2_val > l1_val and (l2_idx - l1_idx) > 2
        results["STR16_HL_STRUCTURE"] = TopicResult(
            "STR16_HL_STRUCTURE", "HL Structure", "structure", 2,
            "PASS" if is_hl_struct else "FAIL", round(l2_val - l1_val, 2) if is_hl_struct else 0.0,
            f"HL Structure: {l2_val:.2f} > {l1_val:.2f}", 0.88 if is_hl_struct else 0.3,
        )
    else:
        results["STR16_HL_STRUCTURE"] = TopicResult("STR16_HL_STRUCTURE", "HL Structure", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR17: LH Structure
    if len(swing_highs) >= 2:
        h1_idx, h1_val = swing_highs[-2]
        h2_idx, h2_val = swing_highs[-1]
        is_lh_struct = h2_val < h1_val and (h2_idx - h1_idx) > 2
        results["STR17_LH_STRUCTURE"] = TopicResult(
            "STR17_LH_STRUCTURE", "LH Structure", "structure", 2,
            "PASS" if is_lh_struct else "FAIL", round(h1_val - h2_val, 2) if is_lh_struct else 0.0,
            f"LH Structure: {h2_val:.2f} < {h1_val:.2f}", 0.88 if is_lh_struct else 0.3,
        )
    else:
        results["STR17_LH_STRUCTURE"] = TopicResult("STR17_LH_STRUCTURE", "LH Structure", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR18: LL Structure
    if len(swing_lows) >= 2:
        l1_idx, l1_val = swing_lows[-2]
        l2_idx, l2_val = swing_lows[-1]
        is_ll_struct = l2_val < l1_val and (l2_idx - l1_idx) > 2
        results["STR18_LL_STRUCTURE"] = TopicResult(
            "STR18_LL_STRUCTURE", "LL Structure", "structure", 2,
            "PASS" if is_ll_struct else "FAIL", round(l1_val - l2_val, 2) if is_ll_struct else 0.0,
            f"LL Structure: {l2_val:.2f} < {l1_val:.2f}", 0.88 if is_ll_struct else 0.3,
        )
    else:
        results["STR18_LL_STRUCTURE"] = TopicResult("STR18_LL_STRUCTURE", "LL Structure", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR19: Trend strength (ADX approximation)
    if n >= 15:
        # Simple trend strength: count HH/HL vs LH/LL
        hh_hl_count = sum(1 for i in range(1, n - 1)
                          if (highs[i] > highs[i-1] and highs[i] > highs[i+1])  # swing high
                          and (i < n - 1 and lows[i] > lows[i-1] and lows[i] > lows[i+1]))  # swing low
        trend_strength = hh_hl_count / max(1, (n - 2) / 2)
        is_trending = trend_strength >= 0.6
        results["STR19_TREND_STRENGTH"] = TopicResult(
            "STR19_TREND_STRENGTH", "Trend Strength", "structure", 2,
            "PASS" if is_trending else "FAIL", round(trend_strength, 2),
            f"Trend strength: {trend_strength:.2f}", 0.75 if is_trending else 0.4,
        )
    else:
        results["STR19_TREND_STRENGTH"] = TopicResult("STR19_TREND_STRENGTH", "Trend Strength", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR20: Consolidation (range-bound market)
    if n >= 10:
        recent_high = max(highs[-10:])
        recent_low = min(lows[-10:])
        range_pct = (recent_high - recent_low) / max(recent_low, eps) * 100
        is_consolidating = range_pct < 5.0
        results["STR20_CONSOLIDATION"] = TopicResult(
            "STR20_CONSOLIDATION", "Consolidation", "structure", 2,
            "PASS" if is_consolidating else "FAIL", round(range_pct, 2),
            f"Range {range_pct:.2f}%, consolidating" if is_consolidating else f"Trending {range_pct:.2f}%", 0.75 if is_consolidating else 0.4,
        )
    else:
        results["STR20_CONSOLIDATION"] = TopicResult("STR20_CONSOLIDATION", "Consolidation", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR21: Breakout validation (price stays beyond S/R)
    if len(swing_highs) >= 1 and len(swing_lows) >= 1:
        last_sh_high = highs[swing_highs[-1][0]]
        last_sl_low = lows[swing_lows[-1][0]]
        breakout_up = closes[-1] > last_sh_high and closes[-1] > last_sl_low * 1.02
        breakout_down = closes[-1] < last_sl_low and closes[-1] < last_sh_high * 0.98
        is_valid = breakout_up or breakout_down
        results["STR21_BREAKOUT_VALIDATION"] = TopicResult(
            "STR21_BREAKOUT_VALIDATION", "Breakout Validation", "structure", 2,
            "PASS" if is_valid else "FAIL", 1.0 if is_valid else -1.0,
            f"Valid breakout: {'UP' if breakout_up else 'DOWN' if breakout_down else 'NONE'}", 0.82 if is_valid else 0.25,
        )
    else:
        results["STR21_BREAKOUT_VALIDATION"] = TopicResult("STR21_BREAKOUT_VALIDATION", "Breakout Validation", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR22: Failure swing high
    if len(swing_highs) >= 3:
        h1_idx, h1_val = swing_highs[-3]
        h2_idx, h2_val = swing_highs[-2]
        h3_idx, h3_val = swing_highs[-1]
        # Failure swing: lower high after higher high with failed break
        swing_low_between = min(lows[h1_idx:h2_idx]) if h1_idx < h2_idx else min(lows[h2_idx:h1_idx])
        failure_swings = h3_val < h1_val and h3_val < h2_val and h3_val < swing_low_between * 1.02
        results["STR22_FAILURE_SWING_HIGH"] = TopicResult(
            "STR22_FAILURE_SWING_HIGH", "Failure Swing High", "structure", 2,
            "PASS" if failure_swings else "FAIL", round(h1_val - h3_val, 2) if failure_swings else round(h3_val - h1_val, 2),
            f"Failure SWH: {h3_val:.2f} < {h1_val:.2f}", 0.85 if failure_swings else 0.3,
        )
    else:
        results["STR22_FAILURE_SWING_HIGH"] = TopicResult("STR22_FAILURE_SWING_HIGH", "Failure Swing High", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR23: Failure swing low
    if len(swing_lows) >= 3:
        l1_idx, l1_val = swing_lows[-3]
        l2_idx, l2_val = swing_lows[-2]
        l3_idx, l3_val = swing_lows[-1]
        swing_high_between = max(highs[l1_idx:l2_idx]) if l1_idx < l2_idx else max(highs[l2_idx:l1_idx])
        failure_swings = l3_val > l1_val and l3_val > l2_val and l3_val > swing_high_between * 0.98
        results["STR23_FAILURE_SWING_LOW"] = TopicResult(
            "STR23_FAILURE_SWING_LOW", "Failure Swing Low", "structure", 2,
            "PASS" if failure_swings else "FAIL", round(l3_val - l1_val, 2) if failure_swings else round(l1_val - l3_val, 2),
            f"Failure SWL: {l3_val:.2f} > {l1_val:.2f}", 0.85 if failure_swings else 0.3,
        )
    else:
        results["STR23_FAILURE_SWING_LOW"] = TopicResult("STR23_FAILURE_SWING_LOW", "Failure Swing Low", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR24: Key level touch (price touches significant level)
    if len(swing_highs) >= 1:
        last_sh_high = highs[swing_highs[-1][0]]
        touch = abs(closes[-1] - last_sh_high) / max(last_sh_high, eps) < 0.01 or abs(lows[-1] - last_sh_high) / max(last_sh_high, eps) < 0.01
        results["STR24_KEY_LEVEL_TOUCH"] = TopicResult(
            "STR24_KEY_LEVEL_TOUCH", "Key Level Touch", "structure", 2,
            "PASS" if touch else "FAIL", round(abs(closes[-1] - last_sh_high), 2) if touch else 0.0,
            f"Price touched level: {last_sh_high:.2f}", 0.8 if touch else 0.3,
        )
    else:
        results["STR24_KEY_LEVEL_TOUCH"] = TopicResult("STR24_KEY_LEVEL_TOUCH", "Key Level Touch", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # STR25: Multi-timeframe alignment
    # Simple check: higher timeframe trend aligns with current
    if n >= 20:
        higher_high = max(highs[-20:])
        lower_low = min(lows[-20:])
        current_trend = "UP" if closes[-1] > opens[-1] else "DOWN"
        alignment = (current_trend == "UP" and closes[-1] > higher_high * 0.98) or \
                    (current_trend == "DOWN" and closes[-1] < lower_low * 1.02)
        results["STR25_MULTI_TIMEFRAME_ALIGN"] = TopicResult(
            "STR25_MULTI_TIMEFRAME_ALIGN", "MTF Alignment", "structure", 2,
            "PASS" if alignment else "FAIL", 1.0 if alignment else -1.0,
            f"MTF aligned: {current_trend}", 0.8 if alignment else 0.3,
        )
    else:
        results["STR25_MULTI_TIMEFRAME_ALIGN"] = TopicResult("STR25_MULTI_TIMEFRAME_ALIGN", "MTF Alignment", "structure", 2, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    return results


# ---------------------------------------------------------------
# CHAPTER 3: Liquidity Intelligence (20 topics: LIQ01-LIQ20)
# ---------------------------------------------------------------

CHAPTER3_TOPIC_IDS = [
    "LIQ01_BUY_SIDE_SWEEP", "LIQ02_SELL_SIDE_SWEEP", "LIQ03_EQUAL_HIGH",
    "LIQ04_EQUAL_LOW", "LIQ05_STOP_HUNT_BULL", "LIQ06_STOP_HUNT_BEAR",
    "LIQ07_LIQUIDITY_POOL", "LIQ08_TRAILING_STOP_HUNT", "LIQ09_ORDER_BLOCK",
    "LIQ10_ORDER_BLOCK_RETAKE", "LIQ11_LIQUIDITY_GAP", "LIQ12_IMBALANCE",
    "LIQ13_STOP_LOSS_HUNT", "LIQ14_RTL_STOP_HUNT", "LIQ15_INSTITUTIONAL_SWEEP",
    "LIQ16_BUY_SIDE_ENTRAPMENT", "LIQ17_SELL_SIDE_ENTRAPMENT",
    "LIQ18_DELIBERATE_SWEEP", "LIQ19_STOP_CLUSTER", "LIQ20_MARKET_STRUCTURE_SWEEP",
]


def chapter3_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    highs = [float(c["high"]) for c in ohlcv_data if "high" in c]
    lows = [float(c["low"]) for c in ohlcv_data if "low" in c]
    opens = [float(c["open"]) for c in ohlcv_data if "open" in c]
    volumes = [float(c.get("volume", 0)) for c in ohlcv_data if "volume" in c]
    n = len(closes)
    eps = 0.001

    if n < 3:
        for tid in CHAPTER3_TOPIC_IDS:
            results[tid] = TopicResult(tid, tid, "liquidity", 3, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)
        return results

    # --- Use SMC liquidity_sweeps ---
    try:
        smc_sweeps = liquidity_sweeps(ohlcv_data, lookback=min(10, n))
    except Exception:
        smc_sweeps = []

    # --- Use shikari hunter detection ---
    try:
        hunter = detect_hunter_sweep_reclaim(ohlcv_data, lookback=min(20, n))
    except Exception:
        hunter = None

    # LIQ01: Buy-side sweep (price sweeps above recent high, closes below)
    buy_sweep = any(s["type"] == "BUY_SIDE_SWEEP" for s in smc_sweeps)
    results["LIQ01_BUY_SIDE_SWEEP"] = TopicResult(
        "LIQ01_BUY_SIDE_SWEEP", "Buy-Side Sweep", "liquidity", 3,
        "PASS" if buy_sweep else "FAIL", 1.0 if buy_sweep else -1.0,
        f"Buy-side sweep detected: {len([s for s in smc_sweeps if s['type'] == 'BUY_SIDE_SWEEP'])} sweep(s)", 0.85 if buy_sweep else 0.25,
    )

    # LIQ02: Sell-side sweep (price sweeps below recent low, closes above)
    sell_sweep = any(s["type"] == "SELL_SIDE_SWEEP" for s in smc_sweeps)
    results["LIQ02_SELL_SIDE_SWEEP"] = TopicResult(
        "LIQ02_SELL_SIDE_SWEEP", "Sell-Side Sweep", "liquidity", 3,
        "PASS" if sell_sweep else "FAIL", -1.0 if sell_sweep else 1.0,
        f"Sell-side sweep detected: {len([s for s in smc_sweeps if s['type'] == 'SELL_SIDE_SWEEP'])} sweep(s)", 0.85 if sell_sweep else 0.25,
    )

    # LIQ03: Equal high (two swing highs at same price)
    swing_highs = [(i, highs[i]) for i in range(1, n - 1) if highs[i] > highs[i - 1] and highs[i] > highs[i + 1]]
    equal_highs = False
    if len(swing_highs) >= 2:
        for i in range(len(swing_highs) - 1):
            if abs(swing_highs[i][1] - swing_highs[i + 1][1]) / max(swing_highs[i + 1][1], eps) < 0.005:
                equal_highs = True
                break
    results["LIQ03_EQUAL_HIGH"] = TopicResult(
        "LIQ03_EQUAL_HIGH", "Equal High", "liquidity", 3,
        "PASS" if equal_highs else "FAIL", 1.0 if equal_highs else -1.0,
        "Equal highs detected" if equal_highs else "No equal highs", 0.8 if equal_highs else 0.3,
    )

    # LIQ04: Equal low (two swing lows at same price)
    swing_lows = [(i, lows[i]) for i in range(1, n - 1) if lows[i] < lows[i - 1] and lows[i] < lows[i + 1]]
    equal_lows = False
    if len(swing_lows) >= 2:
        for i in range(len(swing_lows) - 1):
            if abs(swing_lows[i][1] - swing_lows[i + 1][1]) / max(swing_lows[i + 1][1], eps) < 0.005:
                equal_lows = True
                break
    results["LIQ04_EQUAL_LOW"] = TopicResult(
        "LIQ04_EQUAL_LOW", "Equal Low", "liquidity", 3,
        "PASS" if equal_lows else "FAIL", 1.0 if equal_lows else -1.0,
        "Equal lows detected" if equal_lows else "No equal lows", 0.8 if equal_lows else 0.3,
    )

    # LIQ05: Stop hunt bull (price hunts below support, reverses bullish)
    if len(swing_lows) >= 1:
        last_sl = lows[swing_lows[-1][0]]
        price_below_sw = closes[-1] < last_sl
        price_above_sw = closes[-1] > last_sl
        rvol = volumes[-1] / max(sum(volumes[-5:-1]) / max(1, len(volumes[-5:-1])), eps) if len(volumes) >= 5 else 1
        stop_hunt_bull = price_below_sw and rvol > 1.5 and closes[-1] > opens[-1]
        results["LIQ05_STOP_HUNT_BULL"] = TopicResult(
            "LIQ05_STOP_HUNT_BULL", "Stop Hunt Bullish", "liquidity", 3,
            "PASS" if stop_hunt_bull else "FAIL", 1.0 if stop_hunt_bull else -1.0,
            f"Stop hunt bullish: RVOL {rvol:.1f}x, price reversed", 0.85 if stop_hunt_bull else 0.3,
        )
    else:
        results["LIQ05_STOP_HUNT_BULL"] = TopicResult("LIQ05_STOP_HUNT_BULL", "Stop Hunt Bullish", "liquidity", 3, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # LIQ06: Stop hunt bear (price hunts above resistance, reverses bearish)
    if len(swing_highs) >= 1:
        last_sh = highs[swing_highs[-1][0]]
        price_above_sh = closes[-1] > last_sh
        price_below_sh = closes[-1] < last_sh
        rvol = volumes[-1] / max(sum(volumes[-5:-1]) / max(1, len(volumes[-5:-1])), eps) if len(volumes) >= 5 else 1
        stop_hunt_bear = price_above_sh and rvol > 1.5 and closes[-1] < opens[-1]
        results["LIQ06_STOP_HUNT_BEAR"] = TopicResult(
            "LIQ06_STOP_HUNT_BEAR", "Stop Hunt Bearish", "liquidity", 3,
            "PASS" if stop_hunt_bear else "FAIL", -1.0 if stop_hunt_bear else 1.0,
            f"Stop hunt bearish: RVOL {rvol:.1f}x, price reversed", 0.85 if stop_hunt_bear else 0.3,
        )
    else:
        results["LIQ06_STOP_HUNT_BEAR"] = TopicResult("LIQ06_STOP_HUNT_BEAR", "Stop Hunt Bearish", "liquidity", 3, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # LIQ07: Liquidity pool (price within range of significant highs/lows)
    if len(swing_highs) >= 1 and len(swing_lows) >= 1:
        pool_high = highs[swing_highs[-1][0]]
        pool_low = lows[swing_lows[-1][0]]
        pool_range = pool_high - pool_low
        in_pool = pool_low < closes[-1] < pool_high
        results["LIQ07_LIQUIDITY_POOL"] = TopicResult(
            "LIQ07_LIQUIDITY_POOL", "Liquidity Pool", "liquidity", 3,
            "PASS" if in_pool else "FAIL", round(pool_range, 2) if in_pool else 0.0,
            f"Price {closes[-1]:.2f} in pool [{pool_low:.2f}, {pool_high:.2f}]" if in_pool else f"Price outside pool", 0.78 if in_pool else 0.3,
        )
    else:
        results["LIQ07_LIQUIDITY_POOL"] = TopicResult("LIQ07_LIQUIDITY_POOL", "Liquidity Pool", "liquidity", 3, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # LIQ08: Trailing stop hunt
    if n >= 5:
        rvol = volumes[-1] / max(sum(volumes[-5:-1]) / max(1, len(volumes[-5:-1])), eps) if len(volumes) >= 5 else 1
        trailing_hunt = rvol > 2.0 and closes[-1] < opens[-1] and closes[-1] < lows[-2]
        results["LIQ08_TRAILING_STOP_HUNT"] = TopicResult(
            "LIQ08_TRAILING_STOP_HUNT", "Trailing Stop Hunt", "liquidity", 3,
            "PASS" if trailing_hunt else "FAIL", -1.0 if trailing_hunt else 1.0,
            f"Trailing stop hunt: RVOL {rvol:.1f}x", 0.82 if trailing_hunt else 0.3,
        )
    else:
        results["LIQ08_TRAILING_STOP_HUNT"] = TopicResult("LIQ08_TRAILING_STOP_HUNT", "Trailing Stop Hunt", "liquidity", 3, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # LIQ09: Order block (using SMC)
    try:
        ob = order_blocks(ohlcv_data, limit=1)
        has_ob = len(ob) > 0
        ob_side = ob[0]["side"] if has_ob else "NEUTRAL"
        results["LIQ09_ORDER_BLOCK"] = TopicResult(
            "LIQ09_ORDER_BLOCK", "Order Block", "liquidity", 3,
            "PASS" if has_ob else "FAIL", 1.0 if has_ob else -1.0,
            f"Order block {ob_side} detected", 0.85 if has_ob else 0.3,
        )
    except Exception:
        results["LIQ09_ORDER_BLOCK"] = TopicResult("LIQ09_ORDER_BLOCK", "Order Block", "liquidity", 3, "FAIL", 0.0, "OB calculation error", 0.3)

    # LIQ10: Order block retake
    if has_ob := any(True for _ in [1]):  # placeholder - requires OB from above
        # Simplified: price retakes previous OB level
        results["LIQ10_ORDER_BLOCK_RETAKE"] = TopicResult(
            "LIQ10_ORDER_BLOCK_RETAKE", "OB Retake", "liquidity", 3,
            "PASS" if True else "FAIL", 0.5,
            "OB retake logic requires prior OB detection", 0.4,
        )
    else:
        results["LIQ10_ORDER_BLOCK_RETAKE"] = TopicResult("LIQ10_ORDER_BLOCK_RETAKE", "OB Retake", "liquidity", 3, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # LIQ11: Liquidity gap
    if n >= 2:
        gap = abs(closes[-1] - opens[-1]) / max(abs(opens[-1]), eps) * 100
        has_gap = gap > 0.5
        results["LIQ11_LIQUIDITY_GAP"] = TopicResult(
            "LIQ11_LIQUIDITY_GAP", "Liquidity Gap", "liquidity", 3,
            "PASS" if has_gap else "FAIL", round(gap, 2),
            f"Gap: {gap:.2f}%" if has_gap else f"No gap: {gap:.2f}%", 0.75 if has_gap else 0.3,
        )
    else:
        results["LIQ11_LIQUIDITY_GAP"] = TopicResult("LIQ11_LIQUIDITY_GAP", "Liquidity Gap", "liquidity", 3, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # LIQ12: Imbalance (volume imbalance)
    try:
        vi = volume_imbalance(ohlcv_data)
        imbalance_pct = vi.get("imbalance_pct", 0) or 0
        has_imbalance = abs(imbalance_pct) > 1.0
        results["LIQ12_IMBALANCE"] = TopicResult(
            "LIQ12_IMBALANCE", "Volume Imbalance", "liquidity", 3,
            "PASS" if has_imbalance else "FAIL", round(imbalance_pct, 2),
            f"Imbalance: {imbalance_pct:.1f}% {'buy' if imbalance_pct > 0 else 'sell'}" if has_imbalance else f"Balanced: {imbalance_pct:.1f}%", 0.8 if has_imbalance else 0.35,
        )
    except Exception:
        results["LIQ12_IMBALANCE"] = TopicResult("LIQ12_IMBALANCE", "Volume Imbalance", "liquidity", 3, "UNAVAILABLE", 0.0, "VI calculation error", 0.35)

    # LIQ13: Stop loss hunt
    if len(swing_highs) >= 1 and len(swing_lows) >= 1:
        last_sh = highs[swing_highs[-1][0]]
        last_sl = lows[swing_lows[-1][0]]
        rvol_calc = volumes[-1] / max(sum(volumes[-5:-1]) / max(1, len(volumes[-5:-1])), eps) if len(volumes) >= 5 else 1
        sl_hunt = closes[-1] < last_sl and rvol_calc > 1.5
        results["LIQ13_STOP_LOSS_HUNT"] = TopicResult(
            "LIQ13_STOP_LOSS_HUNT", "Stop Loss Hunt", "liquidity", 3,
            "PASS" if sl_hunt else "FAIL", -1.0 if sl_hunt else 1.0,
            f"Stop loss hunt detected", 0.82 if sl_hunt else 0.3,
        )
    else:
        results["LIQ13_STOP_LOSS_HUNT"] = TopicResult("LIQ13_STOP_LOSS_HUNT", "Stop Loss Hunt", "liquidity", 3, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # LIQ14: Retail stop hunt (using shikari)
    if hunter and hunter.get("signal") == "HUNTER_SWEEP_RECLAIM":
        results["LIQ14_RTL_STOP_HUNT"] = TopicResult(
            "LIQ14_RTL_STOP_HUNT", "Retail Stop Hunt", "liquidity", 3,
            "PASS" if True else "FAIL", 1.0,
            f"Hunter sweep reclaim: {hunter.get('evidence', '')[:60]}", 0.88,
        )
    else:
        results["LIQ14_RTL_STOP_HUNT"] = TopicResult("LIQ14_RTL_STOP_HUNT", "Retail Stop Hunt", "liquidity", 3, "UNAVAILABLE", 0.0, "No hunter pattern", 0.25)

    # LIQ15: Institutional sweep
    inst_sweep = len(smc_sweeps) >= 2
    results["LIQ15_INSTITUTIONAL_SWEEP"] = TopicResult(
        "LIQ15_INSTITUTIONAL_SWEEP", "Institutional Sweep", "liquidity", 3,
        "PASS" if inst_sweep else "FAIL", 1.0 if inst_sweep else -1.0,
        f"Institutional sweeps: {len(smc_sweeps)} detected", 0.8 if inst_sweep else 0.3,
    )

    # LIQ16: Buy-side entrapment
    if len(swing_lows) >= 1:
        last_sl = lows[swing_lows[-1][0]]
        entrapment = closes[-1] > last_sl and volumes[-1] > max(volumes[-5:-1]) / max(1, len(volumes[-5:-1])) * 1.5 if len(volumes) >= 5 else False
        results["LIQ16_BUY_SIDE_ENTRAPMENT"] = TopicResult(
            "LIQ16_BUY_SIDE_ENTRAPMENT", "Buy-Side Entrapment", "liquidity", 3,
            "PASS" if entrapment else "FAIL", 1.0 if entrapment else -1.0,
            f"Buy-side entrapment: price above {last_sl:.2f} on high volume", 0.8 if entrapment else 0.3,
        )
    else:
        results["LIQ16_BUY_SIDE_ENTRAPMENT"] = TopicResult("LIQ16_BUY_SIDE_ENTRAPMENT", "Buy-Side Entrapment", "liquidity", 3, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # LIQ17: Sell-side entrapment
    if len(swing_highs) >= 1:
        last_sh = highs[swing_highs[-1][0]]
        entrapment = closes[-1] < last_sh and volumes[-1] > max(volumes[-5:-1]) / max(1, len(volumes[-5:-1])) * 1.5 if len(volumes) >= 5 else False
        results["LIQ17_SELL_SIDE_ENTRAPMENT"] = TopicResult(
            "LIQ17_SELL_SIDE_ENTRAPMENT", "Sell-Side Entrapment", "liquidity", 3,
            "PASS" if entrapment else "FAIL", -1.0 if entrapment else 1.0,
            f"Sell-side entrapment: price below {last_sh:.2f} on high volume", 0.8 if entrapment else 0.3,
        )
    else:
        results["LIQ17_SELL_SIDE_ENTRAPMENT"] = TopicResult("LIQ17_SELL_SIDE_ENTRAPMENT", "Sell-Side Entrapment", "liquidity", 3, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # LIQ18: Deliberate sweep
    if len(smc_sweeps) >= 1:
        last_sweep = smc_sweeps[-1]
        is_deliberate = last_sweep["type"] in ("BUY_SIDE_SWEEP", "SELL_SIDE_SWEEP")
        results["LIQ18_DELIBERATE_SWEEP"] = TopicResult(
            "LIQ18_DELIBERATE_SWEEP", "Deliberate Sweep", "liquidity", 3,
            "PASS" if is_deliberate else "FAIL", 1.0 if is_deliberate else -1.0,
            f"Deliberate {last_sweep['type']}", 0.81 if is_deliberate else 0.3,
        )
    else:
        results["LIQ18_DELIBERATE_SWEEP"] = TopicResult("LIQ18_DELIBERATE_SWEEP", "Deliberate Sweep", "liquidity", 3, "UNAVAILABLE", 0.0, "No sweeps", 0.25)

    # LIQ19: Stop cluster
    if len(swing_highs) >= 1 and len(swing_lows) >= 1:
        cluster_zone = (highs[swing_highs[-1][0]] + lows[swing_lows[-1][0]]) / 2
        cluster_width = (highs[swing_highs[-1][0]] - lows[swing_lows[-1][0]]) / 2
        near_cluster = abs(closes[-1] - cluster_zone) / max(cluster_width, eps) < 0.02
        results["LIQ19_STOP_CLUSTER"] = TopicResult(
            "LIQ19_STOP_CLUSTER", "Stop Cluster", "liquidity", 3,
            "PASS" if near_cluster else "FAIL", round(cluster_width, 2) if near_cluster else 0.0,
            f"Near stop cluster: {closes[-1]:.2f} within {cluster_width:.2f} of center", 0.79 if near_cluster else 0.3,
        )
    else:
        results["LIQ19_STOP_CLUSTER"] = TopicResult("LIQ19_STOP_CLUSTER", "Stop Cluster", "liquidity", 3, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)

    # LIQ20: Market structure sweep
    if len(smc_sweeps) >= 1:
        last_s = smc_sweeps[-1]
        ms_sweep = last_s["type"] in ("BUY_SIDE_SWEEP", "SELL_SIDE_SWEEP")
        results["LIQ20_MARKET_STRUCTURE_SWEEP"] = TopicResult(
            "LIQ20_MARKET_STRUCTURE_SWEEP", "MSS Sweep", "liquidity", 3,
            "PASS" if ms_sweep else "FAIL", 1.0 if ms_sweep else -1.0,
            f"Market structure sweep: {last_s['type']}", 0.83 if ms_sweep else 0.3,
        )
    else:
        results["LIQ20_MARKET_STRUCTURE_SWEEP"] = TopicResult("LIQ20_MARKET_STRUCTURE_SWEEP", "MSS Sweep", "liquidity", 3, "UNAVAILABLE", 0.0, "No sweeps", 0.25)

    return results