from __future__ import annotations

import logging
from collections.abc import Callable
from typing import NoReturn

import httpx

logger = logging.getLogger(__name__)

GEMINI_MODEL_PRIORITY = (
    "gemini-flash-lite-latest",
    "gemini-3-flash-preview",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
)
GEMINI_REQUEST_TIMEOUT_SECONDS = 15.0
_GEMINI_ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class GeminiAPIError(RuntimeError):
    def __init__(
        self,
        status_code: int,
        message: str,
        model: str,
        attempts: list[dict[str, str | int]],
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.model = model
        self.attempts = attempts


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


def _google_error_message(response: httpx.Response, api_key: str) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    error = payload.get("error") if isinstance(payload, dict) else None
    message = error.get("message") if isinstance(error, dict) else None
    if not isinstance(message, str) or not message.strip():
        message = response.text.strip() or "Google returned an empty error response"
    if api_key:
        message = message.replace(api_key, "[REDACTED]")
    return message[:2000]


def _raise_failure(
    attempts: list[dict[str, str | int]],
    api_key: str,
) -> NoReturn:
    safe_attempts = [
        {
            **attempt,
            "message": str(attempt["message"]).replace(api_key, "[REDACTED]")
            if api_key
            else str(attempt["message"]),
        }
        for attempt in attempts
    ]
    if safe_attempts:
        last = safe_attempts[-1]
        status_summary = ", ".join(
            f"{attempt['model']}: {attempt['status_code']}"
            for attempt in safe_attempts
        )
        raise GeminiAPIError(
            status_code=int(last["status_code"]),
            message=(
                f"All Gemini models failed ({status_summary}). "
                f"Last error: {last['message']}"
            ),
            model=str(last["model"]),
            attempts=safe_attempts,
        )
    raise GeminiAPIError(
        status_code=502,
        message="Gemini request failed before receiving a Google response",
        model="unknown",
        attempts=[],
    )


async def generate_content_async(
    api_key: str,
    prompt: str,
    *,
    validate: Callable[[str], bool] | None = None,
) -> str:
    api_key = api_key.strip()
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
    payload = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    failures: list[dict[str, str | int]] = []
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
                    message = _google_error_message(response, api_key)
                    failures.append({
                        "model": model,
                        "status_code": response.status_code,
                        "message": message,
                    })
                    logger.warning(
                        "Gemini request failed model=%s status=%s message=%s",
                        model,
                        response.status_code,
                        message,
                    )
                    continue
                text = _extract_text(response.json())
                if not text or (validate is not None and not validate(text)):
                    failures.append({
                        "model": model,
                        "status_code": 502,
                        "message": "Google returned empty or invalid content",
                    })
                    continue
                return text
            except (httpx.HTTPError, TimeoutError, ValueError, TypeError) as exc:
                message = f"{type(exc).__name__}: {exc}".replace(api_key, "[REDACTED]")
                failures.append({"model": model, "status_code": 502, "message": message})
                logger.warning("Gemini request failed model=%s message=%s", model, message)
    _raise_failure(failures, api_key)


def generate_content_sync(
    api_key: str,
    prompt: str,
    *,
    validate: Callable[[str], bool] | None = None,
) -> str:
    api_key = api_key.strip()
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
    payload = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    failures: list[dict[str, str | int]] = []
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
                    message = _google_error_message(response, api_key)
                    failures.append({
                        "model": model,
                        "status_code": response.status_code,
                        "message": message,
                    })
                    logger.warning(
                        "Gemini request failed model=%s status=%s message=%s",
                        model,
                        response.status_code,
                        message,
                    )
                    continue
                text = _extract_text(response.json())
                if not text or (validate is not None and not validate(text)):
                    failures.append({
                        "model": model,
                        "status_code": 502,
                        "message": "Google returned empty or invalid content",
                    })
                    continue
                return text
            except (httpx.HTTPError, TimeoutError, ValueError, TypeError) as exc:
                message = f"{type(exc).__name__}: {exc}".replace(api_key, "[REDACTED]")
                failures.append({"model": model, "status_code": 502, "message": message})
                logger.warning("Gemini request failed model=%s message=%s", model, message)
    _raise_failure(failures, api_key)
