import asyncio
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from backend.app.integrations.database import (
    DatabaseHub,
    PersistenceStatus,
    _model_payload,
    _record_from_payload,
    normalize_async_database_url,
)
from backend.app.models import (
    AppUser,
    AuditEvent,
    Base,
    Notification,
    OrderRecord,
    Position,
    QuoteSnapshot,
    ReplicationOutbox,
    RiskConfig,
    RiskState,
    UserPreference,
    AdminControl,
    SubscriptionPaymentProof,
)


def test_async_postgres_url_normalization():
    assert normalize_async_database_url(
        "postgresql://user:password@db.example/test?sslmode=require"
    ).startswith("postgresql+asyncpg://")


def test_persistence_status_never_claims_replication_for_partial_write():
    status = PersistenceStatus(
        primary_applied=True,
        backup_applied=False,
        replicated=False,
        partial_write=True,
        degraded=False,
    )
    assert status.health == "partial"
    assert not status.replicated
    assert status.as_dict()["health"] == "partial"


def test_broker_vault_uses_owner_uuid_but_stable_subject_key():
    hub = object.__new__(DatabaseHub)
    hub.sessions = object()
    hub.backup_sessions = None
    written = {}

    async def get_owner(subject):
        assert subject == "master-terminal"
        return SimpleNamespace(id="e9c60fc7-99d4-506b-9e90-daa8cb9f29df")

    async def write_model(record, **_kwargs):
        written["record"] = record
        return PersistenceStatus(primary_applied=True)

    hub.get_app_user = get_owner
    hub.write_model = write_model
    status = asyncio.run(
        hub.upsert_broker_vault("master-terminal", "COINDCX", "encrypted")
    )

    assert status.primary_applied
    assert written["record"].user_id == "e9c60fc7-99d4-506b-9e90-daa8cb9f29df"
    assert written["record"].encrypted_payload == "encrypted"


def test_app_user_upsert_preserves_existing_database_uuid():
    hub = object.__new__(DatabaseHub)
    hub.sessions = object()
    hub.backup_sessions = None
    written = {}

    async def get_owner(subject):
        assert subject == "master-terminal"
        return AppUser(
            id="existing-owner-uuid",
            external_subject=subject,
            role="master",
        )

    async def write_model(record, **_kwargs):
        written["record"] = record
        return PersistenceStatus(primary_applied=True)

    hub.get_app_user = get_owner
    hub.write_model = write_model
    status = asyncio.run(
        hub.upsert_app_user(
            external_subject="master-terminal",
            provider="master",
            role="master",
            is_active=True,
        )
    )

    assert status.primary_applied
    assert written["record"].id == "existing-owner-uuid"


def test_replication_outbox_payload_restores_quote_types():
    observed_at = datetime(2026, 11, 20, tzinfo=timezone.utc)
    original = QuoteSnapshot(
        user_id="firebase-user",
        symbol="BTCUSDT",
        exchange="COINDCX",
        last_price=65000.25,
        source="COINDCX",
        observed_at=observed_at,
        payload={"price": 65000.25},
    )

    restored = _record_from_payload(QuoteSnapshot, _model_payload(original))

    assert restored.user_id == "firebase-user"
    assert restored.observed_at == observed_at
    assert restored.last_price == 65000.25


def test_relational_models_are_registered():
    assert Base.metadata.tables.keys() >= {
        "app_users",
        "quote_snapshots",
        "orders",
        "positions",
        "risk_configs",
        "risk_states",
        "audit_events",
        "notifications",
        "replication_outbox",
        "user_preferences",
        "admin_controls",
    }

    # Instantiate every persistence model to verify mapped constructors.
    AppUser(external_subject="subject-1")
    SubscriptionPaymentProof(
        id="payment-1",
        user_id="subject-1",
        email="trader@example.test",
        months=5,
        amount_inr=1497.5,
        proof_sha256="0" * 64,
        status="PENDING",
    )
    QuoteSnapshot(symbol="NIFTY", exchange="NSE")
    OrderRecord(
        client_order_id="order-0001",
        symbol="NIFTY",
        exchange="NSE",
        side="BUY",
        operation="ENTRY",
        mode="PAPER",
        quantity=1,
    )
    Position(user_id="subject-1", symbol="NIFTY", exchange="NSE")
    RiskConfig(user_id="subject-1")
    RiskState(user_id="subject-1", trading_day="2026-11-20")
    AuditEvent(event_type="order.created", action="create")
    Notification(channel="push", kind="alert")
    ReplicationOutbox(
        aggregate_type="OrderRecord",
        aggregate_id="order-0001",
    )
    UserPreference(user_id="subject-1", preferences={})
    AdminControl(id="global")


def test_daily_paper_pnl_is_aggregated_as_inr_from_persisted_positions():
    executed = []

    class Result:
        def scalar_one(self):
            return Decimal("-212.50")

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def execute(self, statement):
            executed.append(str(statement))
            return Result()

    hub = object.__new__(DatabaseHub)
    hub.sessions = lambda: Session()
    hub.backup_sessions = None

    value = asyncio.run(
        hub.get_daily_paper_pnl_inr(
            "pnl-user",
            datetime(2026, 11, 22, tzinfo=timezone.utc),
            datetime(2026, 11, 23, tzinfo=timezone.utc),
        )
    )

    assert value == -212.5
    assert executed
    assert "paper_positions.realized_pnl * paper_positions.pnl_fx_to_inr" in executed[0]
    assert "paper_positions.closed_at" in executed[0]
