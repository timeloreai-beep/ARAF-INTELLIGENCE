from __future__ import annotations

import asyncio
import logging
import random
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx


class BrokerRateLimitBackoff:
    def __init__(
        self,
        broker: str,
        *,
        base_seconds: float = 1.0,
        max_seconds: float = 60.0,
    ) -> None:
        self.broker = broker
        self.base_seconds = base_seconds
        self.max_seconds = max_seconds
        self._attempt = 0
        self._retry_at = 0.0
        self._next_request_at = 0.0
        self._logger = logging.getLogger(__name__)

    async def wait_before_request(self) -> None:
        while True:
            now = time.monotonic()
            delay = max(self._retry_at, self._next_request_at) - now
            if delay <= 0:
                self._next_request_at = now + 0.1
                return
            await asyncio.sleep(delay)

    async def handle_response(self, response: httpx.Response, max_retries: int = 5) -> None:
        if response.status_code not in {429, 503}:
            if response.is_success and time.monotonic() >= self._retry_at:
                self._attempt = 0
                self._retry_at = 0.0
            return

        while self._attempt < max_retries:
            self._attempt += 1
            exponential = min(
                self.base_seconds * (2 ** (self._attempt - 1)),
                self.max_seconds,
            )
            delay = exponential + random.uniform(0.0, exponential * 0.2)
            retry_after = self._retry_after_seconds(response)
            if retry_after is not None:
                delay = max(delay, retry_after)
            self._retry_at = max(self._retry_at, time.monotonic() + delay)
            self._logger.warning(
                "%s returned HTTP %d; backing off for %.1fs (attempt %d)",
                self.broker,
                response.status_code,
                delay,
                self._attempt,
            )
            await self.wait_before_request()
            try:
                response.raise_for_status()
                return
            except httpx.HTTPStatusError:
                if response.status_code not in {429, 503}:
                    raise
                # Still rate-limited, continue loop for another backoff

        raise RuntimeError(f"{self.broker} API exceeded max retries ({max_retries}) after 429/503")

    @staticmethod
    def _retry_after_seconds(response: httpx.Response) -> float | None:
        value = response.headers.get("Retry-After")
        if not value:
            return None
        try:
            return max(0.0, float(value))
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(value)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError, OverflowError):
                return None
