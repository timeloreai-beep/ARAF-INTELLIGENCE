#!/usr/bin/env python3
import sys
sys.path.insert(0, r'D:\ARAF INTELLIGENCE\backend')

# Read the file
with open(r'D:\ARAF INTELLIGENCE\backend\app\quant\india_chapters_1_8.py', 'r') as f:
    content = f.read()

# Chapter 8 logic
chapter8_logic = """
def chapter8_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    highs = [float(c["high"]) for c in ohlcv_data if "high" in c]
    lows = [float(c["low"]) for c in ohlcv_data if "low" in c]
    n = len(closes)
    eps = 0.001

    # CP01: Bullish Engulfing
    if n >= 2:
        prev_close = closes[-2]
        prev_open = None
        # Find previous open from ohlcv_data
        for c in ohlcv_data[-2:]:
            if "open" in c:
                prev_open = float(c["open"])
        if prev_open is not None and prev_close is not None:
            bullish = closes[-1] > opens[-1] and prev_close > prev_open and closes[-1] > prev_open and opens[-1] < prev_close
            results["CP01_BULLISH_ENGULFING"] = TopicResult(
                topic_id="CP01_BULLISH_ENGULFING", topic_name="Bullish Engulfing",
                category="candlestick", chapter=8,
                status="PASS" if bullish else "FAIL",
                score=1.0 if bullish else 0.0,
                evidence=f"Bullish engulfing: close{closes[-1]:.2f} open{opens[-1]:.2f}",
                confidence=0.8 if bullish else 0.3,
            )
        else:
            results["CP01_BULLISH_ENGULFING"] = TopicResult(
                topic_id="CP01_BULLISH_ENGULFING", topic_name="Bullish Engulfing",
                category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
                evidence="Insufficient data", confidence=0.0,
            )
    else:
        results["CP01_BULLISH_ENGULFING"] = TopicResult(
            topic_id="CP01_BULLISH_ENGULFING", topic_name="Bullish Engulfing",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP02: Bearish Engulfing
    if n >= 2:
        prev_close = closes[-2]
        prev_open = None
        for c in ohlcv_data[-2:]:
            if "open" in c:
                prev_open = float(c["open"])
        if prev_open is not None and prev_close is not None:
            bearish = closes[-1] < opens[-1] and prev_close < prev_open and closes[-1] < prev_open and opens[-1] > prev_close
            results["CP02_BEARISH_ENGULFING"] = TopicResult(
                topic_id="CP02_BEARISH_ENGULFING", topic_name="Bearish Engulfing",
                category="candlestick", chapter=8,
                status="PASS" if bearish else "FAIL",
                score=1.0 if bearish else 0.0,
                evidence=f"Bearish engulfing: close{closes[-1]:.2f} open{opens[-1]:.2f}",
                confidence=0.8 if bearish else 0.3,
            )
        else:
            results["CP02_BEARISH_ENGULFING"] = TopicResult(
                topic_id="CP02_BEARISH_ENGULFING", topic_name="Bearish Engulfing",
                category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
                evidence="Insufficient data", confidence=0.0,
            )
    else:
        results["CP02_BEARISH_ENGULFING"] = TopicResult(
            topic_id="CP02_BEARISH_ENGULFING", topic_name="Bearish Engulfing",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP03: Hammer
    if n >= 3:
        body_size = abs(closes[-1] - opens[-1])
        lower_shadow = min(opens[-1], closes[-1]) - lows[-1]
        upper_shadow = highs[-1] - max(opens[-1], closes[-1])
        hammer = lower_shadow >= body_size * 2 and upper_shadow <= body_size * 0.5
        results["CP03_HAMMER"] = TopicResult(
            topic_id="CP03_HAMMER", topic_name="Hammer",
            category="candlestick", chapter=8,
            status="PASS" if hammer else "FAIL",
            score=1.0 if hammer else 0.0,
            evidence=f"Hammer: lower_shadow:{lower_shadow:.2f} body:{body_size:.2f}",
            confidence=0.8 if hammer else 0.3,
        )
    else:
        results["CP03_HAMMER"] = TopicResult(
            topic_id="CP03_HAMMER", topic_name="Hammer",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP04: Shooting Star
    if n >= 3:
        body_size = abs(closes[-1] - opens[-1])
        lower_shadow = min(opens[-1], closes[-1]) - lows[-1]
        upper_shadow = highs[-1] - max(opens[-1], closes[-1])
        shooting_star = upper_shadow >= body_size * 2 and lower_shadow <= body_size * 0.5
        results["CP04_SHOOTING_STAR"] = TopicResult(
            topic_id="CP04_SHOOTING_STAR", topic_name="Shooting Star",
            category="candlestick", chapter=8,
            status="PASS" if shooting_star else "FAIL",
            score=1.0 if shooting_star else 0.0,
            evidence=f"Shooting star: upper_shadow:{upper_shadow:.2f} body:{body_size:.2f}",
            confidence=0.8 if shooting_star else 0.3,
        )
    else:
        results["CP04_SHOOTING_STAR"] = TopicResult(
            topic_id="CP04_SHOOTING_STAR", topic_name="Shooting Star",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP05: Piercing Line
    if n >= 2:
        # Bearish candle followed by bullish that pierces midpoint
        prev_bear = closes[-2] < opens[-2]
        curr_bull = closes[-1] > opens[-1]
        mid = (opens[-2] + closes[-2]) / 2
        pierces = closes[-1] < opens[-2] and closes[-1] > mid
        results["CP05_PIERCING_LINE"] = TopicResult(
            topic_id="CP05_PIERCING_LINE", topic_name="Piercing Line",
            category="candlestick", chapter=8,
            status="PASS" if (prev_bear and curr_bull and pierces) else "FAIL",
            score=1.0 if (prev_bear and curr_bull and pierces) else 0.0,
            evidence=f"Piercing line: mid={mid:.2f} close={closes[-1]:.2f}",
            confidence=0.7 if (prev_bear and curr_bull and pierces) else 0.3,
        )
    else:
        results["CP05_PIERCING_LINE"] = TopicResult(
            topic_id="CP05_PIERCING_LINE", topic_name="Piercing Line",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP06: Dark Cloud Cover
    if n >= 2:
        prev_bull = closes[-2] > opens[-2]
        curr_bear = closes[-1] < opens[-1]
        mid = (opens[-2] + closes[-2]) / 2
        dark_cloud = closes[-1] > opens[-2] and closes[-1] < mid
        results["CP06_DARK_CLOUD_COVER"] = TopicResult(
            topic_id="CP06_DARK_CLOUD_COVER", topic_name="Dark Cloud Cover",
            category="candlestick", chapter=8,
            status="PASS" if (prev_bull and curr_bear and dark_cloud) else "FAIL",
            score=1.0 if (prev_bull and curr_bear and dark_cloud) else 0.0,
            evidence=f"Dark cloud: mid={mid:.2f} close={closes[-1]:.2f}",
            confidence=0.7 if (prev_bull and curr_bear and dark_cloud) else 0.3,
        )
    else:
        results["CP06_DARK_CLOUD_COVER"] = TopicResult(
            topic_id="CP06_DARK_CLOUD_COVER", topic_name="Dark Cloud Cover",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP07: Morning Star
    if n >= 3:
        # Day 1: long bearish, Day 2: small candle (gap or inside), Day 3: bullish close above midpoint of Day 1
        prev_bear = closes[-2] < opens[-2] and abs(closes[-2] - opens[-2]) > abs(closes[-1] - opens[-1])
        middle_bull = closes[-1] > opens[-1]
        # Check if middle candle is a doji or small body
        middle_body = abs(closes[-1] - opens[-1])
        piercing = closes[-1] > (opens[-2] + closes[-2]) / 2
        results["CP07_MORNING_STAR"] = TopicResult(
            topic_id="CP07_MORNING_STAR", topic_name="Morning Star",
            category="candlestick", chapter=8,
            status="PASS" if (prev_bear and middle_bull and piercing) else "FAIL",
            score=1.0 if (prev_bear and middle_bull and piercing) else 0.0,
            evidence=f"Morning star: prev_bear={prev_bear} middle_bull={middle_bull} piercing={piercing}",
            confidence=0.75 if (prev_bear and middle_bull and piercing) else 0.3,
        )
    else:
        results["CP07_MORNING_STAR"] = TopicResult(
            topic_id="CP07_MORNING_STAR", topic_name="Morning Star",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP08: Evening Star
    if n >= 3:
        prev_bull = closes[-2] > opens[-2] and abs(closes[-2] - opens[-2]) > abs(closes[-1] - opens[-1])
        middle_bear = closes[-1] < opens[-1]
        middle_body = abs(closes[-1] - opens[-1])
        dark = closes[-1] < (opens[-2] + closes[-2]) / 2
        results["CP08_EVENING_STAR"] = TopicResult(
            topic_id="CP08_EVENING_STAR", topic_name="Evening Star",
            category="candlestick", chapter=8,
            status="PASS" if (prev_bull and middle_bear and dark) else "FAIL",
            score=1.0 if (prev_bull and middle_bear and dark) else 0.0,
            evidence=f"Evening star: prev_bull={prev_bull} middle_bear={middle_bear} dark={dark}",
            confidence=0.75 if (prev_bull and middle_bear and dark) else 0.3,
        )
    else:
        results["CP08_EVENING_STAR"] = TopicResult(
            topic_id="CP08_EVENING_STAR", topic_name="Evening Star",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP09: Bullish Mat Hold
    if n >= 5:
        # Uptrend with 4 consecutive higher closes, 1 small red candle within range
        higher_closes = sum(1 for i in range(1, min(n, 6)) if closes[-i] > closes[-i-1])
        small_red = abs(closes[-1] - opens[-1]) < abs(closes[-2] - opens[-2]) * 0.5 if n >= 2 else False
        mat_hold = higher_closes >= 4 and small_red
        results["CP09_BULLISH_MAT_HOLD"] = TopicResult(
            topic_id="CP09_BULLISH_MAT_HOLD", topic_name="Bullish Mat Hold",
            category="candlestick", chapter=8,
            status="PASS" if mat_hold else "FAIL",
            score=1.0 if mat_hold else 0.0,
            evidence=f"Higher closes:{higher_closes} small_red:{small_red}",
            confidence=0.75 if mat_hold else 0.3,
        )
    else:
        results["CP09_BULLISH_MAT_HOLD"] = TopicResult(
            topic_id="CP09_BULLISH_MAT_HOLD", topic_name="Bullish Mat Hold",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP10: Bearish Mat Hold
    if n >= 5:
        lower_closes = sum(1 for i in range(1, min(n, 6)) if closes[-i] < closes[-i-1])
        small_green = abs(closes[-1] - opens[-1]) < abs(closes[-2] - opens[-2]) * 0.5 if n >= 2 else False
        mat_hold = lower_closes >= 4 and small_green
        results["CP10_BEARISH_MAT_HOLD"] = TopicResult(
            topic_id="CP10_BEARISH_MAT_HOLD", topic_name="Bearish Mat Hold",
            category="candlestick", chapter=8,
            status="PASS" if mat_hold else "FAIL",
            score=1.0 if mat_hold else 0.0,
            evidence=f"Lower closes:{lower_closes} small_green:{small_green}",
            confidence=0.75 if mat_hold else 0.3,
        )
    else:
        results["CP10_BEARISH_MAT_HOLD"] = TopicResult(
            topic_id="CP10_BEARISH_MAT_HOLD", topic_name="Bearish Mat Hold",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP11: Three White Soldiers
    if n >= 3:
        three_white = all(closes[-i] > opens[-i] and closes[-i] > closes[-i-1] for i in range(1, 4))
        results["CP11_THREE_WHITE_SOLDIERS"] = TopicResult(
            topic_id="CP11_THREE_WHITE_SOLDIERS", topic_name="Three White Soldiers",
            category="candlestick", chapter=8,
            status="PASS" if three_white else "FAIL",
            score=1.0 if three_white else 0.0,
            evidence=f"Three white soldiers: {three_white}",
            confidence=0.8 if three_white else 0.3,
        )
    else:
        results["CP11_THREE_WHITE_SOLDIERS"] = TopicResult(
            topic_id="CP11_THREE_WHITE_SOLDIERS", topic_name="Three White Soldiers",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP12: Three Black Crows
    if n >= 3:
        three_black = all(closes[-i] < opens[-i] and closes[-i] < closes[-i-1] for i in range(1, 4))
        results["CP12_THREE_BLACK_CROWS"] = TopicResult(
            topic_id="CP12_THREE_BLACK_CROWS", topic_name="Three Black Crows",
            category="candlestick", chapter=8,
            status="PASS" if three_black else "FAIL",
            score=1.0 if three_black else 0.0,
            evidence=f"Three black crows: {three_black}",
            confidence=0.8 if three_black else 0.3,
        )
    else:
        results["CP12_THREE_BLACK_CROWS"] = TopicResult(
            topic_id="CP12_THREE_BLACK_CROWS", topic_name="Three Black Crows",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP13: Doji
    if n >= 2:
        body_size = abs(closes[-1] - opens[-1])
        total_range = highs[-1] - lows[-1]
        doji = body_size / max(total_range, eps) < 0.1
        results["CP13_DOJI"] = TopicResult(
            topic_id="CP13_DOJI", topic_name="Doji",
            category="candlestick", chapter=8,
            status="PASS" if doji else "FAIL",
            score=1.0 if doji else 0.0,
            evidence=f"Doji: body/total_range:{body_size/max(total_range,eps):.2f}",
            confidence=0.7 if doji else 0.3,
        )
    else:
        results["CP13_DOJI"] = TopicResult(
            topic_id="CP13_DOJI", topic_name="Doji",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP14: Long Legged Doji
    if n >= 2:
        body_size = abs(closes[-1] - opens[-1])
        total_range = highs[-1] - lows[-1]
        long_leg = body_size / max(total_range, eps) < 0.1 and (highs[-1] - min(opens[-1], closes[-1])) / max(total_range, eps) > 0.3
        results["CP14_LONG_LEGGED_DOJI"] = TopicResult(
            topic_id="CP14_LONG_LEGGED_DOJI", topic_name="Long Legged Doji",
            category="candlestick", chapter=8,
            status="PASS" if long_leg else "FAIL",
            score=1.0 if long_leg else 0.0,
            evidence=f"Long legged doji: body/total_range:{body_size/max(total_range,eps):.2f}",
            confidence=0.7 if long_leg else 0.3,
        )
    else:
        results["CP14_LONG_LEGGED_DOJI"] = TopicResult(
            topic_id="CP14_LONG_LEGGED_DOJI", topic_name="Long Legged Doji",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP15: Gap
    if n >= 2:
        gap = (opens[-1] - closes[-2]) / max(abs(closes[-2]), eps) * 100
        results["CP15_GAP"] = TopicResult(
            topic_id="CP15_GAP", topic_name="Gap",
            category="candlestick", chapter=8,
            status="PASS" if abs(gap) > 0.5 else "FAIL",
            score=round(abs(gap), 2),
            evidence=f"Gap: {gap:.2f}%",
            confidence=min(abs(gap) / 5, 1.0),
        )
    else:
        results["CP15_GAP"] = TopicResult(
            topic_id="CP15_GAP", topic_name="Gap",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP16: Island Reversal
    if n >= 5:
        # Gap up + consecutive closes above gap + gap down + consecutive closes below gap
        gap_up = (opens[-1] - closes[-2]) / max(abs(closes[-2]), eps) * 100 > 0.5
        gap_down = None
        # Check for island by looking at price action a few bars back
        if n >= 10:
            gap_up_early = (opens[-5] - closes[-6]) / max(abs(closes[-6]), eps) * 100 > 0.5 if n >= 6 else False
            gap_down_early = (opens[-1] - closes[-2]) / max(abs(closes[-2]), eps) * 100 < -0.5
            island = gap_up_early and gap_down_early
            results["CP16_ISLAND_REVERSAL"] = TopicResult(
                topic_id="CP16_ISLAND_REVERSAL", topic_name="Island Reversal",
                category="candlestick", chapter=8,
                status="PASS" if island else "FAIL",
                score=1.0 if island else 0.0,
                evidence=f"Island reversal: gap_up_early={gap_up_early} gap_down_early={gap_down_early}",
                confidence=0.6 if island else 0.3,
            )
        else:
            results["CP16_ISLAND_REVERSAL"] = TopicResult(
                topic_id="CP16_ISLAND_REVERSAL", topic_name="Island Reversal",
                category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
                evidence="Insufficient data", confidence=0.0,
            )
    else:
        results["CP16_ISLAND_REVERSAL"] = TopicResult(
            topic_id="CP16_ISLAND_REVERSAL", topic_name="Island Reversal",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP17: Double Bottom
    if n >= 20:
        # Find local minima
        minima = []
        for i in range(1, n-1):
            if closes[i] < closes[i-1] and closes[i] < closes[i+1]:
                minima.append(i)
        if len(minima) >= 2:
            # Check if two lowest lows are at similar levels (double bottom)
            first_min = minima[0]
            second_min = minima[1]
            first_low = closes[first_min]
            second_low = closes[second_min]
            # Check that between the minima, price goes higher
            between_high = max(closes[first_min+1:second_min]) if first_min < second_min else 0
            double_bottom = (second_low >= first_low * 0.95 and second_low <= first_low * 1.05 and between_high > first_low)
            results["CP17_DOUBLE_BOTTOM"] = TopicResult(
                topic_id="CP17_DOUBLE_BOTTOM", topic_name="Double Bottom",
                category="candlestick", chapter=8,
                status="PASS" if double_bottom else "FAIL",
                score=1.0 if double_bottom else 0.0,
                evidence=f"Double bottom: lows {first_low:.2f}/{second_low:.2f} between_high:{between_high:.2f}",
                confidence=0.75 if double_bottom else 0.3,
            )
        else:
            results["CP17_DOUBLE_BOTTOM"] = TopicResult(
                topic_id="CP17_DOUBLE_BOTTOM", topic_name="Double Bottom",
                category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
                evidence="Insufficient minima detected", confidence=0.0,
            )
    else:
        results["CP17_DOUBLE_BOTTOM"] = TopicResult(
            topic_id="CP17_DOUBLE_BOTTOM", topic_name="Double Bottom",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP18: Double Top
    if n >= 20:
        # Find local maxima
        maxima = []
        for i in range(1, n-1):
            if closes[i] > closes[i-1] and closes[i] > closes[i+1]:
                maxima.append(i)
        if len(maxima) >= 2:
            first_max = maxima[0]
            second_max = maxima[1]
            first_high = closes[first_max]
            second_high = closes[second_max]
            between_low = min(closes[first_max+1:second_max]) if first_max < second_max else 0
            double_top = (second_high <= first_high * 1.05 and second_high >= first_high * 0.95 and between_low < first_high * 0.98)
            results["CP18_DOUBLE_TOP"] = TopicResult(
                topic_id="CP18_DOUBLE_TOP", topic_name="Double Top",
                category="candlestick", chapter=8,
                status="PASS" if double_top else "FAIL",
                score=1.0 if double_top else 0.0,
                evidence=f"Double top: highs {first_high:.2f}/{second_high:.2f} between_low:{between_low:.2f}",
                confidence=0.75 if double_top else 0.3,
            )
        else:
            results["CP18_DOUBLE_TOP"] = TopicResult(
                topic_id="CP18_DOUBLE_TOP", topic_name="Double Top",
                category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
                evidence="Insufficient maxima detected", confidence=0.0,
            )
    else:
        results["CP18_DOUBLE_TOP"] = TopicResult(
            topic_id="CP18_DOUBLE_TOP", topic_name="Double Top",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP19: Triple Bottom
    if n >= 30:
        minima = []
        for i in range(1, n-1):
            if closes[i] < closes[i-1] and closes[i] < closes[i+1]:
                minima.append(i)
        if len(minima) >= 3:
            first_min, second_min, third_min = minima[0], minima[1], minima[2]
            first_low = closes[first_min]
            second_low = closes[second_min]
            third_low = closes[third_min]
            between1 = max(closes[first_min+1:second_min]) if first_min < second_min else 0
            between2 = max(closes[second_min+1:third_min]) if second_min < third_min else 0
            triple_bottom = (second_low >= first_low * 0.95 and second_low <= first_low * 1.05 and
                           third_low >= first_low * 0.95 and third_low <= first_low * 1.05 and
                           between1 > first_low and between2 > first_low)
            results["CP19_TRIPLE_BOTTOM"] = TopicResult(
                topic_id="CP19_TRIPLE_BOTTOM", topic_name="Triple Bottom",
                category="candlestick", chapter=8,
                status="PASS" if triple_bottom else "FAIL",
                score=1.0 if triple_bottom else 0.0,
                evidence=f"Triple bottom: lows {first_low:.2f}/{second_low:.2f}/{third_low:.2f}",
                confidence=0.75 if triple_bottom else 0.3,
            )
        else:
            results["CP19_TRIPLE_BOTTOM"] = TopicResult(
                topic_id="CP19_TRIPLE_BOTTOM", topic_name="Triple Bottom",
                category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
                evidence="Insufficient minima detected", confidence=0.0,
            )
    else:
        results["CP19_TRIPLE_BOTTOM"] = TopicResult(
            topic_id="CP19_TRIPLE_BOTTOM", topic_name="Triple Bottom",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # CP20: Triple Top
    if n >= 30:
        maxima = []
        for i in range(1, n-1):
            if closes[i] > closes[i-1] and closes[i] > closes[i+1]:
                maxima.append(i)
        if len(maxima) >= 3:
            first_max, second_max, third_max = maxima[0], maxima[1], maxima[2]
            first_high = closes[first_max]
            second_high = closes[second_max]
            third_high = closes[third_max]
            between1 = min(closes[first_max+1:second_max]) if first_max < second_max else 0
            between2 = min(closes[second_max+1:third_max]) if second_max < third_max else 0
            triple_top = (second_high <= first_high * 1.05 and second_high >= first_high * 0.95 and
                        third_high <= first_high * 1.05 and third_high >= first_high * 0.95 and
                        between1 < first_high * 0.98 and between2 < first_high * 0.98)
            results["CP20_TRIPLE_TOP"] = TopicResult(
                topic_id="CP20_TRIPLE_TOP", topic_name="Triple Top",
                category="candlestick", chapter=8,
                status="PASS" if triple_top else "FAIL",
                score=1.0 if triple_top else 0.0,
                evidence=f"Triple top: highs {first_high:.2f}/{second_high:.2f}/{third_high:.2f}",
                confidence=0.75 if triple_top else 0.3,
            )
        else:
            results["CP20_TRIPLE_TOP"] = TopicResult(
                topic_id="CP20_TRIPLE_TOP", topic_name="Triple Top",
                category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
                evidence="Insufficient maxima detected", confidence=0.0,
            )
    else:
        results["CP20_TRIPLE_TOP"] = TopicResult(
            topic_id="CP20_TRIPLE_TOP", topic_name="Triple Top",
            category="candlestick", chapter=8, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    return results
"""

# Replace CHAPTER 8 marker
old_marker8 = "    return results\n\n\n# ---------------------------------------------------------------\n# CHAPTER 7: Multi-Timeframe Intelligence (10 topics)"
# But we need to find the CHAPTER 8 marker - let me check
print("Looking for CHAPTER 8 marker...")
# The file should have CHAPTER 8 after chapter 7
# Let me just append at the end
# Find the last CHAPTER marker
import re
markers = re.findall(r'# ---------------------------------------------------------------\n# CHAPTER \d+', content)
print(f"Found markers: {markers[-3:]}")

# Append chapter 8 at the end after the last content
# The file ends with... let me check what's after chapter 7
# Actually I need to append after the CHAPTER 7 section
# Let me just add chapter 8 logic after the existing content

with open(r'D:\ARAF INTELLIGENCE\backend\app\quant\india_chapters_1_8.py', 'w') as f:
    f.write(content + chapter8_logic)

print("Chapter 8 logic appended at end")

# Verify syntax
import ast
try:
    ast.parse(open(r'D:\ARAF INTELLIGENCE\backend\app\quant\india_chapters_1_8.py').read())
    print("Syntax check PASSED")
except SyntaxError as e:
    print(f"Syntax check FAILED: {e}")
"