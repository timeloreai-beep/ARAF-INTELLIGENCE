from fastapi.testclient import TestClient

from backend.app.main import app


def test_fastapi_serves_frontend_without_exposing_env_file():
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert client.get("/app.js").status_code == 200
    assert client.get("/style.css").status_code == 200
    assert client.get("/engines.js").status_code == 200
    assert client.get("/health").status_code == 200
    health_page = client.get("/health")
    assert health_page.json()["status"] == "healthy"
    assert "araf-intelligence" in health_page.text.lower()
    assert client.get("/.env").status_code == 404


def test_fastapi_serves_terminal_files_from_static_directory():
    client = TestClient(app)

    assert "ARAF INTELLIGENCE" in client.get("/").text
    assert "HARDENED INSTITUTIONAL ENGINE" in client.get("/app.js").text
    assert "araf-api-base" in client.get("/").text


def test_ghost_admin_is_served_locally_with_master_statuses():
    response = TestClient(app).get("/admin-ghost-control")

    assert response.status_code == 200
    assert "Master AI Auditors" in response.text
    assert all(
        f'id="master-{status}"' in response.text
        for status in (
            "araf",
            "aahil",
            "auto-indian",
            "auto-crypto",
            "manual-mother",
            "manual-father",
        )
    )
    assert "workers.dev" not in response.text

