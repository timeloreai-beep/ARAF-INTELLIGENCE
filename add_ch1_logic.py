#!/usr/bin/env python3
import sys
sys.path.insert(0, r'D:\ARAF INTELLIGENCE\backend')

with open('D:\\ARAF INTELLIGENCE\\backend\\app\\quant\\india_chapters_1_8.py', 'r') as f:
    content = f.read()

# Check if chapter1_logic def exists
if 'def chapter1_logic' not in content:
    # Add it after the CHAPTER1_TOPIC_IDS definition and before the CHAPTER 9 section
    psy_end = content.find('PSY30_ANCHORING_BIAS_PRICE_TARGET')
    psy_section_end = content.find('\n# CHAPTER', psy_end) if psy_end >= 0 else len(content)
    
    chapter1_logic_func = '''
def chapter1_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    highs = [float(c["high"]) for c in ohlcv_data if "high" in c]
    lows = [float(c["low"]) for c in ohlcv_data if "low" in c]
    n = len(closes)
    eps = 0.001
    
    # PSY01: Bullish Confidence
    if n >= 1:
        results["PSY01_BULLISH_CONFIDENCE"] = TopicResult(
            topic_id="PSY01_BULLISH_CONFIDENCE", topic_name="Bullish Confidence",
            category="psychology", chapter=1,
            status="PASS" if closes[-1] > opens[-1] else "FAIL",
            score=1.0 if closes[-1] > opens[-1] else -1.0,
            evidence=f"Price rose: {closes[-1]:.2f} > open: {opens[-1]:.2f}",
            confidence=0.8,
        )
    else:
        results["PSY01_BULLISH_CONFIDENCE"] = TopicResult(
            topic_id="PSY01_BULLISH_CONFIDENCE", topic_name="Bullish Confidence",
            category="psychology", chapter=1, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )
    
    # PSY28: Anchoring Bias Entry Price
    if n >= 3:
        anchor = closes[0]
        cur = closes[-1]
        bs = _safe_div(abs(cur - anchor), abs(anchor)) * 100
        results["PSY28_ANCHORING_BIAS_ENTRY_PRICE"] = TopicResult(
            topic_id="PSY28_ANCHORING_BIAS_ENTRY_PRICE", topic_name="Anchoring Bias Entry Price",
            category="psychology", chapter=1,
            status="PASS" if bs > 1.0 else "FAIL",
            score=round(min(bs, 10), 2),
            evidence=f"Anchor:{anchor:.2f} Cur:{cur:.2f} Bias:{bs:.2f}%",
            confidence=min(bs / 5, 1.0),
        )
    else:
        results["PSY28_ANCHORING_BIAS_ENTRY_PRICE"] = TopicResult(
            topic_id="PSY28_ANCHORING_BIAS_ENTRY_PRICE", topic_name="Anchoring Bias Entry Price",
            category="psychology", chapter=1, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )
    
    # PSY29: Anchoring Bias Previous High/Low
    if n >= 5:
        h5d = max(closes[:5])
        l5d = min(closes[:5])
        cur = closes[-1]
        b = (cur - l5d) / max(h5d - l5d, eps) * 100
        results["PSY29_ANCHORING_BIAS_PREVIOUS_HIGH_LOW"] = TopicResult(
            topic_id="PSY29_ANCHORING_BIAS_PREVIOUS_HIGH_LOW", topic_name="Anchoring Bias Previous High/Low",
            category="psychology", chapter=1,
            status="PASS" if b > 30 and b < 70 else "FAIL",
            score=round(abs(b - 50), 2),
            evidence=f"Pos in 5d range:{b:.1f}% from low",
            confidence=min(abs(b - 50) / 50, 1.0),
        )
    else:
        results["PSY29_ANCHORING_BIAS_PREVIOUS_HIGH_LOW"] = TopicResult(
            topic_id="PSY29_ANCHORING_BIAS_PREVIOUS_HIGH_LOW", topic_name="Anchoring Bias Previous High/Low",
            category="psychology", chapter=1, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )
    
    # PSY30: Anchoring Bias Price Target
    if n >= 3:
        ph = max(closes[:3])
        pl = min(closes[:3])
        target = (ph + pl) / 2
        cur = closes[-1]
        te = _safe_div(abs(cur - target), target) * 100
        results["PSY30_ANCHORING_BIAS_PRICE_TARGET"] = TopicResult(
            topic_id="PSY30_ANCHORING_BIAS_PRICE_TARGET", topic_name="Anchoring Bias Price Target",
            category="psychology", chapter=1,
            status="PASS" if te < 5.0 else "FAIL",
            score=round(max(0, 5 - te), 2),
            evidence=f"Target:{target:.2f} Cur:{cur:.2f} Err:{te:.2f}% Score:{max(0, 5 - te):.2f}",
            confidence=max(0, 1 - te / 10),
        )
    else:
        results["PSY30_ANCHORING_BIAS_PRICE_TARGET"] = TopicResult(
            topic_id="PSY30_ANCHORING_BIAS_PRICE_TARGET", topic_name="Anchoring Bias Price Target",
            category="psychology", chapter=1, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )
    
    return results
'''
    
    # Insert after CHAPTER1_TOPIC_IDS section
    insert_pos = psy_section_end
    new_content = content[:insert_pos] + chapter1_logic_func + content[insert_pos:]
    
    with open('D:\\ARAF INTELLIGENCE\\backend\\app\\quant\\india_chapters_1_8.py', 'w') as f:
        f.write(new_content)
    
    print('Added chapter1_logic function')
else:
    print('chapter1_logic def already exists')