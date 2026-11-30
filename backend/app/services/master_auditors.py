from __future__ import annotations

import math
from typing import Any

from ..quant.crypto_25_logic import (
    auto_crypto_evaluate,
    compute_aahil_confluence,
    manual_father_evaluate,
)
from ..quant.india_310_logic import (
    auto_indian_evaluate,
    compute_araf_confluence,
    manual_mother_evaluate,
)

REVERSAL_EXIT_CONFLUENCE = 95.0


def evaluate_market_masters(
    market: str,
    candles: list[dict[str, Any]],
) -> dict[str, Any]:
    if not candles:
        raise ValueError("Closed market candles are required for master evaluation")
    latest_close = float(candles[-1].get("close") or 0)
    if not math.isfinite(latest_close) or latest_close <= 0:
        raise ValueError("Latest closed candle has an invalid close")

    if market == "INDIA":
        araf = compute_araf_confluence(candles)
        auto_indian = auto_indian_evaluate(candles, ltp=latest_close)
        manual_mother = manual_mother_evaluate(candles)
        auditors = {
            "Araf": {
                "direction": araf["direction"],
                "confluence_pct": araf["confluence_pct"],
                "eligible": araf["confluence_pct"] >= 95 and araf["direction"] != "NEUTRAL",
            },
            "Auto Indian": {
                "direction": auto_indian["direction"],
                "confluence_pct": auto_indian["confluence_pct"],
                "eligible": auto_indian["auto_trade_eligible"],
            },
            "Manual Mother": {
                "direction": manual_mother["direction"],
                "confluence_pct": manual_mother["adjusted_score"],
                "eligible": (
                    manual_mother["manual_eligible"]
                    and manual_mother["direction"] in {"BUY", "SELL"}
                ),
                "human_confirmation_required": True,
            },
        }
        automated_auditors = ("Araf", "Auto Indian")
    elif market == "CRYPTO":
        aahil = compute_aahil_confluence(candles)
        auto_crypto = auto_crypto_evaluate(candles, ltp=latest_close)
        manual_father = manual_father_evaluate(candles)
        auditors = {
            "Aahil": {
                "direction": aahil["direction"],
                "confluence_pct": aahil["confluence_pct"],
                "eligible": aahil["confluence_pct"] >= 95 and aahil["direction"] != "NEUTRAL",
            },
            "Auto Crypto": {
                "direction": auto_crypto["direction"],
                "confluence_pct": auto_crypto["aahil_confluence"],
                "eligible": auto_crypto["auto_trade_eligible"],
            },
            "Manual Father": {
                "direction": manual_father["direction"],
                "confluence_pct": manual_father["adjusted_score"],
                "eligible": manual_father["father_eligible"],
                "human_confirmation_required": True,
            },
        }
        automated_auditors = ("Aahil", "Auto Crypto")
    else:
        raise ValueError("Master evaluation supports INDIA or CRYPTO")

    return {
        "market": market,
        "auditors": auditors,
        "automated_auditors": list(automated_auditors),
        "reversal_exit_confluence": REVERSAL_EXIT_CONFLUENCE,
    }


def reversal_exit_verdict(
    position_side: str,
    evaluation: dict[str, Any],
) -> dict[str, Any]:
    side = position_side.upper()
    if side not in {"BUY", "SELL"}:
        raise ValueError("Position side must be BUY or SELL")

    reverse_direction = "SELL" if side == "BUY" else "BUY"
    auditors = evaluation.get("auditors")
    if not isinstance(auditors, dict):
        raise ValueError("Master evaluation is missing auditor verdicts")

    triggered_by = [
        name
        for name in evaluation.get("automated_auditors", [])
        if isinstance(auditors.get(name), dict)
        and auditors[name].get("direction") == reverse_direction
        and float(auditors[name].get("confluence_pct") or 0)
        >= REVERSAL_EXIT_CONFLUENCE
    ]
    return {
        "verdict": "EXIT" if triggered_by else "HOLD",
        "reason": "MASTER_AUDITOR_REVERSAL" if triggered_by else None,
        "triggered_by": triggered_by,
    }
