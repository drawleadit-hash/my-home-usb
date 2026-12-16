from types import SimpleNamespace
from unittest.mock import AsyncMock


def test_health_reports_the_running_release(world, monkeypatch):
    monkeypatch.setenv("APP_RELEASE", "release-under-test")
    response = world.platform.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "release": "release-under-test"}


def test_database_failure_makes_the_release_unready(world, monkeypatch):
    import server
    failed = AsyncMock(side_effect=ConnectionError("private database connection details"))
    monkeypatch.setattr(server, "client", SimpleNamespace(admin=SimpleNamespace(command=failed)))
    response = world.platform.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}
