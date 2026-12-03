import logging
from typing import Any

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..config import get_settings
from ..services.gemini import (
    GeminiAPIError,
    configured_gemini_api_keys,
    generate_content_async,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai_guardian", tags=["ai_guardian"])


def _build_guardian_prompt(query: str, context: dict[str, Any], history: list[dict]) -> str:
    """Build a dynamic prompt for the AI Guardian using live market context and conversation history."""
    asset_name = context.get("asset", "the asset")
    ltp = context.get("ltp", "N/A")
    regime = context.get("regime", "UNKNOWN")
    two_way = context.get("twoWaySignal", "NO TRADE")
    ema9 = context.get("ema9", "UNAVAILABLE")
    ema21 = context.get("ema21", "UNAVAILABLE")
    rsi14 = context.get("rsi14", "UNAVAILABLE")
    atr = context.get("atr", "UNAVAILABLE")
    realized_vol = context.get("realizedVol", "UNAVAILABLE")
    vwap = context.get("vwap", "UNAVAILABLE")
    corr_btc = context.get("corrBtc", "UNAVAILABLE")
    s1 = context.get("s1", "N/A")
    r1 = context.get("r1", "N/A")
    vix = context.get("vix", "UNAVAILABLE")
    latest_catalysts = context.get("latestCatalysts", "No recent catalysts")

    dir_signal = two_way.split()[0] if two_way else "WAIT"
    rr_ratio = two_way.split()[-1] if len(two_way.split()) > 1 else "--"

    # Build conversation history block
    history_block = ""
    if history:
        history_lines = ["RECENT CONVERSATION HISTORY:"]
        for msg in history[-4:]:
            role = "User" if msg.get("role") == "user" else "Guardian"
            content = msg.get("content", "")[:200]
            history_lines.append(f"{role}: {content}")
        history_block = "\n".join(history_lines) + "\n\n"

    context_block = f"""
LIVE MARKET CONTEXT:
- Asset: {asset_name}
- LTP: {ltp}
- Current Regime: {regime}
- Two-Way Signal: {two_way} (Direction: {dir_signal}, R:R: {rr_ratio})
- EMA 9: {ema9} | EMA 21: {ema21}
- RSI 14: {rsi14}
- ATR: {atr}
- Realized Volatility: {realized_vol}
- VWAP: {vwap}
- Correlation with BTC: {corr_btc}
- Support (S1): {s1} | Resistance (R1): {r1}
- India VIX: {vix}
- Latest Catalysts: {latest_catalysts}

{history_block}USER QUERY: {query}

INSTRUCTION:
You are ARAF INTELLIGENCE Guardian, a knowledgeable trading assistant. Answer the user's question based on the live market context above and conversation history.

CRITICAL RULES:
1. Generate a FRESH, UNIQUE response for THIS specific query - NEVER repeat generic templates or canned phrases.
2. If Bengali requested (langName contains "bn"), respond in 100% fluent, natural Bengali (পাকা ও শুদ্ধ বাংলা) - ZERO English words.
3. Reference SPECIFIC numbers from context (LTP, RSI, regime, S1/R1, catalysts) - don't say "current levels" or vague terms.
4. If context is insufficient, say exactly: "আমার কাছে এখনো পর্যাপ্ত লাইভ ডেটা নেই।" / "Insufficient live data to answer precisely."
5. Be concise, actionable, trader-focused. No disclaimers, no "as an AI" phrases, no generic advice.
6. If user asks follow-up, reference previous answer naturally using conversation history.
"""

    return context_block


async def _call_gemini_with_bengali(
    settings,
    prompt: str,
    lang_name: str,
    *,
    client: httpx.AsyncClient | None = None,
    semaphore: Any = None,
    user_api_keys: str | None = None,
) -> str:
    """Call Gemini using the configured model fallback order."""
    validate = None
    if lang_name and "bn" in str(lang_name).lower():
        validate = lambda reply: (
            sum(1 for char in reply if "\u0980" <= char <= "\u09FF")
            / max(len(reply), 1)
        ) >= 0.5
    api_keys = configured_gemini_api_keys(settings, user_api_keys)
    return await generate_content_async(
        api_keys[0] if api_keys else "",
        prompt,
        api_keys=api_keys,
        validate=validate,
        client=client,
        semaphore=semaphore,
    )


@router.post("", response_model=dict)
async def ai_guardian_endpoint(request: Request) -> JSONResponse:
    """AI Guardian endpoint - directly wired to Gemini Flash API with live context."""
    settings = get_settings()
    body = await request.json()

    query = body.get("query", "")
    lang_name = body.get("langName", "English")
    context = body.get("context", {})
    history = body.get("history", [])

    if not query:
        return JSONResponse(status_code=400, content={"success": False, "reply": "No query provided"})

    user_api_keys = request.headers.get("x-gemini-api-key")
    if not configured_gemini_api_keys(settings, user_api_keys):
        return JSONResponse(
            status_code=503,
            content={"success": False, "reply": "Gemini API key not configured"},
        )

    # Build the prompt with live market context and history
    prompt = _build_guardian_prompt(query, context, history)

    try:
        reply = await _call_gemini_with_bengali(
            settings,
            prompt,
            lang_name,
            client=getattr(request.app.state, "http_client", None),
            semaphore=getattr(request.app.state, "external_request_semaphore", None),
            user_api_keys=user_api_keys,
        )

        return JSONResponse(content={"success": True, "reply": reply})

    except GeminiAPIError as exc:
        logger.error(
            "AI Guardian Gemini request failed status=%s model=%s message=%s attempts=%s",
            exc.status_code,
            exc.model,
            exc.message,
            exc.attempts,
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "success": False,
                "detail": exc.message,
                "model": exc.model,
                "attempts": exc.attempts,
            },
        )
    except (httpx.HTTPError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        logger.exception("AI Guardian Gemini request failed: %s", exc)
        return JSONResponse(
            status_code=502,
            content={"success": False, "detail": str(exc)},
        )