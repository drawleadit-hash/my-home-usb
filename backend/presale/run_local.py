"""
Runs Pre-Sales on this computer, with the built web app, on one port.

    cd frontend && npm run build
    cd ../backend && venv/Scripts/python -m presale.run_local --mongo-port 27018

It needs a MongoDB on this computer and uses its own local databases. Nothing in
backend/.env is used, so it cannot reach the live database. Emails are saved as files.
"""
import argparse
import os
import secrets
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
BUILD = BACKEND.parent / "frontend" / "build"


def set_environment(port: int, mongo_port: int) -> Path:
    """Local values for everything, set before any application code is imported."""
    state = BACKEND / ".presale-local"
    state.mkdir(exist_ok=True)
    key = state / "secret.key"
    if not key.exists():
        key.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    os.environ.update({
        "APP_ENV": "development", "DEMO_MODE": "false", "MONGO_URL": f"mongodb://127.0.0.1:{mongo_port}",
        "DB_NAME": "presale_local_erp", "PRESALE_DB_NAME": "presale_local", "SAAS_ADMIN_DB_NAME": "saas_admin_local",
        "ERP_COMPANIES_DB_NAME": "erp_local_companies", "COMPANY_SIGNUP_OPEN": "true", "PRESALE_SIGNUP_OPEN": "true",
        "CRE_DB_NAME": "cre_local", "CRE_PUBLIC_URL": f"http://localhost:{port}/client-relations",
        "PRESALE_PUBLIC_URL": f"http://localhost:{port}/pre-sale",
        "SECRET_KEY": key.read_text(encoding="utf-8"), "JWT_SECRET": "", "LOCAL_UPLOAD_DIR": str(state / "uploads"),
        "MAIL_OUTBOX_DIR": str(state / "mail"), "RESEND_API_KEY": "", "EMERGENT_LLM_KEY": "", "CORS_ORIGINS": f"http://localhost:{port}"})
    return state


def web_app():
    """The real server, plus the built web app. Loaded by uvicorn inside its event loop, as on the live server."""
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles
    from server import app

    app.mount("/static", StaticFiles(directory=BUILD / "static"))

    @app.get("/{path:path}", include_in_schema=False)
    async def page(path: str):
        return FileResponse(BUILD / "index.html", headers={"Cache-Control": "no-cache"})

    return app


def main():
    parser = argparse.ArgumentParser(description="Run Pre-Sales on this computer")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--mongo-port", type=int, default=27018)
    args = parser.parse_args()
    if not (BUILD / "index.html").is_file():
        parser.error("Build the web app first: cd frontend, then npm run build")
    state = set_environment(args.port, args.mongo_port)
    sys.path.insert(0, str(BACKEND))

    import uvicorn

    print(f"Pre-Sales: http://localhost:{args.port}/pre-sale   Client Relations: http://localhost:{args.port}/client-relations   "
          f"Emails: {state / 'mail'}", flush=True)
    uvicorn.run("presale.run_local:web_app", factory=True, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
