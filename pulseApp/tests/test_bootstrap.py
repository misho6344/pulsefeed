from fastapi.testclient import TestClient

from app.bootstrap import BootstrapApp


def test_unknown_static_path_returns_404_not_error():
    # Without lifespan the inner app is not attached; static paths must still
    # answer cleanly, including for unknown files.
    client = TestClient(BootstrapApp(), raise_server_exceptions=True)
    r = client.get("/definitely-missing-file.js")
    assert r.status_code == 404


def test_dynamic_path_before_ready_returns_503():
    client = TestClient(BootstrapApp(), raise_server_exceptions=True)
    r = client.get("/healthz")
    assert r.status_code == 503 and r.json()["status"] == "initializing"
