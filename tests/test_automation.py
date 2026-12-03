import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import time

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from backend.app.dependencies import current_subject
from backend.app.routers import automation as automation_router
from backend.app.services.automation import OpportunityHub, calculate_trade_plan


def _report(score=80, side="BUY"):
    return {
        "fusionScore": score,
        "side": side,
        "symbol": "TEST",
        "orderKey": "TEST",
        "exchange": "NSE",
        "category": "indian",
        "entry": 100,
        "allRequiredPass": True,
        "isLiveVerified": True,
        "autoTradeEligible": score >= 90,
        "manualEligible": score >= 90,
        "apexSetup": {"allowed": score >= 70},
        "bengaliSummary": "সব আবশ্যক গেট পাস।",
        "engines": [
            {"required": True, "status": "PASS", "explainBn": "নিউজ ও ঝুঁকি গেট পাস।"}
        ],
    }


def test_manual_alert_requires_90_and_auto_trade_requires_95():
    async def run():
        hub = OpportunityHub()
        await hub.set_settings("user-1", {"india_enabled": False, "dailyBudgetInr": 10_000})
        below_threshold = await hub.publish(
            subject="user-1", report=_report(89), trusted_feed=True,
            scanner_gate_passed=True, news_guard_active=False,
            global_auto_trade_enabled=True, global_kill_switch=False,
            capital_inr=100_000, risk_pct=2, atr_value=1,
        )
        assert below_threshold is None

        standard = await hub.publish(
            subject="user-1", report=_report(90), trusted_feed=True,
            scanner_gate_passed=True, news_guard_active=False,
            global_auto_trade_enabled=True, global_kill_switch=False,
            lifecycle_ready=True,
            capital_inr=100_000, risk_pct=2, atr_value=1,
        )
        assert standard is not None
        assert standard["tierLabel"] == "Prime Apex Opportunity (90%+)"
        assert standard["autoTradeEligible"] is False
        assert standard["executionEligible"] is True
        assert standard["bengaliReason"].startswith("সব আবশ্যক")

        high_conviction = await hub.publish(
            subject="user-1", report=_report(89), trusted_feed=True,
            scanner_gate_passed=True, news_guard_active=False,
            global_auto_trade_enabled=True, global_kill_switch=False,
            capital_inr=100_000, risk_pct=2, atr_value=1,
        )
        assert high_conviction is None

        await hub.set_settings("user-1", {"india_enabled": True, "dailyBudgetInr": 10_000})
        prime_while_on = await hub.publish(
            subject="user-1", report=_report(95), trusted_feed=True,
            scanner_gate_passed=True, news_guard_active=False,
            global_auto_trade_enabled=True, global_kill_switch=False,
            lifecycle_ready=True,
            capital_inr=100_000, risk_pct=2, atr_value=1,
        )
        assert prime_while_on is not None
        assert prime_while_on["tierLabel"] == "Prime Apex Opportunity (90%+)"
        assert prime_while_on["autoTradeEligible"] is True
        assert prime_while_on["executionEligible"] is True

        prime_while_off = await hub.publish(
            subject="user-2", report=_report(90), trusted_feed=True,
            scanner_gate_passed=True, news_guard_active=False,
            global_auto_trade_enabled=False, global_kill_switch=False,
            capital_inr=100_000, risk_pct=2, atr_value=1,
        )
        assert prime_while_off is not None
        assert prime_while_off["autoTradeEligible"] is False
        assert prime_while_off["executionEligible"] is True

    asyncio.run(run())


def test_india_scanner_selects_liquid_candidates_from_nse_and_bse():
    from backend.app.routers.automation import _select_india_stock_candidates

    ranked = [
        {"symbol": f"NSE{index}", "exchange": "NSE", "volume": 1_000_000 - index}
        for index in range(10)
    ] + [
        {"symbol": f"BSE{index}", "exchange": "BSE", "volume": 100_000 - index}
        for index in range(10)
    ]

    selected = _select_india_stock_candidates(ranked, 10)

    assert len(selected) == 10
    assert sum(item["exchange"] == "NSE" for item in selected) == 5
    assert sum(item["exchange"] == "BSE" for item in selected) == 5
    assert "BSE0" in {item["symbol"] for item in selected}


def test_crypto_fx_feed_failure_uses_safe_fallback_rate(monkeypatch):
    monkeypatch.setattr(
        automation_router, "_last_valid_usd_inr_rate", 83.50
    )

    class OfflineClient:
        async def get(self, *_args, **_kwargs):
            raise asyncio.TimeoutError()

    rate = asyncio.run(automation_router._usd_inr_rate(client=OfflineClient()))

    assert rate == 83.50


def test_automation_scan_accepts_one_hundred_instrument_batches():
    from backend.app.routers.automation import AutomationScanPayload

    assert AutomationScanPayload(limit=100).limit == 100


def test_alert_has_bengali_reason_and_expires_at_15_seconds():
    async def run():
        hub = OpportunityHub()
        now = datetime.now(timezone.utc)
        alert = await hub.publish(
            subject="user-1", report=_report(90), trusted_feed=True,
            scanner_gate_passed=True, news_guard_active=False,
            global_auto_trade_enabled=False, global_kill_switch=False,
            capital_inr=100_000, risk_pct=2, atr_value=1, now=now,
        )
        assert alert is not None
        assert alert["bengaliReason"]
        assert datetime.fromisoformat(alert["expiresAt"]) == now + timedelta(seconds=15)
        claimed = await hub.claim("user-1", alert["id"], now=now + timedelta(seconds=15))
        assert claimed is None

    asyncio.run(run())


def test_paper_option_opportunity_keeps_bearish_signal_and_buys_the_put():
    async def run():
        report = _report(90, side="BUY")
        report.update({
            "signalSide": "SELL",
            "optionType": "PE",
            "underlying": "NIFTY",
        })
        hub = OpportunityHub()
        alert = await hub.publish(
            subject="option-user",
            report=report,
            trusted_feed=True,
            scanner_gate_passed=True,
            news_guard_active=False,
            global_auto_trade_enabled=False,
            global_kill_switch=False,
            capital_inr=100_000,
            risk_pct=2,
            atr_value=1,
        )

        assert alert is not None
        assert alert["side"] == "BUY"
        assert alert["direction"] == "SELL"
        assert alert["optionType"] == "PE"
        assert alert["underlying"] == "NIFTY"

    asyncio.run(run())


def test_manual_alert_gates_fail_closed_for_untrusted_or_blocked_data():
    async def run():
        hub = OpportunityHub()
        assert await hub.publish(
            subject="user-1", report=_report(90), trusted_feed=False,
            scanner_gate_passed=True, news_guard_active=False,
            global_auto_trade_enabled=True, global_kill_switch=False,
            capital_inr=100_000, risk_pct=2, atr_value=1,
        ) is None
        assert await hub.publish(
            subject="user-1", report=_report(90), trusted_feed=True,
            scanner_gate_passed=True, news_guard_active=True,
            global_auto_trade_enabled=True, global_kill_switch=False,
            capital_inr=100_000, risk_pct=2, atr_value=1,
        ) is None

    asyncio.run(run())


def test_daily_budget_risk_limit_and_atr_levels_for_india_and_crypto():
    indian = calculate_trade_plan(
        side="BUY", entry=100, atr_value=1, capital_inr=100_000,
        daily_budget_inr=10_000, max_risk_pct=2, lot_size=10,
    )
    assert indian is not None
    assert indian["quantity"] == 100
    assert indian["stop_loss"] == 98.5
    assert indian["take_profit"] == 103
    assert indian["capital_used_inr"] <= 10_000
    assert indian["risk_inr"] <= 2_000

    crypto = calculate_trade_plan(
        side="SELL", entry=1000, atr_value=10, capital_inr=100_000,
        daily_budget_inr=50_000, max_risk_pct=2, fx_to_inr=86,
        lot_size=0.001,
    )
    assert crypto is not None
    assert crypto["quantity"] == 0.581
    assert crypto["stop_loss"] == 1015
    assert crypto["take_profit"] == 970
    assert crypto["capital_used_inr"] <= 50_000
    assert crypto["risk_inr"] <= 2_000

    limited_crypto = calculate_trade_plan(
        side="SELL", entry=1000, atr_value=10, capital_inr=100_000,
        daily_budget_inr=50_000, used_budget_inr=49_000, max_risk_pct=2,
        fx_to_inr=86, lot_size=0.001,
    )
    assert limited_crypto is not None
    assert limited_crypto["quantity"] == 0.011
    assert limited_crypto["capital_used_inr"] + 49_000 <= 50_000
    assert calculate_trade_plan(
        side="SELL", entry=1000, atr_value=10, capital_inr=100_000,
        daily_budget_inr=50_000, used_budget_inr=50_000,
        fx_to_inr=86, lot_size=0.001,
    ) is None
    assert calculate_trade_plan(
        side="BUY", entry=100, atr_value=1, capital_inr=100_000,
        daily_budget_inr=10_000, strategy_stop=99, strategy_target=101,
    ) is None


def test_trade_plan_caps_risk_at_one_percent_even_for_legacy_two_percent_config():
    plan = calculate_trade_plan(
        side="BUY",
        entry=100,
        atr_value=1,
        capital_inr=100_000,
        daily_budget_inr=1_000_000,
        max_risk_pct=2,
    )

    assert plan is not None
    assert plan["risk_inr"] <= 1_000


def test_daily_auto_budget_and_allowed_markets_save_in_paper_mode():
    from backend.app.routers.automation import router

    class MemoryDatabase:
        enabled = False

    class DisabledRedis:
        enabled = False

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[current_subject] = lambda: "paper-budget-user"
    app.state.database = MemoryDatabase()
    app.state.redis = DisabledRedis()
    app.state.opportunity_hub = OpportunityHub()

    with TestClient(app) as client:
        saved = client.put(
            "/automation/settings",
            json={"daily_budget_inr": 25000, "allowed_markets": "INDIA"},
        )
        reloaded = client.get("/automation/settings")

    assert saved.status_code == 200
    assert saved.json()["automation"]["dailyBudgetInr"] == 25000
    assert saved.json()["automation"]["allowedMarkets"] == "INDIA"
    assert saved.json()["persistence"] == "memory"
    assert reloaded.status_code == 200
    assert reloaded.json()["automation"]["dailyBudgetInr"] == 25000
    assert reloaded.json()["automation"]["allowedMarkets"] == "INDIA"


def test_daily_trade_limit_is_user_configurable_above_three():
    from pydantic import ValidationError

    from backend.app.config import APEX_MAX_DAILY_SETUPS, DEFAULT_MAX_DAILY_TRADES, Settings
    from backend.app.schemas import RiskConfig
    from backend.app.services.risk import RiskGuardian

    state = RiskGuardian().get_state("default-cap-user")
    assert state.max_trades_per_day == DEFAULT_MAX_DAILY_TRADES
    assert Settings(_env_file=None).max_daily_trades == APEX_MAX_DAILY_SETUPS
    assert Settings(_env_file=None).max_per_trade_risk_pct == 1
    assert RiskGuardian(max_per_trade_risk_pct=2).max_per_trade_risk_pct == 1
    assert RiskConfig(capital_inr=100_000, max_trades_per_day=4).max_trades_per_day == 4
    with pytest.raises(ValidationError):
        RiskConfig(capital_inr=100_000, max_trades_per_day=APEX_MAX_DAILY_SETUPS + 1)
    with pytest.raises(ValidationError):
        RiskConfig(capital_inr=100_000, max_per_trade_risk_pct=1.01)


def test_risk_guardian_honors_user_daily_trade_limit():
    from backend.app.services.risk import RiskGuardian

    guardian = RiskGuardian(max_daily_trades=20)
    state = guardian.configure("capped-user", 100_000, 2.5, 20, 2)
    assert state.max_trades_per_day == 20

    for _ in range(20):
        allowed, _, _ = guardian.precheck_entry(
            subject="capped-user",
            entry_price=100,
            stop_loss=99,
            quantity=1,
            is_auto_trade=True,
            side="BUY",
        )
        assert allowed
    allowed, reason, state = guardian.precheck_entry(
        subject="capped-user",
        entry_price=100,
        stop_loss=99,
        quantity=1,
        is_auto_trade=True,
        side="BUY",
    )
    assert not allowed
    assert reason == "DAILY_TRADES_LIMIT_REACHED"
    assert state.trades_count == 20


def test_server_claim_rejects_below_threshold_alert_without_consuming_it():
    from backend.app.routers.automation import claim_opportunity

    async def run():
        hub = OpportunityHub()
        alert = {
            "id": "below-threshold",
            "fusionScore": 79,
            "executionEligible": False,
            "expiresAt": (datetime.now(timezone.utc) + timedelta(seconds=15)).isoformat(),
        }
        hub._opportunities["user-1"] = [alert]
        database = SimpleNamespace(
            enabled=True,
            get_admin_control=lambda: _async_value(None),
        )
        request = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(database=database, opportunity_hub=hub)
            )
        )
        with pytest.raises(HTTPException) as error:
            await claim_opportunity(alert["id"], request, subject="user-1")
        assert error.value.status_code == 403
        assert (await hub.list_active("user-1"))[0]["id"] == alert["id"]

    async def _inner():
        await run()

    asyncio.run(_inner())


def test_server_manual_exit_closes_auto_position_and_blocks_same_setup(monkeypatch):
    from backend.app.routers.automation import manually_exit_paper_position
    from backend.app.routers.orders import _place_order
    from backend.app.schemas import OrderRequest
    from backend.app.services.risk import RiskGuardian

    class PersistenceStatus:
        primary_applied = True
        backup_applied = False

        def as_dict(self):
            return {"primary_applied": True, "backup_applied": False}

    class FakeDatabase:
        enabled = True

        def __init__(self):
            self.position = SimpleNamespace(
                id="paper-position-1",
                user_id="manual-exit-user",
                client_order_id="AUTO_ORDER_1",
                symbol="BTCUSDT",
                exchange="COINDCX",
                broker_token=None,
                side="BUY",
                quantity=2,
                entry_price=100,
                stop_loss=95,
                take_profit=110,
                trailing_distance=2,
                favorable_price=100,
                status="OPEN",
                is_auto_trade=True,
                exit_price=None,
                realized_pnl=0,
                opened_at=datetime.now(timezone.utc),
                closed_at=None,
                exit_reason=None,
                manual_exit_blocked_until=None,
                pnl_fx_to_inr=85,
            )

        async def get_user_paper_position(self, user_id, position_id):
            if user_id == self.position.user_id and position_id == self.position.id:
                return self.position
            return None

        async def get_risk_config(self, user_id):
            return None

        async def get_risk_state(self, user_id, trading_day):
            return None

        async def upsert_risk_config(self, **values):
            return PersistenceStatus()

        async def upsert_risk_state(self, **values):
            return PersistenceStatus()

        async def upsert_paper_position(self, **values):
            for name, value in values.items():
                setattr(self.position, name, value)
            return PersistenceStatus()

        async def has_manual_exit_block(self, user_id, symbol, exchange, side):
            return bool(
                user_id == self.position.user_id
                and symbol == self.position.symbol
                and exchange == self.position.exchange
                and side == self.position.side
                and self.position.exit_reason == "MANUAL_EXIT"
                and self.position.manual_exit_blocked_until > datetime.now(timezone.utc)
            )

    class FakeRedis:
        enabled = False

    class FakeCoinDCX:
        async def get_quote(self, symbol):
            assert symbol == "BTCUSDT"
            return SimpleNamespace(price=90, source="COINDCX")

    monkeypatch.setattr(
        "backend.app.routers.automation.CoinDCXAdapter", FakeCoinDCX
    )

    async def run():
        database = FakeDatabase()
        guardian = RiskGuardian(max_daily_loss_amount=100_000)
        guardian.configure("manual-exit-user", 100_000, 1000, 10, 2)
        hub = OpportunityHub()
        request = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(
                    database=database,
                    redis=FakeRedis(),
                    risk_guardian=guardian,
                    opportunity_hub=hub,
                    paper_position_locks={},
                )
            )
        )

        result = await manually_exit_paper_position(
            "paper-position-1", request, subject="manual-exit-user"
        )
        assert result["status"] == "CLOSED"
        assert result["exit_reason"] == "MANUAL_EXIT"
        assert result["realized_pnl"] == -20
        assert database.position.status == "CLOSED"
        assert guardian.get_state("manual-exit-user").daily_pnl_inr == -1700
        assert guardian.get_state("manual-exit-user").is_hard_locked
        assert await hub.is_manual_exit_setup_blocked(
            "manual-exit-user",
            order_key="BTCUSDT",
            exchange="COINDCX",
            side="BUY",
        )

        reentry_report = _report(90)
        reentry_report.update({
            "symbol": "BTCUSDT",
            "orderKey": "BTCUSDT",
            "exchange": "COINDCX",
            "category": "crypto",
        })
        assert await hub.publish(
            subject="manual-exit-user",
            report=reentry_report,
            trusted_feed=True,
            scanner_gate_passed=True,
            news_guard_active=False,
            global_auto_trade_enabled=True,
            global_kill_switch=False,
            lifecycle_ready=True,
            capital_inr=100_000,
            risk_pct=2,
            atr_value=1,
        ) is None

        with pytest.raises(HTTPException) as reentry_error:
            await _place_order(
                OrderRequest(
                    symbol="BTCUSDT",
                    exchange="COINDCX",
                    side="BUY",
                    quantity=2,
                    mode="PAPER",
                    client_order_id="REENTRY_ORDER_123",
                ),
                request,
                "manual-exit-user",
                guardian,
            )
        assert reentry_error.value.detail["code"] == "MANUAL_EXIT_REENTRY_LOCK"

        with pytest.raises(HTTPException) as error:
            await manually_exit_paper_position(
                "paper-position-1", request, subject="manual-exit-user"
            )
        assert error.value.status_code == 409

    asyncio.run(run())


def test_auto_trade_toggle_does_not_wait_for_risk_database_or_shared_lock(monkeypatch):
    from backend.app.routers.automation import (
        AutomationSettingsPayload,
        update_automation_settings,
    )
    from backend.app.services.risk import RiskGuardian
    from backend.app.services.automation import OpportunityHub
    from backend.app.services.risk_persistence import UserRiskState

    class FakeDatabase:
        enabled = True

        async def get_risk_config(self, user_id):
            return None

        async def get_risk_state(self, user_id, trading_day):
            return None

        async def get_admin_control(self):
            return None

        async def get_user_preferences(self, user_id):
            return SimpleNamespace(preferences={"automation": {"india_enabled": False, "dailyBudgetInr": 10000, "allowedMarkets": "ALL"}})

        async def upsert_user_preferences(self, user_id, preferences):
            return SimpleNamespace(primary_applied=True, backup_applied=True)

    class FakeRedis:
        enabled = False

    async def load_settings(request, subject):
        return {"india_enabled": False, "dailyBudgetInr": 10000, "allowedMarkets": "ALL"}

    monkeypatch.setattr(
        "backend.app.routers.automation._load_persisted_settings", load_settings
    )

    # Mock load_risk_state to return a hard-locked state
    async def mock_load_risk_state(request, subject, guardian):
        return UserRiskState(
            capital_inr=100000,
            max_daily_loss_amount=2500,
            max_per_trade_risk_pct=2.0,
            max_trades_per_day=3,
            daily_pnl_inr=-2500,
            trades_count=3,
            trading_day=guardian.current_trading_day(),
            is_hard_locked=True,
            locked_reason="DAILY_LOSS_LIMIT_BREACHED",
            risk_lock_expires_at=None,
            daily_loss_lock_started_at=None,
        )

    monkeypatch.setattr(
        "backend.app.routers.automation.load_risk_state", mock_load_risk_state
    )

    async def run():
        guardian = RiskGuardian(max_daily_loss_amount=100_000)
        guardian.configure("locked-toggle-user", 100_000, 1250, 10, 2)
        guardian.sync_pnl("locked-toggle-user", -1250)
        request = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(
                    database=FakeDatabase(),
                    redis=FakeRedis(),
                    risk_guardian=guardian,
                    opportunity_hub=OpportunityHub(),
                )
            )
        )
        result = await update_automation_settings(
            AutomationSettingsPayload(india_enabled=True),
            request,
            subject="locked-toggle-user",
        )
        assert result["success"] is True
        assert result["automation"]["india_enabled"] is True

    asyncio.run(run())


def test_auto_trade_market_toggles_persist_when_server_risk_guard_is_clear(monkeypatch):
    from backend.app.routers.automation import (
        AutomationSettingsPayload,
        update_automation_settings,
    )
    from backend.app.services.risk import RiskGuardian
    from backend.app.services.automation import OpportunityHub

    class FakeDatabase:
        enabled = True
        stored = {"india_enabled": False, "crypto_enabled": False}

        async def get_admin_control(self):
            return SimpleNamespace(global_kill_switch=False)

        async def get_user_preferences(self, user_id):
            return SimpleNamespace(preferences={"automation": dict(self.stored)})

        async def upsert_user_preferences(self, user_id, preferences):
            self.stored = dict(preferences["automation"])
            return SimpleNamespace(primary_applied=True, backup_applied=False)

    class FakeRedis:
        enabled = False

    async def load_settings(request, subject):
        return dict(request.app.state.database.stored)

    async def clear_risk_lock(request, subject, guardian):
        return SimpleNamespace(is_hard_locked=False)

    monkeypatch.setattr(
        "backend.app.routers.automation._load_persisted_settings", load_settings
    )
    monkeypatch.setattr(
        "backend.app.routers.automation.load_risk_state", clear_risk_lock
    )

    async def run():
        database = FakeDatabase()
        request = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(
                    database=database,
                    redis=FakeRedis(),
                    risk_guardian=RiskGuardian(),
                    opportunity_hub=OpportunityHub(),
                )
            )
        )
        for field in ("crypto_enabled", "india_enabled"):
            enabled = await update_automation_settings(
                AutomationSettingsPayload(**{field: True}),
                request,
                subject="clear-risk-user",
            )
            assert enabled["success"] is True
            assert enabled["automation"][field] is True
            await asyncio.sleep(0)
            assert database.stored[field] is True

            disabled = await update_automation_settings(
                AutomationSettingsPayload(**{field: False}),
                request,
                subject="clear-risk-user",
            )
            assert disabled["automation"][field] is False
            await asyncio.sleep(0)
            assert database.stored[field] is False

    asyncio.run(run())


def test_auto_trade_toggle_returns_while_scan_lock_and_database_are_busy():
    class SlowDatabase:
        enabled = True

        async def get_user_preferences(self, _subject):
            await asyncio.sleep(1)
            return SimpleNamespace(preferences={})

        async def upsert_user_preferences(self, _subject, _preferences):
            await asyncio.sleep(1)
            return SimpleNamespace(primary_applied=True, backup_applied=False)

    class DisabledRedis:
        enabled = False

    app = FastAPI()
    app.include_router(automation_router.router)
    app.dependency_overrides[current_subject] = lambda: "fast-toggle-user"
    hub = OpportunityHub()
    app.state.database = SlowDatabase()
    app.state.redis = DisabledRedis()
    app.state.opportunity_hub = hub
    app.state.risk_guardian = SimpleNamespace()
    app.state.automation_settings_memory_fallback = set()

    asyncio.run(hub._lock.acquire())
    try:
        with TestClient(app) as client:
            warmup = client.put(
                "/automation/status",
                json={"crypto_enabled": False},
            )
            assert warmup.status_code == 200
            for market in ("crypto", "india"):
                for enabled in (True, False):
                    started = time.perf_counter()
                    response = client.put(
                        "/automation/status",
                        json={f"{market}_enabled": enabled},
                    )
                    elapsed = time.perf_counter() - started
                    assert response.status_code == 200
                    assert response.json()["automation"][f"{market}_enabled"] is enabled
                    assert elapsed < 0.1
    finally:
        hub._lock.release()


def test_master_password_paper_auto_trade_toggles_work_without_broker_or_database(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.app import security
    from backend.app.config import Settings
    from backend.app.routers import auth, automation
    from backend.app.services.risk import RiskGuardian

    settings = Settings(
        _env_file=None,
        app_env="development",
        master_password="test-master-password",
        app_secret="test-application-secret",
        jwt_secret="test-jwt-secret",
        live_trading_enabled=False,
    )
    monkeypatch.setattr(auth, "get_settings", lambda: settings)
    monkeypatch.setattr(security, "get_settings", lambda: settings)

    class MemoryDatabase:
        enabled = False

    class DisabledRedis:
        enabled = False

    app = FastAPI()
    app.include_router(auth.router)
    app.include_router(automation.router)
    app.state.database = MemoryDatabase()
    app.state.redis = DisabledRedis()
    app.state.risk_guardian = RiskGuardian()
    app.state.opportunity_hub = OpportunityHub()
    app.state.paper_lifecycle_ready = False

    with TestClient(app) as client:
        login = client.post(
            "/auth/master-login",
            json={"password": "test-master-password"},
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        crypto = client.put(
            "/automation/status",
            json={"crypto_enabled": True},
            headers=headers,
        )
        india = client.put(
            "/automation/status",
            json={"india_enabled": True},
            headers=headers,
        )
        enabled_status = client.get("/automation/status", headers=headers)
        crypto_off = client.put(
            "/automation/status",
            json={"crypto_enabled": False},
            headers=headers,
        )
        india_off = client.put(
            "/automation/status",
            json={"india_enabled": False},
            headers=headers,
        )
        status = client.get("/automation/status", headers=headers)
        reloaded_status = client.get("/automation/status", headers=headers)

    assert login.status_code == 200
    assert all(
        response.status_code == 200
        for response in (
            crypto, india, enabled_status, crypto_off, india_off, status, reloaded_status
        )
    )
    assert crypto.json()["persistence"] == "memory"
    assert enabled_status.json()["status"]["crypto_enabled"] is True
    assert enabled_status.json()["status"]["india_enabled"] is True
    assert crypto_off.json()["automation"]["crypto_enabled"] is False
    assert india_off.json()["automation"]["india_enabled"] is False
    assert status.json()["status"]["crypto_enabled"] is False
    assert status.json()["status"]["india_enabled"] is False
    assert reloaded_status.json()["status"]["crypto_enabled"] is False
    assert reloaded_status.json()["status"]["india_enabled"] is False
    assert status.json()["status"]["liveTradingEnabled"] is False


def test_persisted_false_auto_trade_setting_overrides_stale_redis_cache():
    from backend.app.routers.automation import _load_persisted_settings

    class Database:
        enabled = True

        async def get_user_preferences(self, subject):
            return SimpleNamespace(
                preferences={"automation": {"india_enabled": False, "crypto_enabled": False}}
            )

    class Redis:
        enabled = True

        async def get_json(self, key):
            return {"india_enabled": True, "crypto_enabled": True}

    async def run():
        hub = OpportunityHub()
        await hub.set_settings("stale-cache-user", {
            "india_enabled": True,
            "crypto_enabled": True,
        })
        request = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(
                    database=Database(),
                    redis=Redis(),
                    opportunity_hub=hub,
                    automation_settings_memory_fallback=set(),
                )
            )
        )
        settings = await _load_persisted_settings(request, "stale-cache-user")
        return settings, await hub.get_settings("stale-cache-user")

    settings, hub_settings = asyncio.run(run())
    assert settings["india_enabled"] is False
    assert settings["crypto_enabled"] is False
    assert hub_settings["india_enabled"] is False
    assert hub_settings["crypto_enabled"] is False


async def _async_value(value):
    return value
