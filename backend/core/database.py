"""
Database connection module - shared across all route files

`db` and `fs` are the database of the company this request works for. A company that
signed up at /login/signup has a database of its own; without one it is the ERP's own
database (DB_NAME). The company is chosen once per request, from the login or the link
(core/companies.py), so route files use `db` as if there were only one company.

Never open a second connection or keep `db.some_collection` in a module-level variable:
that would always be the ERP's own database.
"""
import os
from contextvars import ContextVar
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorGridFSBucket
import logging

ROOT_DIR = Path(__file__).parent.parent
load_dotenv(ROOT_DIR / '.env')

logger = logging.getLogger(__name__)

mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)

# The ERP's own database, whoever is asking. Use `db` unless the data belongs to the site itself.
main_db = client[os.environ['DB_NAME']]

# The company of this request (its record in core/companies.py). None: the ERP's own database.
# Tasks and threads started by a request inherit it.
current_company: ContextVar[Optional[dict]] = ContextVar("current_company", default=None)


def _database():
    company = current_company.get()
    return client[company["db_name"]] if company else main_db


class CompanyDatabase:
    """Looks like a Motor database; every use goes to the database of the current company."""

    def __getitem__(self, name):
        if name == "users":  # keeps the list of who signs in where up to date
            from core.companies import Users
            return Users(_database()["users"])
        return _database()[name]

    def __getattr__(self, name):
        if name == "users":
            return self["users"]
        return getattr(_database(), name)

    def __bool__(self):
        raise NotImplementedError("Compare the database with None instead")


class CompanyFiles:
    """GridFS file storage of the current company."""

    def __getattr__(self, name):
        return getattr(AsyncIOMotorGridFSBucket(_database()), name)


db = CompanyDatabase()
fs = CompanyFiles()
