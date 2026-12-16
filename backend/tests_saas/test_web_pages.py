from fastapi import FastAPI
from starlette.testclient import TestClient

from core.web_pages import add_web_pages


def test_web_routes_and_missing_assets(tmp_path):
    (tmp_path / "index.html").write_text("<html>HR app</html>", encoding="utf-8")
    static = tmp_path / "static"
    static.mkdir()
    (static / "app.js").write_text("console.log('HR');", encoding="utf-8")
    app = FastAPI()
    add_web_pages(app, str(tmp_path))
    with TestClient(app) as client:
        page = client.get("/hr/employees")
        assert page.status_code == 200
        assert "HR app" in page.text
        assert page.headers["cache-control"] == "no-cache"
        assert client.get("/index.html").status_code == 200
        assert client.get("/static/app.js").headers["cache-control"].endswith("immutable")
        assert client.get("/static/missing.js").status_code == 404
        assert client.get("/missing.png").status_code == 404
        assert client.get("/api/missing").status_code == 404
        assert client.post("/hr/employees").status_code == 405
        assert client.head("/hr/employees").content == b""
