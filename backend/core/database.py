"""
Database connection module - shared across all route files.

`db` is what every route imports. With SAAS_MODE off it is the one database in
DB_NAME, exactly as before. With SAAS_MODE on it is a stand-in that picks the
current company's database each time it is used (see core/tenancy.py).
"""
import os
from pathlib import Path
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorGridFSBucket
import logging

ROOT_DIR = Path(__file__).parent.parent
load_dotenv(ROOT_DIR / '.env')

from core.tenancy import SAAS_MODE, require_tenant  # noqa: E402  (needs .env loaded)

logger = logging.getLogger(__name__)

mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)


class _CompanyDatabase:
    """Forwards every use to the current company's database.

    Nothing is remembered between uses, so it cannot hold on to the wrong
    company. With no company set it raises NoCompanyError.
    """
    __slots__ = ()

    def __getattr__(self, name):
        return getattr(client[require_tenant().db_name], name)

    def __getitem__(self, name):
        return client[require_tenant().db_name][name]

    def __setattr__(self, name, value):
        raise AttributeError("the company database is read-only as an object")


class _CompanyFiles:
    """The same idea for GridFS file storage."""
    __slots__ = ()

    def __getattr__(self, name):
        return getattr(AsyncIOMotorGridFSBucket(client[require_tenant().db_name]), name)


if SAAS_MODE:
    # Companies, plans, invoices, platform admins. Never holds company business data.
    platform_db = client[os.environ.get('PLATFORM_DB_NAME', 'saas_platform')]
    db = _CompanyDatabase()
    fs = _CompanyFiles()
else:
    platform_db = None
    db = client[os.environ['DB_NAME']]
    # GridFS for file storage
    fs = AsyncIOMotorGridFSBucket(db)
