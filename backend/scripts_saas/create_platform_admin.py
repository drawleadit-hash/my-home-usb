"""
Make the first login for the platform admin panel (or set a new password).

    python scripts_saas/create_platform_admin.py you@example.com "Your Name"

It asks for the password, so the password is not kept in the command history.
Uses the database in backend/.env.
"""
import asyncio
import getpass
import os
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


async def main(email: str, name: str, password: str):
    from core.database import platform_db
    from core.platform import audit, now_iso, prepare_platform
    from routes.auth import hash_password

    if platform_db is None:
        sys.exit("SAAS_MODE is off in backend/.env")
    await prepare_platform()
    await platform_db.admins.update_one(
        {"email": email.strip().lower()},
        {"$set": {"name": name, "password_hash": hash_password(password), "is_active": True, "updated_at": now_iso()},
         "$setOnInsert": {"admin_id": f"adm_{uuid.uuid4().hex[:12]}", "created_at": now_iso()}},
        upsert=True)
    await audit("admin_login_created", email.strip().lower())
    print("Done. Sign in at /admin on the platform address.")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    secret = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Password (12 or more characters): ")
    if len(secret) < 12:
        sys.exit("Use 12 or more characters")
    asyncio.run(main(sys.argv[1], sys.argv[2], secret))
