from __future__ import annotations

import math
from typing import Any, Dict

from dataclasses import dataclass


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
# CHAPTER 9: Technical Intelligence (15 topics)
# ---------------------------------------------------------------

CHAPTER9_TOPIC_IDS = [
    "IND01_RSI", "IND02_MACD", "IND03_EMA", "IND04_SMA", "IND05_SUPER_TREND",
    "IND06_ADX", "IND07_STOCHASTIC", "IND08_CCI", "IND09_WILLIAMS_R", "IND10_PARABOLIC_SAR",
    "IND11_MOMENTUM", "IND12_DIVERGENCE", "IND13_HIDDEN_DIVERGENCE", "IND14_MA_CROSS",
    "IND15_INDICATOR_CONFLUENCE",
]


def _safe_div(num, den, eps=0.001):
    return num / max(den, eps)


def chapter9_logic(ohlcv_data: List[Dict[str, Any]]) -> Dict[str, TopicResult]:
    from backend.app.quant.indicators import rsi, macd, ema, bollinger_bands, supertrend  # type: ignore

    results: Dict[str, TopicResult] = {}
    closes = [float(c["close"]) for c in ohlcv_data if "close" in c]
    highs = [float(c["high"]) for c in ohlcv_data if "high" in c]
    lows = [float(c["low"]) for c in ohlcv_data if "low" in c]
    n = len(closes)
    eps = 0.001

    # IND01: RSI
    if n > 14:
        rsi_val = rsi(closes, 14)
        results["IND01_RSI"] = TopicResult(
            topic_id="IND01_RSI", topic_name="RSI",
            category="technical", chapter=9,
            status="PASS" if 30 <= (rsi_val or 50) <= 70 else "FAIL",
            score=round(rsi_val or 50, 2),
            evidence=f"RSI 14: {rsi_val:.2f}" if rsi_val is not None else "RSI unavailable",
            confidence=1.0 if rsi_val is not None else 0.0,
        )
    else:
        results["IND01_RSI"] = TopicResult(
            topic_id="IND01_RSI", topic_name="RSI",
            category="technical", chapter=9, status="UNAVAILABLE", score=50.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND02: MACD
    if n > 26:
        macd_result = macd(closes)
        mc = macd_result.get("macd")
        sg = macd_result.get("signal")
        hist = macd_result.get("histogram")
        results["IND02_MACD"] = TopicResult(
            topic_id="IND02_MACD", topic_name="MACD",
            category="technical", chapter=9,
            status="PASS" if mc is not None and hist is not None and hist > 0 else "FAIL",
            score=round(mc or 0, 4),
            evidence=f"MACD:{mc:.4f} Signal:{sg:.4f} Hist:{hist:.4f}" if mc is not None else "MACD unavailable",
            confidence=1.0 if mc is not None else 0.0,
        )
    else:
        results["IND02_MACD"] = TopicResult(
            topic_id="IND02_MACD", topic_name="MACD",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND03: EMA
    if n > 21:
        e9 = ema(closes, 9)[-1] if len(ema(closes, 9)) > 9 else None
        e21 = ema(closes, 21)[-1] if len(ema(closes, 21)) > 21 else None
        bull = e9 > e21 if e9 is not None and e21 is not None else False
        results["IND03_EMA"] = TopicResult(
            topic_id="IND03_EMA", topic_name="EMA",
            category="technical", chapter=9,
            status="PASS" if bull else "FAIL",
            score=round(_safe_div(e9 or 0, e21 or 1), 4),
            evidence=f"EMA9:{e9 or 0:.2f} EMA21:{e21 or 0:.2f} Bullish:{bull}",
            confidence=1.0 if (e9 is not None and e21 is not None) else 0.0,
        )
    else:
        results["IND03_EMA"] = TopicResult(
            topic_id="IND03_EMA", topic_name="EMA",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND04: SMA
    if n > 20:
        s20 = sum(closes[-20:]) / 20
        pv = (_safe_div(closes[-1] - s20, s20)) * 100
        results["IND04_SMA"] = TopicResult(
            topic_id="IND04_SMA", topic_name="SMA",
            category="technical", chapter=9,
            status="PASS" if pv > -2 and pv < 2 else "FAIL",
            score=round(pv, 2),
            evidence=f"Price vs SMA20:{pv:.2f}%",
            confidence=1.0,
        )
    else:
        results["IND04_SMA"] = TopicResult(
            topic_id="IND04_SMA", topic_name="SMA",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND05: Supertrend
    if n > 10:
        try:
            st = supertrend(ohlcv_data, period=10, multiplier=3.0)
            sd = st.get("direction", "UNKNOWN")
            results["IND05_SUPER_TREND"] = TopicResult(
                topic_id="IND05_SUPER_TREND", topic_name="Supertrend",
                category="technical", chapter=9,
                status="PASS" if sd == "BUY" else "FAIL",
                score=1.0 if sd == "BUY" else -1.0,
                evidence=f"Supertrend:{sd}",
                confidence=0.8 if sd != "UNKNOWN" else 0.3,
            )
        except Exception:
            results["IND05_SUPER_TREND"] = TopicResult(
                topic_id="IND05_SUPER_TREND", topic_name="Supertrend",
                category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
                evidence="Supertrend calculation error", confidence=0.0,
            )
    else:
        results["IND05_SUPER_TREND"] = TopicResult(
            topic_id="IND05_SUPER_TREND", topic_name="Supertrend",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND06: ADX (approximation)
    if n > 14:
        pdm = max(highs[-1] - highs[-2], 0) if n >= 2 else 0
        mdm = max(lows[-2] - lows[-1], 0) if n >= 2 else 0
        tr = max(highs[-1] - lows[-1], abs(highs[-1] - closes[-2]), abs(lows[-1] - closes[-2]))
        adx_val = min(100, _safe_div(abs(pdm - mdm), max(pdm + mdm, eps)) * 100)
        results["IND06_ADX"] = TopicResult(
            topic_id="IND06_ADX", topic_name="ADX",
            category="technical", chapter=9,
            status="PASS" if adx_val > 25 else "FAIL",
            score=round(adx_val, 2),
            evidence=f"ADX approx:{adx_val:.2f} (trend strength)",
            confidence=min(adx_val / 50, 1.0),
        )
    else:
        results["IND06_ADX"] = TopicResult(
            topic_id="IND06_ADX", topic_name="ADX",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND07: Stochastic
    if n >= 14:
        ll = min(lows[-14:])
        hh = max(highs[-14:])
        k = _safe_div(closes[-1] - ll, hh - ll) * 100
        results["IND07_STOCHASTIC"] = TopicResult(
            topic_id="IND07_STOCHASTIC", topic_name="Stochastic",
            category="technical", chapter=9,
            status="PASS" if k > 20 and k < 80 else "FAIL",
            score=round(k, 2),
            evidence=f"Fast K:{k:.2f}",
            confidence=0.8,
        )
    else:
        results["IND07_STOCHASTIC"] = TopicResult(
            topic_id="IND07_STOCHASTIC", topic_name="Stochastic",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND08: CCI
    if n >= 20:
        tp = [(highs[i] + lows[i] + closes[i]) / 3 for i in range(n)]
        sma_tp = sum(tp) / n
        md = sum(abs(t - sma_tp) for t in tp) / n
        cci = _safe_div(tp[-1] - sma_tp, 0.015 * md) if md > 0 else 0
        results["IND08_CCI"] = TopicResult(
            topic_id="IND08_CCI", topic_name="CCI",
            category="technical", chapter=9,
            status="PASS" if abs(cci) < 100 else "FAIL",
            score=round(cci, 2),
            evidence=f"CCI:{cci:.2f}",
            confidence=0.7,
        )
    else:
        results["IND08_CCI"] = TopicResult(
            topic_id="IND08_CCI", topic_name="CCI",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND09: Williams %R
    if n >= 14:
        hh = max(highs[-14:])
        ll = min(lows[-14:])
        wr = -(_safe_div(hh - closes[-1], hh - ll)) * 100
        results["IND09_WILLIAMS_R"] = TopicResult(
            topic_id="IND09_WILLIAMS_R", topic_name="Williams %R",
            category="technical", chapter=9,
            status="PASS" if wr < -20 else "FAIL",
            score=round(wr, 2),
            evidence=f"Williams %R:{wr:.2f}",
            confidence=0.8,
        )
    else:
        results["IND09_WILLIAMS_R"] = TopicResult(
            topic_id="IND09_WILLIAMS_R", topic_name="Williams %R",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND10: Parabolic SAR (approximation)
    if n >= 5:
        ep = max(closes[:3])
        sar = closes[-1] - (ep - closes[-1]) * 0.2
        sd = "BUY" if sar < closes[-1] else "SELL"
        results["IND10_PARABOLIC_SAR"] = TopicResult(
            topic_id="IND10_PARABOLIC_SAR", topic_name="Parabolic SAR",
            category="technical", chapter=9,
            status="PASS" if sd == "BUY" else "FAIL",
            score=1.0 if sd == "BUY" else -1.0,
            evidence=f"SAR approx:{sar:.2f} Dir:{sd}",
            confidence=0.6,
        )
    else:
        results["IND10_PARABOLIC_SAR"] = TopicResult(
            topic_id="IND10_PARABOLIC_SAR", topic_name="Parabolic SAR",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND11: Momentum
    if n >= 2:
        lookback = max(1, n // 2)
        mom = _safe_div(closes[-1] - closes[-lookback - 1], abs(closes[-lookback - 1])) * 100
        results["IND11_MOMENTUM"] = TopicResult(
            topic_id="IND11_MOMENTUM", topic_name="Momentum Indicator",
            category="technical", chapter=9,
            status="PASS" if abs(mom) > 1.0 else "FAIL",
            score=round(mom, 2),
            evidence=f"Momentum over {lookback} bars:{mom:.2f}%",
            confidence=min(abs(mom) / 5, 1.0),
        )
    else:
        results["IND11_MOMENTUM"] = TopicResult(
            topic_id="IND11_MOMENTUM", topic_name="Momentum Indicator",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND12: Divergence
    if n >= 15:
        rsi_val = rsi(closes, 14)
        pc = _safe_div(closes[-1] - closes[-15], abs(closes[-15])) * 100
        div = (rsi_val > 50 and pc < 0) or (rsi_val < 50 and pc > 0) if rsi_val is not None else False
        results["IND12_DIVERGENCE"] = TopicResult(
            topic_id="IND12_DIVERGENCE", topic_name="Divergence",
            category="technical", chapter=9,
            status="PASS" if div else "FAIL",
            score=2.0 if div else -1.0,
            evidence=f"RSI:{rsi_val:.1f} Price:{pc:.2f}% Div:{div}",
            confidence=0.8 if rsi_val is not None else 0.3,
        )
    else:
        results["IND12_DIVERGENCE"] = TopicResult(
            topic_id="IND12_DIVERGENCE", topic_name="Divergence",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND13: Hidden Divergence
    if n >= 15:
        rsi_val = rsi(closes, 14)
        pc = _safe_div(closes[-1] - closes[-15], abs(closes[-15])) * 100
        hb = pc < -1 and rsi_val > 30 if rsi_val is not None else False
        hb2 = pc > 1 and rsi_val < 70 if rsi_val is not None else False
        hidden = hb or hb2
        results["IND13_HIDDEN_DIVERGENCE"] = TopicResult(
            topic_id="IND13_HIDDEN_DIVERGENCE", topic_name="Hidden Divergence",
            category="technical", chapter=9,
            status="PASS" if hidden else "FAIL",
            score=2.0 if hidden else -1.0,
            evidence=f"Hidden Bull:{hb} Bear:{hb2}",
            confidence=0.8 if rsi_val is not None else 0.3,
        )
    else:
        results["IND13_HIDDEN_DIVERGENCE"] = TopicResult(
            topic_id="IND13_HIDDEN_DIVERGENCE", topic_name="Hidden Divergence",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND14: Moving Average Cross
    if n > 30:
        s9 = sum(closes[-9:]) / 9 if n >= 9 else sum(closes) / n
        s21 = sum(closes[-21:]) / 21 if n >= 21 else sum(closes) / n
        cross = s9 > s21
        results["IND14_MA_CROSS"] = TopicResult(
            topic_id="IND14_MA_CROSS", topic_name="Moving Average Cross",
            category="technical", chapter=9,
            status="PASS" if cross else "FAIL",
            score=1.0 if cross else -1.0,
            evidence=f"SMA9:{s9:.2f} SMA21:{s21:.2f} Cross:{cross}",
            confidence=0.8,
        )
    else:
        results["IND14_MA_CROSS"] = TopicResult(
            topic_id="IND14_MA_CROSS", topic_name="Moving Average Cross",
            category="technical", chapter=9, status="UNAVAILABLE", score=0.0,
            evidence="Insufficient data", confidence=0.0,
        )

    # IND15: Indicator Confluence
    pass_count = 0
    total_count = 0
    if n > 14:
        total_count += 1
        r = rsi(closes, 14)
        if r is not None and 30 <= r <= 70:
            pass_count += 1
    if n > 26:
        total_count += 1
        m = macd(closes)
        if m and m.get("macd") is not None:
            if m["macd"] > m["signal"]:
                pass_count += 1
    if n > 20:
        total_count += 1
        s20 = sum(closes[-20:]) / 20
        if closes[-1] > s20:
            pass_count += 1
    pct = pass_count / max(total_count, 1) * 100
    results["IND15_INDICATOR_CONFLUENCE"] = TopicResult(
        topic_id="IND15_INDICATOR_CONFLUENCE", topic_name="Indicator Confluence",
        category="technical", chapter=9,
        status="PASS" if pct > 60 else "FAIL",
        score=round(pct, 2),
        evidence=f"Confluence:{pass_count}/{total_count} ({pct:.1f}%)",
        confidence=min(pct / 100, 1.0),
    )

    return results