import asyncio
import json
import time

import httpx
import pytest
from unittest.mock import AsyncMock

from backend.app.brokers import coindcx
from backend.app.brokers.coindcx import CoinDCXAdapter, ConnectionState
from backend.app.brokers.rate_limit import BrokerRateLimitBackoff
from backend.app.config import Settings


def test_coindcx_positions_reads_all_pages(monkeypatch):
    settings = Settings(
        _env_file=None,
        coindcx_api_key="test-key",
        coindcx_api_secret="test-secret",
    )
    monkeypatch.setattr(coindcx, "get_settings", lambda: settings)
    requests = []

    def respond(request):
        requests.append(request)
        page = int(json.loads(request.content)["page"])
        if page == 1:
            return httpx.Response(200, json=[{"id": str(index)} for index in range(50)])
        return httpx.Response(200, json=[{"id": "position-51"}])

    adapter = CoinDCXAdapter(transport=httpx.MockTransport(respond))
    adapter._connection_state = ConnectionState.CONNECTED
    adapter.rate_limit_backoff.wait_before_request = AsyncMock()
    adapter.rate_limit_backoff.handle_response = AsyncMock()

    positions = asyncio.run(adapter.get_positions())

    assert len(positions) == 51
    assert [json.loads(request.content)["page"] for request in requests] == ["1", "2"]


def test_coindcx_positions_rejects_repeated_full_page(monkeypatch):
    settings = Settings(
        _env_file=None,
        coindcx_api_key="test-key",
        coindcx_api_secret="test-secret",
    )
    monkeypatch.setattr(coindcx, "get_settings", lambda: settings)
    page = [{"id": str(index)} for index in range(50)]
    adapter = CoinDCXAdapter(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=page))
    )
    adapter._connection_state = ConnectionState.CONNECTED
    adapter.rate_limit_backoff.wait_before_request = AsyncMock()
    adapter.rate_limit_backoff.handle_response = AsyncMock()

    with pytest.raises(RuntimeError, match="repeated a positions page"):
        asyncio.run(adapter.get_positions())


def test_rate_limit_response_applies_retry_after_and_raises_without_retry():
    backoff = BrokerRateLimitBackoff("CoinDCX")
    backoff.wait_before_request = AsyncMock()
    response = httpx.Response(
        429,
        headers={"Retry-After": "0"},
        request=httpx.Request("GET", "https://api.example.test"),
    )

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(backoff.handle_response(response))

    assert backoff._attempt == 1
    assert backoff._retry_at > time.monotonic()
    backoff.wait_before_request.assert_awaited_once()


def test_coindcx_order_is_not_blindly_retried_after_503(monkeypatch):
    settings = Settings(
        _env_file=None,
        coindcx_api_key="test-key",
        coindcx_api_secret="test-secret",
    )
    monkeypatch.setattr(coindcx, "get_settings", lambda: settings)
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(
            503,
            json={"message": "temporarily unavailable"},
            request=request,
        )

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr("backend.app.brokers.rate_limit.asyncio.sleep", no_wait)
    adapter = CoinDCXAdapter(transport=httpx.MockTransport(respond))
    adapter._connection_state = ConnectionState.CONNECTED
    adapter.rate_limit_backoff.wait_before_request = AsyncMock()

    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(adapter.place_order(
            side="BUY",
            symbol="BTCUSDT",
            quantity=0.01,
            client_order_id="unique-client-order-1",
        ))

    assert len(requests) == 1
    assert json.loads(requests[0].content)["order"]["client_order_id"] == "unique-client-order-1"
