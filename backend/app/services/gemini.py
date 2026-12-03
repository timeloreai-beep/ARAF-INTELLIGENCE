from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from threading import Lock
from typing import Any, NoReturn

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
_KEY_ROTATION_LOCK = Lock()
_key_rotation_index = 0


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


def configured_gemini_api_keys(
    settings: object,
    user_api_keys: str | Iterable[str] | None = None,
) -> list[str]:
    if isinstance(settings, dict):
        get_value = settings.get
    else:
        get_value = lambda name, default: getattr(settings, name, default)
    configured = [
        get_value("gemini_api_key", ""),
        get_value("gemini_api_keys", ""),
        user_api_keys or "",
    ]
    keys: list[str] = []
    seen: set[str] = set()
    for value in configured:
        if isinstance(value, str):
            values = (value,)
        elif isinstance(value, Iterable):
            values = value
        else:
            continue
        for item in values:
            if not isinstance(item, str):
                continue
            for candidate in item.replace(";", ",").split(","):
                key = candidate.strip()
                if key and key not in seen:
                    keys.append(key)
                    seen.add(key)
    return keys


def _redact_keys(message: str, api_keys: Iterable[str]) -> str:
    for api_key in api_keys:
        if api_key:
            message = message.replace(api_key, "[REDACTED]")
    return message


def _google_error_message(response: httpx.Response, api_keys: list[str]) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    error = payload.get("error") if isinstance(payload, dict) else None
    message = error.get("message") if isinstance(error, dict) else None
    if not isinstance(message, str) or not message.strip():
        message = response.text.strip() or "Google returned an empty error response"
    message = _redact_keys(message, api_keys)
    return message[:2000]


def _raise_failure(
    attempts: list[dict[str, str | int]],
    api_keys: list[str],
) -> NoReturn:
    safe_attempts = [
        {
            **attempt,
            "message": _redact_keys(str(attempt["message"]), api_keys),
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
    api_keys: Iterable[str] | None = None,
    validate: Callable[[str], bool] | None = None,
    client: httpx.AsyncClient | None = None,
    semaphore: Any = None,
) -> str:
    keys = configured_gemini_api_keys(
        {"gemini_api_key": api_key},
        api_keys,
    )
    if not keys:
        _raise_failure([], [])
    global _key_rotation_index
    with _KEY_ROTATION_LOCK:
        start = _key_rotation_index % len(keys)
        _key_rotation_index += 1
    keys = keys[start:] + keys[:start]
    payload = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    failures: list[dict[str, str | int]] = []

    async def generate(active_client: httpx.AsyncClient) -> str:
        for model in GEMINI_MODEL_PRIORITY:
            for key_index, active_key in enumerate(keys):
                headers = {
                    "Content-Type": "application/json",
                    "x-goog-api-key": active_key,
                }
                try:
                    if semaphore is None:
                        response = await active_client.post(
                            _GEMINI_ENDPOINT.format(model=model),
                            json=payload,
                            headers=headers,
                            timeout=GEMINI_REQUEST_TIMEOUT_SECONDS,
                        )
                    else:
                        async with semaphore:
                            response = await active_client.post(
                                _GEMINI_ENDPOINT.format(model=model),
                                json=payload,
                                headers=headers,
                                timeout=GEMINI_REQUEST_TIMEOUT_SECONDS,
                            )
                    if response.status_code != 200:
                        message = _google_error_message(response, keys)
                        failures.append({
                            "model": model,
                            "key_index": key_index,
                            "status_code": response.status_code,
                            "message": message,
                        })
                        logger.warning(
                            "Gemini request failed model=%s key_index=%s status=%s message=%s",
                            model,
                            key_index,
                            response.status_code,
                            message,
                        )
                        continue
                    text = _extract_text(response.json())
                    if not text or (validate is not None and not validate(text)):
                        failures.append({
                            "model": model,
                            "key_index": key_index,
                            "status_code": 502,
                            "message": "Google returned empty or invalid content",
                        })
                        continue
                    return text
                except (httpx.HTTPError, TimeoutError, ValueError, TypeError) as exc:
                    message = _redact_keys(f"{type(exc).__name__}: {exc}", keys)
                    failures.append({
                        "model": model,
                        "key_index": key_index,
                        "status_code": 502,
                        "message": message,
                    })
                    logger.warning(
                        "Gemini request failed model=%s key_index=%s message=%s",
                        model,
                        key_index,
                        message,
                    )
        _raise_failure(failures, keys)

    if client is not None:
        return await generate(client)
    async with httpx.AsyncClient(timeout=GEMINI_REQUEST_TIMEOUT_SECONDS) as active_client:
        return await generate(active_client)
