import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.brokers.base import BrokerQuote
from backend.app.config import Settings
from backend.app.dependencies import current_subject, get_risk_guardian
from backend.app.routers import brokers, orders
from backend.app.services.risk import RiskGuardian


class _DisabledRedis:
    enabled = False


class _DisabledDatabase:
    enabled = False


class _DisabledMongo:
    enabled = False


def _client(authenticated: bool = True) -> TestClient:
    app = FastAPI()
    app.include_router(brokers.router)
    app.state.redis = _DisabledRedis()
    app.state.database = _DisabledDatabase()
    app.state.mongo = _DisabledMongo()
    if authenticated:
        app.dependency_overrides[current_subject] = lambda: "test-user"
    return TestClient(app)


def test_shoonya_quote_endpoint_is_authenticated_and_read_only(monkeypatch):
    async def quote(self, symbol: str, exchange: str):
        return BrokerQuote(symbol, exchange, 100.5, 101, 99, 500, "SHOONYA")

    async def forbidden_order(*args, **kwargs):
        raise AssertionError("quote endpoint must never execute orders")

    monkeypatch.setattr(brokers.ShoonyaAdapter, "get_quote", quote)
    monkeypatch.setattr(brokers.ShoonyaAdapter, "place_order", forbidden_order)

    with _client() as client:
        response = client.post(
            "/brokers/test/shoonya/quote",
            json={"symbol": "2885", "exchange": "NSE"},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["read_only"] is True
    assert data["quote"]["price"] == 100.5
    assert data["persistence"]["postgres"] == "not_configured"


def test_coindcx_quote_endpoint_is_authenticated_and_read_only(monkeypatch):
    async def quote(self, symbol: str, exchange: str = "COINDCX"):
        return BrokerQuote("B-BTC_USDT", "COINDCX", 65000, 65000, 65000, source="COINDCX")

    async def adapter(_request, _subject):
        return SimpleNamespace(get_quote=lambda symbol: quote(None, symbol))

    monkeypatch.setattr(brokers, "_coindcx_adapter", adapter)

    with _client() as client:
        response = client.post(
            "/brokers/test/coindcx/quote",
            json={"symbol": "BTCUSDT"},
        )

    assert response.status_code == 200
    assert response.json()["read_only"] is True
    assert response.json()["quote"]["symbol"] == "B-BTC_USDT"


def test_coindcx_positions_are_read_only_and_normalized(monkeypatch):
    async def positions(self):
        return [
            {
                "pair": "BTCUSDT",
                "active_pos": "-0.25",
                "avg_price": "64000",
                "unrealized_pnl": "125",
            }
        ]

    async def adapter(_request, _subject):
        return SimpleNamespace(get_positions=lambda: positions(None))

    monkeypatch.setattr(brokers, "_coindcx_adapter", adapter)

    with _client() as client:
        response = client.get("/brokers/test/coindcx/positions")

    assert response.status_code == 200
    data = response.json()
    assert data["read_only"] is True
    assert data["positions"][0]["side"] == "SHORT"
    assert data["positions"][0]["quantity"] == 0.25
    assert data["positions"][0]["exchange"] == "COINDCX"


def test_coindcx_login_persists_the_position_snapshot(monkeypatch):
    rows = [{"pair": "B-BTC_USDT", "active_pos": "0.25"}]

    async def approved(*_args):
        return None

    async def login(self):
        return {
            "linked": True,
            "positions_count": len(rows),
            "positions": rows,
        }

    async def persist(_request, _subject, broker, positions):
        assert broker == "COINDCX"
        assert positions == rows
        return {"postgres": {"health": "healthy"}}

    async def adapter(_request, _subject):
        return SimpleNamespace(login=lambda: login(None))

    monkeypatch.setattr(brokers, "_require_approved_broker_user", approved)
    monkeypatch.setattr(brokers, "_coindcx_adapter", adapter)
    monkeypatch.setattr(brokers, "_persist_positions", persist)

    with _client() as client:
        response = client.post("/brokers/coindcx/login")

    assert response.status_code == 200
    data = response.json()
    assert data["positionsSynced"] is True
    assert data["positions"][0]["side"] == "LONG"
    assert data["positions"][0]["quantity"] == 0.25


def test_coindcx_login_fails_when_position_snapshot_is_not_synced(monkeypatch):
    async def approved(*_args):
        return None

    async def login(self):
        return {"linked": True, "positions_count": 0, "positions": []}

    async def persist(*_args):
        return {"postgres": {"health": "offline"}}

    async def adapter(_request, _subject):
        return SimpleNamespace(login=lambda: login(None))

    monkeypatch.setattr(brokers, "_require_approved_broker_user", approved)
    monkeypatch.setattr(brokers, "_coindcx_adapter", adapter)
    monkeypatch.setattr(brokers, "_persist_positions", persist)

    with _client() as client:
        response = client.post("/brokers/coindcx/login")

    assert response.status_code == 503
    assert "not fully synchronized" in response.json()["detail"]["message"]


def test_failed_coindcx_position_snapshot_does_not_persist_stale_state(monkeypatch):
    async def fail_snapshot():
        raise RuntimeError("CoinDCX snapshot unavailable")

    async def adapter(_request, _subject):
        return SimpleNamespace(get_positions=fail_snapshot)

    persist = AsyncMock()
    monkeypatch.setattr(brokers, "_coindcx_adapter", adapter)
    monkeypatch.setattr(brokers, "_persist_positions", persist)

    with _client() as client:
        response = client.get("/brokers/test/coindcx/positions")

    assert response.status_code == 503
    persist.assert_not_awaited()


def test_vault_credentials_are_used_and_auto_reconnect_syncs_positions(monkeypatch):
    rows = [{"pair": "B-BTC_USDT", "active_pos": "0.25"}]

    class Database:
        enabled = True

        async def get_broker_vault(self, _subject, _broker):
            return SimpleNamespace(encrypted_payload="encrypted")

    app = SimpleNamespace(
        state=SimpleNamespace(database=Database(), coindcx_adapters={})
    )
    request = SimpleNamespace(app=app)
    monkeypatch.setattr(
        brokers,
        "decrypt_broker_session",
        lambda _value: "{'coindcxKey': 'vault-key', 'coindcxSecret': 'vault-secret'}",
    )
    persist = AsyncMock(return_value={"postgres": {"health": "healthy"}})
    monkeypatch.setattr(brokers, "_persist_positions", persist)

    adapter = asyncio.run(brokers._coindcx_adapter(request, "user-1"))
    adapter._test_connectivity = AsyncMock(return_value=True)
    adapter._authenticated_request = AsyncMock(return_value=True)
    adapter.get_positions = AsyncMock(return_value=rows)

    assert adapter.api_key == "vault-key"
    assert adapter.api_secret == "vault-secret"
    assert asyncio.run(adapter.smart_reconnect()) is True
    persist.assert_awaited_once()
    assert persist.await_args.args[1:] == ("user-1", "COINDCX", rows)
    assert adapter.connection_state.name == "CONNECTED"


def test_coindcx_adapter_rotation_stops_the_previous_watchdog(monkeypatch):
    class Database:
        enabled = True

        async def get_broker_vault(self, _subject, _broker):
            return SimpleNamespace(encrypted_payload="encrypted")

    old_adapter = brokers.CoinDCXAdapter(api_key="old-key", api_secret="old-secret")
    old_adapter.stop_watchdog = AsyncMock()
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                database=Database(),
                coindcx_adapters={"user-1": old_adapter},
            )
        )
    )
    monkeypatch.setattr(
        brokers,
        "decrypt_broker_session",
        lambda _value: "{'coindcxKey': 'new-key', 'coindcxSecret': 'new-secret'}",
    )

    adapter = asyncio.run(brokers._coindcx_adapter(request, "user-1"))

    old_adapter.stop_watchdog.assert_awaited_once()
    assert adapter is not old_adapter
    assert adapter.api_key == "new-key"


def test_coindcx_vault_unlink_stops_and_removes_cached_adapter(monkeypatch):
    class Database:
        enabled = True

        async def delete_broker_vault(self, _subject, _broker):
            return SimpleNamespace(primary_applied=True, backup_applied=True)

    adapter = SimpleNamespace(stop_watchdog=AsyncMock())
    request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                database=Database(),
                coindcx_adapters={"user-1": adapter},
            )
        )
    )
    monkeypatch.setattr(brokers, "_require_approved_broker_user", AsyncMock())

    response = asyncio.run(
        brokers.delete_broker_vault(request, subject="user-1", broker="COINDCX")
    )

    assert response["success"] is True
    adapter.stop_watchdog.assert_awaited_once()
    assert request.app.state.coindcx_adapters == {}


def test_coindcx_reconnect_remains_disconnected_when_position_sync_fails():
    async def fail_sync(_adapter):
        raise RuntimeError("position snapshot persistence failed")

    adapter = brokers.CoinDCXAdapter(
        api_key="key",
        api_secret="secret",
        on_reconnect=fail_sync,
    )
    adapter._test_connectivity = AsyncMock(return_value=True)
    adapter._authenticated_request = AsyncMock(return_value=True)

    try:
        asyncio.run(adapter.smart_reconnect())
    except RuntimeError as exc:
        assert "position snapshot persistence failed" in str(exc)
    else:
        raise AssertionError("reconnect must fail when position reconciliation fails")

    assert adapter.connection_state.name == "DISCONNECTED"


def test_quote_endpoints_reject_unauthenticated_requests():
    with _client(authenticated=False) as client:
        response = client.post(
            "/brokers/test/coindcx/quote",
            json={"symbol": "BTCUSDT"},
        )

    assert response.status_code == 401


def test_live_trading_setting_defaults_to_false_but_can_be_enabled():
    settings = Settings(_env_file=None)
    assert settings.live_trading_enabled is False
    assert Settings(_env_file=None, live_trading_enabled=True).live_trading_enabled is True


def test_paper_entry_fails_closed_without_position_persistence():
    app = FastAPI()
    app.include_router(orders.router)
    app.state.redis = _DisabledRedis()
    app.state.database = _DisabledDatabase()
    app.state.mongo = _DisabledMongo()
    app.dependency_overrides[current_subject] = lambda: "paper-user"
    app.dependency_overrides[get_risk_guardian] = RiskGuardian

    payload = {
        "symbol": "RELIANCE",
        "exchange": "NSE",
        "side": "BUY",
        "quantity": 1,
        "operation": "ENTRY",
        "mode": "PAPER",
        "stop_loss": 99,
        "entry_price": 100,
        "client_order_id": "paper-order-001",
    }
    with TestClient(app) as client:
        first = client.post("/orders/place", json=payload)

    assert first.status_code == 503
    assert first.json()["detail"]["code"] == "PAPER_POSITION_PERSISTENCE_UNAVAILABLE"


def test_paper_entry_fills_when_broker_quote_is_offline(monkeypatch):
    from backend.app.brokers.shoonya import ShoonyaAdapter

    quote_calls = []
    saved_positions = []

    class PaperDatabase:
        enabled = True

        async def get_order(self, *_args):
            return None

        async def get_admin_control(self):
            return SimpleNamespace(global_kill_switch=False)

        async def upsert_paper_entry(self, **kwargs):
            saved_positions.append(kwargs["position_values"])
            return SimpleNamespace(
                primary_applied=True,
                backup_applied=False,
                as_dict=lambda: {"primary_applied": True, "backup_applied": False},
            )

        async def add_audit_event(self, **_kwargs):
            return SimpleNamespace(
                as_dict=lambda: {"primary_applied": True, "backup_applied": False}
            )

    async def offline_quote(*_args, **_kwargs):
        quote_calls.append(True)
        raise RuntimeError("offline")

    async def load_risk(_request, subject, guardian):
        return guardian.get_state(subject)

    async def persist_risk(_request, _subject, _state):
        return {"postgres": {"risk": {"primary_applied": True}}}

    monkeypatch.setattr(ShoonyaAdapter, "get_quote", offline_quote)
    monkeypatch.setattr(orders, "load_risk_state", load_risk)
    monkeypatch.setattr(orders, "persist_risk_state", persist_risk)
    monkeypatch.setattr(
        orders,
        "get_settings",
        lambda: Settings(_env_file=None, live_trading_enabled=False),
    )

    app = FastAPI()
    app.include_router(orders.router)
    app.state.redis = _DisabledRedis()
    app.state.database = PaperDatabase()
    app.state.mongo = _DisabledMongo()
    app.state.paper_lifecycle_ready = True
    class CachedPriceBus:
        def get_latest(self, symbol):
            if symbol == "RELIANCE":
                return SimpleNamespace(price=1000, quality="STALE")
            return None

    app.state.price_feed_manager = SimpleNamespace(get_bus=lambda: CachedPriceBus())
    app.dependency_overrides[current_subject] = lambda: "offline-paper-user"
    app.dependency_overrides[get_risk_guardian] = RiskGuardian
    payload = {
        "symbol": "RELIANCE",
        "exchange": "NSE",
        "side": "BUY",
        "quantity": 10,
        "operation": "ENTRY",
        "mode": "PAPER",
        "stop_loss": 990,
        "take_profit": 1040,
        "broker_token": "1234",
        "client_order_id": "paper-offline-001",
    }

    with TestClient(app) as client:
        response = client.post("/orders/place", json=payload)

    assert response.status_code == 200, response.json()
    assert response.json()["state"] == "PAPER_FILLED"
    assert quote_calls == []
    assert saved_positions[0]["entry_price"] == 1000
