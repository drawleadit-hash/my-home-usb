"""
Make a Pre-Sales company by hand, for a server without email (sign-up is closed there).

    cd backend && venv/bin/python -m presale.create_company "Company name" "Owner name" owner@example.com

Uses MONGO_URL from backend/.env. Prints a first password, shown once; the owner
must choose a new one when signing in. When PRESALE_FIRST_PASSWORD is set, that is the
password: it is not printed and can be kept (used by the GitHub workflow presale-company.yml).
"""
import argparse
import asyncio
import os


async def run(args):
    from presale.mailer import clean_email
    from presale.accounts import check_password, create_company, easy_password, hashed, site_url
    from presale.store import platform, prepare_platform

    email = clean_email(args.email)
    await prepare_platform()
    if await platform.users.find_one({"email": email}):
        raise SystemExit("This email already has a Pre-Sales login")
    given = os.environ.get("PRESALE_FIRST_PASSWORD", "")
    password = given or easy_password()
    check_password(password)
    company = await create_company(args.company, args.owner, email, "", await hashed(password), must_change=not given)
    # The owner sets up the workspace at the first sign-in (workspace.py).
    await platform.companies.update_one({"company_id": company["company_id"]}, {"$set": {"setup_open": True}})
    print(f"Company: {args.company}\nSign in: {site_url()}/login\nEmail: {email}\n"
          + ("Password: the one you set" if given else f"First password: {password}"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("company")
    parser.add_argument("owner")
    parser.add_argument("email")
    asyncio.run(run(parser.parse_args()))
