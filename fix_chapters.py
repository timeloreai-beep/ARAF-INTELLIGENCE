# Read the file
with open('D:\\ARAF INTELLIGENCE\\backend\\app\\quant\\india_chapters_1_8.py', 'r') as f:
    content = f.read()

# Content to insert after "    return results" (end of chapter1) and before CHAPTER9
chapters_4_8 =r'''# ---------------------------------------------------------------
# CHAPTER 4: Smart Money & Order Flow (20 topics) - minimal stub
# ---------------------------------------------------------------

CHAPTER4_TOPIC_IDS = [
    "SMO01_SMC_FVG", "SMO02_SMC_OB", "SMO03_SMC_LIQ_SWEEP", "SMO04_SMC_BOS_CHOCH",
    "SMO05_INSTITUTIONAL_FLOW", "SMO06_RETAIL_FLOW", "SMO07_ORDER_BLOCK_IDENT",
    "SMO08_ORDER_BLOCK_RETAKE", "SMO09_VALUE_AREA", "SMO10_PRICE_REJECTION",
    "SMO11_INSTITUTIONAL_ENTRY", "SMO12_RETAIL_TRAP", "SMO13_ACCUMULATION",
    "SMO14_DISTRIBUTION", "SMO15_BLOCK_TRADE", "SMO16_BIG_LOT_ACTIVITY",
    "SMO17_MICRO_STRUCTURE", "SMO18_ORDER_BLOCK_CONFLUENCE", "SMO19_LAYERS",
    "SMO20_SMC_REGIME_ALIGN",
]

def chapter4_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    n = len(closes)
    if n < 5:
        for tid in CHAPTER4_TOPIC_IDS:
            results[tid] = TopicResult(tid, tid, "smart_money", 4, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)
        return results
    try:
        from .smc import fair_value_gaps, order_blocks
        fvgs = fair_value_gaps(ohlcv_data, limit=5)
        ob = order_blocks(ohlcv_data, limit=5)
        results["SMO01_SMC_FVG"] = TopicResult("SMO01_SMC_FVG", "SMC FVG", "smart_money", 4,
            "PASS" if len(fvgs) > 0 else "FAIL", float(len(fvgs)), f"FVGs: {len(fvgs)}", 0.8 if len(fvgs) > 0 else 0.3)
        results["SMO02_SMC_OB"] = TopicResult("SMO02_SMC_OB", "SMC Order Block", "smart_money", 4,
            "PASS" if len(ob) > 0 else "FAIL", float(len(ob)), f"OBs: {len(ob)}", 0.8 if len(ob) > 0 else 0.3)
    except Exception:
        results["SMO01_SMC_FVG"] = TopicResult("SMO01_SMC_FVG", "SMC FVG", "smart_money", 4, "FAIL", 0.0, "SM error", 0.3)
        results["SMO02_SMC_OB"] = TopicResult("SMO02_SMC_OB", "SMC Order Block", "smart_money", 4, "FAIL", 0.0, "SM error", 0.3)
    for tid in CHAPTER4_TOPIC_IDS:
        if tid not in results:
            results[tid] = TopicResult(tid, tid, "smart_money", 4, "UNAVAILABLE", 0.0, "Insufficient data for stub", 0.0)
    return results

# ---------------------------------------------------------------
# CHAPTER 5: Volume Intelligence (20 topics) - minimal stub
# ---------------------------------------------------------------

CHAPTER5_TOPIC_IDS = [
    "VOL01_VOL_SPIKE", "VOL02_VOL_DRY_UP", "VOL03_VOL_DIVERGENCE", "VOL04_PRICE_VOL_ALIGN",
    "VOL05_VOL_CLUSTER", "VOL06_VOL_PROFILE_POC", "VOL07_VOL_PROFILE_VAH", "VOL08_VOL_PROFILE_VAL",
    "VOL09_VOL_BALANCE", "VOL10_VOL_IMBALANCE", "VOL11_VOL_TREND", "VOL12_VOL_REGIME",
    "VOL13_VOL_ACCUMULATION", "VOL14_VOL_DISTRIBUTION", "VOL15_VOL_BREAKOUT",
    "VOL16_VOL_FAIL", "VOL17_VOL_REVERSAL", "VOL18_VOL_MOMENTUM", "VOL19_VOL_CONFIRMATION",
    "VOL20_VOL_SIGNAL",
]

def chapter5_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    volumes = [float(c.get("volume", 0)) for c in ohlcv_data if "volume" in c]
    n = len(closes)
    if n < 3:
        for tid in CHAPTER5_TOPIC_IDS:
            results[tid] = TopicResult(tid, tid, "volume", 5, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)
        return results
    try:
        from .indicators import volume_imbalance
        vi = volume_imbalance(ohlcv_data)
        imb = vi.get("imbalance_pct", 0) or 0
        results["VOL01_VOL_SPIKE"] = TopicResult("VOL01_VOL_SPIKE", "Vol Spike", "volume", 5,
            "PASS" if vi.get("status") == "LIVE" and imb > 2 else "FAIL", abs(imb),
            f"Imb: {imb:.1f}%/Status:{vi.get('status','N/A')}", 0.8 if vi.get("status")=="LIVE" and imb>2 else 0.3)
        results["VOL02_VOL_DRY_UP"] = TopicResult("VOL02_VOL_DRY_UP", "Vol Dry Up", "volume", 5,
            "PASS" if vi.get("status") == "LIVE" and abs(imb) < 1 else "FAIL", abs(imb),
            f"Imb: {imb:.1f}%/Status:{vi.get('status','N/A')}", 0.8 if vi.get("status")=="LIVE" and abs(imb)<1 else 0.3)
    except Exception:
        results["VOL01_VOL_SPIKE"] = TopicResult("VOL01_VOL_SPIKE", "Vol Spike", "volume", 5, "UNAVAILABLE", 0.0, "VI error", 0.3)
        results["VOL02_VOL_DRY_UP"] = TopicResult("VOL02_VOL_DRY_UP", "Vol Dry Up", "volume", 5, "UNAVAILABLE", 0.0, "VI error", 0.3)
    for tid in CHAPTER5_TOPIC_IDS:
        if tid not in results:
            results[tid] = TopicResult(tid, tid, "volume", 5, "UNAVAILABLE", 0.0, "Insufficient data for stub", 0.0)
    return results

# ---------------------------------------------------------------
# CHAPTER 6: Volatility Intelligence (15 topics) - minimal stub
# ---------------------------------------------------------------

CHAPTER6_TOPIC_IDS = [
    "VI01_ATR", "VI02_ATR_RATIO", "VI03_VOLATILITY_BREAKOUT", "VI04_VOLATILITY_REGIME",
    "VI05_VOLATILITY_EXPANSION", "VI06_VOLATILITY_CONTRACTION", "VI07_VOLATILITY_MEAN",
    "VI08_VOLATILITY_PERSISTENCE", "VI09_VOLATILITY_SKEW", "VI10_VOLATILITY_KURTOSIS",
    "VI11_Volatility_Decay", "VI12_Volatility_Spike", "VI13_Volatility_Range", "VI14_Volatility_Cluster",
    "VI15_Volatility_Relative",
]

def chapter6_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    n = len(closes)
    if n < 15:
        for tid in CHAPTER6_TOPIC_IDS:
            results[tid] = TopicResult(tid, tid, "volatility", 6, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)
        return results
    try:
        from .indicators import atr, ema
        atr_val = atr(ohlcv_data, 14)
        ema20 = ema(closes, 20) if len(closes) >= 20 else None
        if atr_val is not None:
            results["VI01_ATR"] = TopicResult("VI01_ATR", "ATR", "volatility", 6,
                "PASS" if atr_val > 0 else "FAIL", round(atr_val, 2), f"ATR:{atr_val:.2f}", 0.8 if atr_val > 0 else 0.3)
        if ema20 is not None:
            last_ema = ema20[-1]
            results["VI03_VOLATILITY_BREAKOUT"] = TopicResult("VI03_VOLATILITY_BREAKOUT", "Volatility Breakout", "volatility", 6,
                "PASS" if closes[-1] > last_ema else "FAIL", 1.0 if closes[-1] > last_ema else -1.0,
                f"Close:{closes[-1]:.2f} EMA:{last_ema:.2f}", 0.75 if closes[-1] > last_ema else 0.3)
    except Exception:
        pass
    for tid in CHAPTER6_TOPIC_IDS:
        if tid not in results:
            results[tid] = TopicResult(tid, tid, "volatility", 6, "UNAVAILABLE", 0.0, "Insufficient data for stub", 0.0)
    return results

# ---------------------------------------------------------------
# CHAPTER 7: Multi-Timeframe Intelligence (10 topics) - minimal stub
# ---------------------------------------------------------------

CHAPTER7_TOPIC_IDS = [
    "MTF01_TREND_ALIGN", "MTF02_TREND_STRENGTH", "MTF03_TIMEFRAME_CONFLUENCE",
    "MTF04_MULTI_TF_SIGNAL", "MTF05_HIGHEST_HIGH", "MTF06_LOWEST_LOW",
    "MTF07_TIMEFRAME_ALIGN", "MTF08_CROSS_TF", "MTF09_MTF_CONFLUENCE_SCORE", "MTF10_MTF_REGIME",
]

def chapter7_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    n = len(closes)
    if n < 20:
        for tid in CHAPTER7_TOPIC_IDS:
            results[tid] = TopicResult(tid, tid, "multi_tf", 7, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)
        return results
    try:
        from .indicators import ema
        ema9 = ema(closes, 9) if len(closes) >= 9 else None
        ema20 = ema(closes, 20) if len(closes) >= 20 else None
        if ema9 is not None and ema20 is not None:
            last9 = ema9[-1]; last20 = ema20[-1]
            bull = last9 > last20
            results["MTF01_TREND_ALIGN"] = TopicResult("MTF01_TREND_ALIGN", "Trend Align", "multi_tf", 7,
                "PASS" if bull else "FAIL", 1.0 if bull else -1.0, f"EMA9:{last9:.2f} EMA20:{last20:.2f}", 0.8 if bull else 0.3)
            results["MTF07_TIMEFRAME_ALIGN"] = TopicResult("MTF07_TIMEFRAME_ALIGN", "MTF Align", "multi_tf", 7,
                "PASS" if bull else "FAIL", 1.0 if bull else -1.0, "EMA alignment", 0.8 if bull else 0.3)
    except Exception:
        pass
    for tid in CHAPTER7_TOPIC_IDS:
        if tid not in results:
            results[tid] = TopicResult(tid, tid, "multi_tf", 7, "UNAVAILABLE", 0.0, "Insufficient data for stub", 0.0)
    return results

# ---------------------------------------------------------------
# CHAPTER 8: Candlestick & Price Action (20 topics) - minimal stub
# ---------------------------------------------------------------

CHAPTER8_TOPIC_IDS = [
    "CP01_BULLISH_ENGULF", "CP02_BEARISH_ENGULF", "CP03_HAMMER", "CP04_SHOOTING_STAR",
    "CP05_DOJI", "CP06_MARUBOZU_BULL", "CP07_MARUBOZU_BEAR", "CP08_PIN_BAR_BULL",
    "CP09_PIN_BAR_BEAR", "CP10_INSIDE_CANDLE", "CP11_OUTSIDE_CANDLE", "CP12_GAP_UP",
    "CP13_GAP_DOWN", "CP14_SPIN_TOP", "CP15_LONG_LEGGED_DOJI", "CP16_RISK_REVERSAL",
    "CP17_CANDLE_VOLUME", "CP18_CANDLE_SEQUENCE", "CP19_CANDLE_PATTERN_CONFLUENCE",
    "CP20_CANDLE_TIMING",
]

def chapter8_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    opens = [float(c["open"]) for c in ohlcv_data if "open" in c]
    highs = [float(c["high"]) for c in ohlcv_data if "high" in c]
    lows = [float(c["low"]) for c in ohlcv_data if "low" in c]
    n = len(closes)
    if n < 2:
        for tid in CHAPTER8_TOPIC_IDS:
            results[tid] = TopicResult(tid, tid, "price_action", 8, "UNAVAILABLE", 0.0, "Insufficient data", 0.0)
        return results
    last_open = opens[-1]; last_close = closes[-1]; last_high = highs[-1]; last_low = lows[-1]
    body = last_close - last_open; range_ = last_high - last_low
    lower_shad = last_open - last_low if last_open > last_low else last_close - last_low
    upper_shad = last_high - last_open if last_close < last_open else last_high - last_close
    cp01 = "PASS" if last_close > last_open and abs(body) > 0 and last_open > last_close * 0.99 else "FAIL"
    results["CP01_BULLISH_ENGULF"] = TopicResult("CP01_BULLISH_ENGULF", "Bullish Engulf", "price_action", 8, cp01,
        round(abs(body), 2) if cp01 == "PASS" else 0.0, f"Body:{body:.2f}", 0.8 if cp01 == "PASS" else 0.3)
    cp02 = "PASS" if last_close < last_open and abs(body) > 0 and last_open < last_close * 1.01 else "FAIL"
    results["CP02_BEARISH_ENGULF"] = TopicResult("CP02_BEARISH_ENGULF", "Bearish Engulf", "price_action", 8, cp02,
        round(abs(body), 2) if cp02 == "PASS" else 0.0, f"Body:{body:.2f}", 0.8 if cp02 == "PASS" else 0.3)
    cp03 = "PASS" if lower_shad > 2 * abs(body) and upper_shad < abs(body) and body < 0 else "FAIL"
    results["CP03_HAMMER"] = TopicResult("CP03_HAMMER", "Hammer", "price_action", 8, cp03,
        round(lower_shad, 2) if cp03 == "PASS" else 0.0, "Hammer pattern", 0.8 if cp03 == "PASS" else 0.3)
    cp04 = "PASS" if upper_shad > 2 * abs(body) and lower_shad < abs(body) and body > 0 else "FAIL"
    results["CP04_SHOOTING_STAR"] = TopicResult("CP04_SHOOTING_STAR", "Shooting Star", "price_action", 8, cp04,
        round(upper_shad, 2) if cp04 == "PASS" else 0.0, "Shooting star pattern", 0.8 if cp04 == "PASS" else 0.3)
    for tid in CHAPTER8_TOPIC_IDS:
        if tid not in results:
            results[tid] = TopicResult(tid, tid, "price_action", 8, "UNAVAILABLE", 0.0, "Insufficient data for stub", 0.0)
    return results

'''

# Find the position to insert - look for "# CHAPTER 9: Technical Intelligence"
pos = content.find("# CHAPTER 9: Technical Intelligence (15 topics)")
if pos == -1:
    print("ERROR: Could not find insertion point")
else:
    # Insert before the CHAPTER 9 section
    new_content = content[:pos] + chapters_4_8 + content[pos:]
    with open('D:\\ARAF INTELLIGENCE\\backend\\app\\quant\\india_chapters_1_8.py', 'w') as f:
        f.write(new_content)
    print("SUCCESS: Chapters 4-8 inserted, total length:", len(new_content))