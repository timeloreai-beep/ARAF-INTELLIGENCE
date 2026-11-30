import asyncio
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

import pytest

from backend.app.services.master_auditors import (
    REVERSAL_EXIT_CONFLUENCE,
    evaluate_market_masters,
    reversal_exit_verdict,
)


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
