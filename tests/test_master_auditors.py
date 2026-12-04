import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

import pytest

from backend.app.quant.crypto_25_logic import compute_aahil_confluence
from backend.app.services.master_auditors import (
    REVERSAL_EXIT_CONFLUENCE,
    evaluate_market_masters,
    reversal_exit_verdict,
)


@pytest.mark.parametrize("candles", [None, [], [None], [{}]])
def test_crypto_master_returns_neutral_result_without_valid_candles(candles):
    result = compute_aahil_confluence(candles)

    assert result["direction"] == "NEUTRAL"
    assert result["sections_analyzed"] == 0
    assert result["topics_available"] == 0
    assert result["entry"] == 0.0


def test_crypto_master_audit_uses_coindcx_candles():
    from backend.app import main

    calls = []

    async def get_candles(symbol, **kwargs):
        calls.append((symbol, kwargs))
        return [{"close": 100.0} for _ in range(30)]

    app = SimpleNamespace(
        state=SimpleNamespace(
            master_auditor_cache={},
            universe_scanner=SimpleNamespace(get_crypto_closed_candles=get_candles),
        )
    )
    position = SimpleNamespace(
        exchange="COINDCX",
        symbol="B-BTC_USDT",
        broker_token=None,
    )
    with patch(
        "backend.app.main.evaluate_market_masters",
        return_value={"market": "CRYPTO"},
    ):
        evaluation, source = asyncio.run(
            main._load_master_auditor_evaluation(app, position, None)
        )

    assert evaluation["market"] == "CRYPTO"
    assert source == "COINDCX_CLOSED_CANDLES"
    assert calls == [("BTCUSDT", {"interval": "5m", "limit": 120})]


def test_master_scan_cycle_updates_all_six_admin_statuses(monkeypatch):
    from fastapi.testclient import TestClient

    from backend.app import main
    from backend.app.main import app

    class Scanner:
        async def scan_crypto(self, limit):
            assert limit == 20
            return [{"symbol": "BTCUSDT", "eligible": True}]

        async def get_crypto_closed_candles(self, symbol, *, interval, limit):
            assert (symbol, interval, limit) == ("BTCUSDT", "5m", 120)
            return [{"close": 100.0} for _ in range(30)]

    def evaluation(market, _candles):
        names = (
            ("Aahil", "Auto Crypto", "Manual Father")
            if market == "CRYPTO"
            else ("Araf", "Auto Indian", "Manual Mother")
        )
        return {
            "market": market,
            "auditors": {
                name: {
                    "direction": "BUY",
                    "confluence_pct": 90.0,
                    "eligible": True,
                }
                for name in names
            },
        }

    monkeypatch.setattr(
        main,
        "get_india_market_status",
        lambda: {"is_open": False},
    )
    monkeypatch.setattr(main, "evaluate_market_masters", evaluation)
    monkeypatch.setattr(
        app.state,
        "database",
        SimpleNamespace(enabled=False),
        raising=False,
    )
    monkeypatch.setattr(app.state, "universe_scanner", Scanner(), raising=False)
    monkeypatch.setattr(app.state, "market_master_statuses", {}, raising=False)

    asyncio.run(main._run_master_scan_cycle(app))

    response = TestClient(app).get("/api/admin/control")
    assert response.status_code == 200
    payload = response.json()
    expected_keys = {
        "araf",
        "aahil",
        "auto_indian",
        "auto_crypto",
        "manual_mother",
        "manual_father",
    }
    assert set(payload["master_statuses"]) == expected_keys
    assert set(payload["master_status_details"]) == expected_keys
    assert all(
        payload["master_status_details"][key]["status"] == "STANDBY"
        for key in ("araf", "auto_indian", "manual_mother")
    )
    assert all(
        payload["master_status_details"][key]["status"] == "ACTIVE"
        and payload["master_status_details"][key]["state"] == "LIVE"
        for key in ("aahil", "auto_crypto", "manual_father")
    )


def test_recent_master_status_is_retained_as_stale_after_scan_failure():
    from backend.app import main

    last_scan = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat()
    keys = main.MASTER_STATUS_MARKETS["CRYPTO"]
    app = SimpleNamespace(state=SimpleNamespace(
        market_master_statuses={
            key: {
                "status": "ACTIVE",
                "state": "LIVE",
                "eligible": True,
                "score": 92,
                "symbol": "BTCUSDT",
                "updated_at": last_scan,
                "last_scan_at": last_scan,
            }
            for key in keys
        }
    ))

    main._update_master_market_statuses(
        app,
        "CRYPTO",
        status="DEGRADED",
        state="FEED_LAG",
        updated_at=datetime.now(timezone.utc).isoformat(),
        detail="Transient timeout",
    )

    for key in keys:
        detail = app.state.market_master_statuses[key]
        assert detail["status"] == "ACTIVE"
        assert detail["state"] == "STALE"
        assert detail["eligible"] is True
        assert detail["last_scan_at"] == last_scan
    from backend.app.routers.ghost_admin import _master_control_status

    enabled_statuses, _ = _master_control_status(SimpleNamespace(app=app))
    assert all(enabled_statuses[key] is False for key in keys)


def test_master_market_scans_are_serialized(monkeypatch):
    from backend.app import main

    active_scans = 0
    max_active_scans = 0

    async def scan_once(_app, _market):
        nonlocal active_scans, max_active_scans
        active_scans += 1
        max_active_scans = max(max_active_scans, active_scans)
        await asyncio.sleep(0.01)
        active_scans -= 1

    monkeypatch.setattr(main, "_scan_master_market_once", scan_once)
    app = SimpleNamespace(state=SimpleNamespace())

    async def run():
        await asyncio.gather(
            main._scan_master_market(app, "CRYPTO"),
            main._scan_master_market(app, "INDIA"),
        )

    asyncio.run(run())
    assert max_active_scans == 1


def test_india_master_scan_requests_full_universe_without_limit(monkeypatch):
    from backend.app import main

    calls = []

    class Scanner:
        async def scan_india_tradingview(self, limit):
            calls.append(limit)
            return [{"symbol": "RELIANCE"}]

    class Shoonya:
        def __init__(self, **_kwargs):
            pass

        async def login(self):
            pass

        async def get_historical_candles(self, *_args, **_kwargs):
            return [{"close": 100.0} for _ in range(30)]

    app = SimpleNamespace(state=SimpleNamespace(
        universe_scanner=Scanner(),
        redis=None,
        cpu_executor=None,
        market_master_statuses={},
    ))
    monkeypatch.setattr(main, "get_india_market_status", lambda: {"is_open": True})
    monkeypatch.setattr(
        main,
        "get_settings",
        lambda: SimpleNamespace(
            shoonya_api_key="key",
            shoonya_user_id="user",
            shoonya_password="password",
            shoonya_totp_secret="secret",
        ),
    )
    monkeypatch.setattr(main, "ShoonyaAdapter", Shoonya)
    monkeypatch.setattr(main, "evaluate_market_masters", lambda *_args: {})
    monkeypatch.setattr(
        main,
        "run_cpu",
        lambda _executor, fn, *args: asyncio.sleep(0, result=fn(*args)),
    )
    monkeypatch.setattr(main, "_update_master_market_statuses", lambda *_args, **_kwargs: None)

    asyncio.run(main._scan_master_market(app, "INDIA"))

    assert calls == [None]


def test_crypto_master_scan_uses_coindcx_candles_when_universe_discovery_fails(monkeypatch):
    from backend.app import main

    calls = []

    class Scanner:
        async def scan_crypto(self, _limit):
            raise RuntimeError("Binance and fallback ticker providers unavailable")

        async def get_crypto_closed_candles(self, symbol, *, interval, limit):
            calls.append((symbol, interval, limit))
            return [{"close": 100.0} for _ in range(30)]

    app = SimpleNamespace(
        state=SimpleNamespace(
            universe_scanner=Scanner(),
            market_master_statuses={},
        )
    )
    monkeypatch.setattr(
        main,
        "evaluate_market_masters",
        lambda *_args: {
            "auditors": {
                name: {"eligible": True, "confluence_pct": 90}
                for name in ("Aahil", "Auto Crypto", "Manual Father")
            }
        },
    )

    asyncio.run(main._scan_master_market(app, "CRYPTO"))

    assert calls == [("BTCUSDT", "5m", 120)]
    assert {
        key: (status["status"], status["state"])
        for key, status in app.state.market_master_statuses.items()
    } == {
        key: ("ACTIVE", "LIVE")
        for key in ("aahil", "auto_crypto", "manual_father")
    }


@pytest.mark.parametrize(
    ("market", "masters", "automated"),
    [
        ("INDIA", ("Araf", "Auto Indian", "Manual Mother"), ("Araf", "Auto Indian")),
        ("CRYPTO", ("Aahil", "Auto Crypto", "Manual Father"), ("Aahil", "Auto Crypto")),
    ],
)
def test_market_audit_evaluates_only_the_relevant_three_masters(market, masters, automated):
    candles = [{"close": 100.0}]
    if market == "INDIA":
        with (
            patch("backend.app.services.master_auditors.compute_araf_confluence", return_value={
                "direction": "SELL", "confluence_pct": 96.0,
            }),
            patch("backend.app.services.master_auditors.auto_indian_evaluate", return_value={
                "direction": "SELL", "confluence_pct": 96.0, "auto_trade_eligible": True,
            }),
            patch("backend.app.services.master_auditors.manual_mother_evaluate", return_value={
                "direction": "SELL", "adjusted_score": 91.0, "manual_eligible": True,
            }),
        ):
            result = evaluate_market_masters(market, candles)
    else:
        with (
            patch("backend.app.services.master_auditors.compute_aahil_confluence", return_value={
                "direction": "SELL", "confluence_pct": 96.0,
            }),
            patch("backend.app.services.master_auditors.auto_crypto_evaluate", return_value={
                "direction": "SELL", "aahil_confluence": 96.0, "auto_trade_eligible": True,
            }),
            patch("backend.app.services.master_auditors.manual_father_evaluate", return_value={
                "direction": "SELL", "adjusted_score": 91.0, "father_eligible": True,
            }),
        ):
            result = evaluate_market_masters(market, candles)

    assert tuple(result["auditors"]) == masters
    assert tuple(result["automated_auditors"]) == automated


@pytest.mark.parametrize("market", ["INDIA", "CRYPTO"])
def test_opposite_95_percent_master_verdict_triggers_paper_exit(market):
    evaluation = {
        "auditors": {
            "Araf": {"direction": "SELL", "confluence_pct": REVERSAL_EXIT_CONFLUENCE},
            "Auto Indian": {"direction": "SELL", "confluence_pct": 95.0},
            "Aahil": {"direction": "SELL", "confluence_pct": 95.0},
            "Auto Crypto": {"direction": "SELL", "confluence_pct": 95.0},
            "Manual Mother": {"direction": "SELL", "confluence_pct": 100.0},
            "Manual Father": {"direction": "SELL", "confluence_pct": 100.0},
        },
        "automated_auditors": ["Araf", "Auto Indian"] if market == "INDIA" else ["Aahil", "Auto Crypto"],
    }

    result = reversal_exit_verdict("BUY", evaluation)

    assert result == {
        "verdict": "EXIT",
        "reason": "MASTER_AUDITOR_REVERSAL",
        "triggered_by": evaluation["automated_auditors"],
    }


def test_manual_master_verdict_alone_does_not_fire_automatic_exit():
    evaluation = {
        "auditors": {
            "Araf": {"direction": "BUY", "confluence_pct": 70.0},
            "Auto Indian": {"direction": "BUY", "confluence_pct": 70.0},
            "Manual Mother": {"direction": "SELL", "confluence_pct": 100.0},
        },
        "automated_auditors": ["Araf", "Auto Indian"],
    }

    assert reversal_exit_verdict("BUY", evaluation)["verdict"] == "HOLD"


def test_opposite_direction_below_95_does_not_fire_exit():
    evaluation = {
        "auditors": {
            "Araf": {"direction": "SELL", "confluence_pct": 94.99},
            "Auto Indian": {"direction": "BUY", "confluence_pct": 99.0},
        },
        "automated_auditors": ["Araf", "Auto Indian"],
    }

    assert reversal_exit_verdict("BUY", evaluation)["verdict"] == "HOLD"


def test_legacy_fixed_swarm_is_removed_from_runtime_and_health_ui():
    root = Path(__file__).resolve().parents[1]
    assert not (root / "backend" / "app" / "services" / "ai_swarm.py").exists()
    assert not (root / "backend" / "app" / "routers" / "ai_swarm.py").exists()
    for relative_path in (
        "backend/app/main.py",
        "backend/app/routers/automation.py",
        "backend/app/services/intraday_exit.py",
        "static/app.js",
        "static/admin-ghost-control.html",
    ):
        source = (root / relative_path).read_text(encoding="utf-8")
        assert "ai_swarm" not in source.lower()
        assert "100-agent" not in source.lower()


def test_fast_exit_api_rejects_all_live_broker_orders():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend.app.dependencies import current_subject
    from backend.app.routers.orders import router

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[current_subject] = lambda: "paper-user"
    with TestClient(app) as client:
        response = client.post(
            "/orders/fast-exit",
            json={
                "symbol": "BTCUSDT",
                "exchange": "COINDCX",
                "side": "SELL",
                "qty": 0.01,
                "mode": "LIVE",
                "position_id": "paper-position-1",
            },
        )

    assert response.status_code == 403
    assert "Live broker orders are disabled" in response.json()["detail"]
