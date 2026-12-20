import base64
import os
import tempfile

# --- environment must be set BEFORE importing anything from `app` --------------------
_tmp = tempfile.mkdtemp(prefix="guardcard-test-")
os.environ.update(
    ENVIRONMENT="test",
    DATABASE_URL=os.environ.get("TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{_tmp}/test.db",
    BCRYPT_ROUNDS="4",  # fast hashes in tests; production default is 12
    ENCRYPTION_KEYS="v1:" + base64.b64encode(b"\x01" * 32).decode(),
    ENCRYPTION_ACTIVE_KEY_ID="v1",
    FINGERPRINT_KEY=base64.b64encode(b"\x02" * 32).decode(),
    BACKEND_CORS_ORIGINS="http://localhost",
)

import pytest_asyncio

from app.db.base import Base
from app.db.session import AsyncSessionLocal, engine

PASSWORD = "correct horse battery staple"


@pytest_asyncio.fixture(autouse=True)
async def _db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as db:
        await db.commit()
    yield
