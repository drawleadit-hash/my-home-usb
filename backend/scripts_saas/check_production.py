"""Validate a production environment without displaying secrets or changing data."""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dotenv import dotenv_values
from pymongo import MongoClient
from core.runtime_config import production_errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", required=True, type=Path)
    args = parser.parse_args()
    if not args.env_file.is_file():
        parser.error("Production environment file is missing")
    env = dotenv_values(args.env_file)
    if env.get("SAAS_MODE") != "true" or env.get("APP_ENV") != "production":
        parser.error("The release requires SAAS_MODE=true and APP_ENV=production")
    errors = production_errors(env)
    if errors:
        parser.error("; ".join(errors))
    try:
        with MongoClient(env["MONGO_URL"], serverSelectionTimeoutMS=5000) as client:
            client.admin.command("ping")
    except Exception:
        parser.error("Cannot reach MongoDB using the production configuration")
    print("Production configuration and MongoDB connection are ready.")


if __name__ == "__main__":
    main()
