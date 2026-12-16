"""Run the built HR SaaS locally without changing backend/.env."""
import argparse
import os
from pathlib import Path
import secrets
import socket
import sys

BACKEND = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--mongo-port", type=int, default=27018)
    parser.add_argument("--check", action="store_true", help="Check prerequisites without starting the server")
    args = parser.parse_args()
    if not all(1 <= port <= 65535 for port in (args.port, args.mongo_port)):
        parser.error("Ports must be between 1 and 65535")
    build = BACKEND.parent / "frontend" / "build-saas"
    if not (build / "index.html").is_file():
        parser.error("Build the web app first: cd frontend; npm run build:saas")

    from pymongo import MongoClient
    from pymongo.errors import PyMongoError

    mongo_url = f"mongodb://127.0.0.1:{args.mongo_port}"
    try:
        with MongoClient(mongo_url, serverSelectionTimeoutMS=3000) as client:
            client.admin.command("ping")
    except PyMongoError:
        parser.error(f"Start a local MongoDB on port {args.mongo_port}, or pass --mongo-port")
    if args.check:
        print("Ready: SaaS build found and local MongoDB is reachable.")
        return

    try:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", args.port))
    except OSError:
        parser.error(f"Port {args.port} is unavailable; choose another --port")

    state = BACKEND / ".saas-local"
    state.mkdir(exist_ok=True)
    key_file = state / "secret.key"
    try:
        with key_file.open("x", encoding="utf-8") as handle:
            handle.write(secrets.token_urlsafe(48))
    except FileExistsError:
        pass
    # Override inherited deployment settings before importing any application code.
    os.environ.update({
        "SAAS_MODE": "true", "APP_ENV": "development", "DEMO_MODE": "false",
        "MONGO_URL": mongo_url, "DB_NAME": "hr_local_unused",
        "PLATFORM_DB_NAME": "hr_local_platform", "SAAS_BASE_DOMAIN": "localhost",
        "SAAS_URL_SCHEME": "http", "SAAS_URL_PORT": str(args.port),
        "SECRET_KEY": key_file.read_text(encoding="utf-8").strip(), "JWT_SECRET": "",
        "WEB_BUILD_DIR": str(build), "LOCAL_UPLOAD_DIR": str(state / "uploads"),
        "MAIL_OUTBOX_DIR": str(state / "mail"), "PAYMENT_PROVIDER": "fake",
        "RESEND_API_KEY": "", "ALLOW_LIVE_PAYMENTS": "false",
    })
    sys.path.insert(0, str(BACKEND))
    import uvicorn

    print(f"HR SaaS: http://localhost:{args.port}", flush=True)
    print(f"Verification emails: {state / 'mail'}", flush=True)
    uvicorn.run("server:app", host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
