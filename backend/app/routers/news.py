import asyncio
import logging

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from typing import Any, List, Optional
from pydantic import BaseModel, Field

from ..dependencies import current_subject
from ..services.gemini import GeminiAPIError, configured_gemini_api_keys

router = APIRouter(prefix="/news", tags=["news"])
logger = logging.getLogger(__name__)


class TranslateRequest(BaseModel):
    items: List[dict]
    target_langs: List[str] = Field(default=["bn", "hi", "gu", "mr", "ta"])
    fields: List[str] = Field(default=["title", "description", "summary"])


class TranslateResponse(BaseModel):
    success: bool
    items: List[dict]
    errors: List[dict] = Field(default_factory=list)


def _add_summaries_to_snapshot(snapshot: dict[str, Any], engine: Any) -> dict[str, Any]:
    """Add full summaries with market impact to each news item in the snapshot."""
    enriched_items = []
    for item in snapshot.get("items", [])[:50]:
        summary = str(item.get("summary") or "").strip()
        if not summary or summary.casefold() == str(item.get("title") or "").strip().casefold():
            summary = engine._generate_summary_with_impact(item)
        enriched_items.append({
            **item,
            "summary": summary,
        })
    snapshot["items"] = enriched_items
    return snapshot


@router.get("")
@router.get("/feed")
async def news_feed(
    request: Request,
    _subject: str = Depends(current_subject),
) -> dict:
    engine = request.app.state.news_engine
    snapshot = await engine.poll_due()
    snapshot = _add_summaries_to_snapshot(snapshot, engine)
    return {"success": True, **snapshot}


@router.get("/article")
async def news_article(
    request: Request,
    url: str = Query(min_length=1, max_length=2048),
    tl: str = Query(default="en", max_length=8),
    title: str = Query(default="", max_length=500),
    _subject: str = Depends(current_subject),
) -> dict:
    items = request.app.state.news_engine.snapshot().get("items", [])
    item = next(
        (
            entry for entry in items
            if isinstance(entry, dict) and (entry.get("link") or entry.get("url")) == url
        ),
        None,
    )
    if item is None:
        raise HTTPException(status_code=404, detail="Article is not in the local news feed")

    language = tl if tl in {"bn", "hi", "gu", "mr", "ta"} else ""
    article_title = str(
        (item.get(f"title_{language}") if language else None)
        or item.get("title")
        or title
    ).strip()
    translated_content = (
        item.get(f"fullText_{language}")
        or item.get(f"content_{language}")
        or item.get(f"summary_{language}")
        if language
        else None
    )
    content = str(
        translated_content
        or item.get("fullText")
        or item.get("content")
        or item.get("summary")
        or ""
    ).strip()
    if not article_title and not content:
        raise HTTPException(status_code=404, detail="Article content is unavailable")
    paragraphs = [part.strip() for part in content.splitlines() if part.strip()]
    if not paragraphs:
        paragraphs = [content or article_title]
    return {
        "success": True,
        "title": article_title,
        "paragraphs": paragraphs,
        "language": tl,
        "contentType": "cached_article" if item.get("fullText") or item.get("content") else "cached_summary",
    }


@router.post("/translate", response_model=TranslateResponse)
async def translate_news(
    payload: TranslateRequest,
    request: Request,
    _subject: str = Depends(current_subject),
) -> TranslateResponse:
    """Translate news items to target languages using Gemini Flash."""
    engine = request.app.state.news_engine
    if not configured_gemini_api_keys(engine.settings):
        return TranslateResponse(
            success=False,
            items=payload.items,
            errors=[{"status_code": 503, "message": "Gemini API key not configured"}],
        )
    
    semaphore = asyncio.Semaphore(3)
    errors = []
    translated_items = [dict(item) for item in payload.items]
    batch_size = 8

    async def translate_batch(
        lang: str,
        start: int,
        source_items: list[dict],
    ) -> tuple[str, int, list[dict[str, str]] | None]:
        fields = [
            {
                field: str(item.get(field) or "").strip()
                for field in payload.fields
                if str(item.get(field) or "").strip()
            }
            for item in source_items
        ]
        async with semaphore:
            try:
                translations = await engine._gemini_translate_batch_async(fields, lang)
            except GeminiAPIError as exc:
                error = {
                    "item_index": start,
                    "item_count": len(source_items),
                    "language": lang,
                    "status_code": exc.status_code,
                    "message": exc.message,
                    "model": exc.model,
                    "attempts": exc.attempts,
                }
                errors.append(error)
                logger.error("News batch translation failed: %s", error)
                return lang, start, None
        return lang, start, translations

    results = await asyncio.gather(*(
        translate_batch(lang, start, payload.items[start:start + batch_size])
        for lang in payload.target_langs
        for start in range(0, len(payload.items), batch_size)
    ))
    translated_count = 0
    for lang, start, translations in results:
        if translations is None:
            continue
        for offset, translation in enumerate(translations):
            item = translated_items[start + offset]
            for field, value in translation.items():
                if value:
                    item[f"{field}_{lang}"] = value
                    translated_count += 1
    return TranslateResponse(
        success=translated_count > 0,
        items=translated_items,
        errors=errors,
    )
