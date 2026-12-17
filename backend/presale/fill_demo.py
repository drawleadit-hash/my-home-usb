"""
Fills a demo company with sample leads, quotations and deals (see demo_data.py).

    cd backend && venv/bin/python -m presale.fill_demo demo@example.com

The email is the login of its Business Owner. Only for a company with "demo" in its
name that has no leads yet. Uses MONGO_URL from backend/.env.
"""
import argparse
import asyncio


async def run(email: str):
    # Loaded here, because the database connection belongs to the running loop.
    from presale.demo_data import NotPossible, fill
    try:
        made = await fill(email)
    except NotPossible as e:
        raise SystemExit(str(e))
    print(f"Added {made['leads']} sample leads and {len(made['people'])} people. Their password is the one of the Business Owner:")
    for name, role, login in made["people"]:
        print(f"  {role}: {login} ({name})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("email")
    asyncio.run(run(parser.parse_args().email))
