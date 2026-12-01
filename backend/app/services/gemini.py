from __future__ import annotations

import logging
from collections.abc import Callable

import httpx

logger = logging.getLogger(__name__)

GEMINI_MODEL_PRIORITY = (
    "gemini-3-flash-preview",
    "gemini-flash-lite-latest",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-flash-latest",
    "gemini-2.5-flash",
)
GEMINI_REQUEST_TIMEOUT_SECONDS = 8.0
_GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def _extract_text(payload: object) -> str:
    if not isinstance(payload, dict):
        return ""
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
        return ""
    content = candidates[0].get("content")
    if not isinstance(content, dict):
        return ""
    parts = content.get("parts")
    if not isinstance(parts, list) or not parts or not isinstance(parts[0], dict):
        return ""
    text = parts[0].get("text")
    return text.strip() if isinstance(text, str) else ""


async def generate_content_async(
    api_key: str,
    prompt: str,
    *,
    validate: Callable[[str], bool] | None = None,
) -> str:
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
    payload = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    failures: list[str] = []
    async with httpx.AsyncClient(timeout=GEMINI_REQUEST_TIMEOUT_SECONDS) as client:
        for model in GEMINI_MODEL_PRIORITY:
            try:
                response = await client.post(
                    _GEMINI_ENDPOINT.format(model=model),
                    json=payload,
                    headers=headers,
                    timeout=GEMINI_REQUEST_TIMEOUT_SECONDS,
                )
                if response.status_code != 200:
                    failures.append(f"{model}:HTTP {response.status_code}")
                    continue
                text = _extract_text(response.json())
                if not text or (validate is not None and not validate(text)):
                    failures.append(f"{model}:empty or invalid response")
                    continue
                return text
            except (httpx.HTTPError, TimeoutError, ValueError, TypeError) as exc:
                failures.append(f"{model}:{type(exc).__name__}")
                logger.warning("Gemini request failed for %s: %s", model, type(exc).__name__)
    raise RuntimeError("All Gemini model attempts failed: " + ", ".join(failures))


def generate_content_sync(
    api_key: str,
    prompt: str,
    *,
    validate: Callable[[str], bool] | None = None,
) -> str:
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
    payload = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    failures: list[str] = []
    with httpx.Client(timeout=GEMINI_REQUEST_TIMEOUT_SECONDS) as client:
        for model in GEMINI_MODEL_PRIORITY:
            try:
                response = client.post(
                    _GEMINI_ENDPOINT.format(model=model),
                    json=payload,
                    headers=headers,
                    timeout=GEMINI_REQUEST_TIMEOUT_SECONDS,
                )
                if response.status_code != 200:
                    failures.append(f"{model}:HTTP {response.status_code}")
                    continue
                text = _extract_text(response.json())
                if not text or (validate is not None and not validate(text)):
                    failures.append(f"{model}:empty or invalid response")
                    continue
                return text
            except (httpx.HTTPError, TimeoutError, ValueError, TypeError) as exc:
                failures.append(f"{model}:{type(exc).__name__}")
                logger.warning("Gemini request failed for %s: %s", model, type(exc).__name__)
    raise RuntimeError("All Gemini model attempts failed: " + ", ".join(failures))
