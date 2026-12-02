from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.app.dependencies import current_subject
from backend.app.routers import risk
from backend.app.services.risk import RiskGuardian


class _DisabledPersistence:
    enabled = False


def test_master_session_gets_memory_risk_state_when_persistence_is_unavailable():
    app = FastAPI()
    app.include_router(risk.router)
    app.state.database = _DisabledPersistence()
    app.state.redis = _DisabledPersistence()
    app.state.risk_guardian = RiskGuardian()
    app.dependency_overrides[current_subject] = lambda: "master-terminal"

    @app.middleware("http")
    async def attach_master_claims(request, call_next):
        request.state.auth_claims = {"role": "master"}
        return await call_next(request)

    with TestClient(app) as client:
        response = client.get("/risk/state")

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["hard_locked"] is False
    assert data["risk"]["is_hard_locked"] is False
    assert data["risk"]["max_daily_loss_amount"] > 0
    assert data["risk"]["max_weekly_loss_amount"] > 0
    assert data["persistence"] == "memory"
