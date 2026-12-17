"""
Make a Pre-Sales company by hand, for a server without email (sign-up is closed there).

    cd backend && venv/bin/python -m presale.create_company "Company name" "Owner name" owner@example.com

Uses MONGO_URL from backend/.env. Prints a first password, shown once; the owner
must choose a new one when signing in.
"""
import argparse
import asyncio


async def run(args):
    from presale.mailer import clean_email
    from presale.accounts import create_company, easy_password, hashed, site_url
    from presale.store import platform, prepare_platform

    email = clean_email(args.email)
    await prepare_platform()
    if await platform.users.find_one({"email": email}):
        raise SystemExit("This email already has a Pre-Sales login")
    password = easy_password()
    await create_company(args.company, args.owner, email, "", await hashed(password), must_change=True)
    print(f"Company: {args.company}\nSign in: {site_url()}/login\nEmail: {email}\nFirst password: {password}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("company")
    parser.add_argument("owner")
    parser.add_argument("email")
    asyncio.run(run(parser.parse_args()))
