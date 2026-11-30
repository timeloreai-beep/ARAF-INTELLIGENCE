from backend.app.main import app


def test_legacy_worker_proxy_is_retired():
    assert "/legacy" not in app.openapi()["paths"]
