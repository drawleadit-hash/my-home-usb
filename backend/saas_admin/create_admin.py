"""
Make a Drawlead Super Admin login, or give an existing one a new password.

    cd backend && venv/bin/python -m saas_admin.create_admin admin@drawlead.com "Your name"

Uses MONGO_URL from backend/.env. With SAAS_ADMIN_PASSWORD set, that is the password and
it is not printed (used by the GitHub workflow saas-admin-login.yml). Otherwise a password
is made and printed once.
"""
import argparse
import asyncio
import os


async def run(args):
    from presale.accounts import check_password, easy_password
    from presale.mailer import clean_email
    from saas_admin.auth import hashed
    from saas_admin.store import db, new_id, now, prepare

    email = clean_email(args.email)
    given = os.environ.get("SAAS_ADMIN_PASSWORD", "")
    password = given or f"{easy_password()}-{easy_password()}"
    check_password(password)
    await prepare()
    found = await db.admins.find_one({"email": email})
    if found:
        await db.admins.update_one({"email": email}, {"$set": {"password_hash": await hashed(password), "is_active": True,
                                                               "name": args.name}})
        await db.sessions.delete_many({"admin_id": found["admin_id"]})
    else:
        await db.admins.insert_one({"admin_id": new_id("adm"), "email": email, "name": args.name, "is_active": True,
                                    "password_hash": await hashed(password), "created_at": now().isoformat()})
    print(f"Drawlead Super Admin {'password changed' if found else 'login made'}\nSign in: /saas-admin\nEmail: {email}\n"
          + ("Password: the one you set" if given else f"Password: {password}"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("email")
    parser.add_argument("name")
    asyncio.run(run(parser.parse_args()))
