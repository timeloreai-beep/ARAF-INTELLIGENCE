from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from typing import Any, List, Optional
from pydantic import BaseModel, Field

from ..dependencies import current_subject

router = APIRouter(prefix="/news", tags=["news"])


class TranslateRequest(BaseModel):
    items: List[dict]
    target_langs: List[str] = Field(default=["bn", "hi", "gu", "mr", "ta"])
    fields: List[str] = Field(default=["title", "description", "summary"])


class TranslateResponse(BaseModel):
    success: bool
    items: List[dict]


def _add_summaries_to_snapshot(snapshot: dict[str, Any], engine: Any) -> dict[str, Any]:
    """Add full summaries with market impact to each news item in the snapshot."""
    enriched_items = []
    for item in snapshot.get("items", [])[:50]:
        summary = item.get("summary") or engine._generate_summary_with_impact(item)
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
        (entry for entry in items if isinstance(entry, dict) and entry.get("link") == url),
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
    if not engine.settings.gemini_api_key:
        return TranslateResponse(success=False, items=payload.items)
    
    translated_items = []
    translated_count = 0
    for item in payload.items:
        translated_item = dict(item)
        for lang in payload.target_langs:
            for field in payload.fields:
                text = item.get(field, "")
                if not text:
                    continue
                try:
                    translated = await engine._gemini_translate_async(text, lang)
                    if translated and translated != text:
                        translated_item[f"{field}_{lang}"] = translated
                        translated_count += 1
                except Exception:
                    continue
        translated_items.append(translated_item)
    
    return TranslateResponse(success=translated_count > 0, items=translated_items)
