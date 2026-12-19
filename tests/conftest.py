import base64
import os
import shutil
import tempfile
import uuid

# --- environment must be set BEFORE importing anything from `app` --------------------
_tmp = tempfile.mkdtemp(prefix="guardcard-test-")
os.environ.update(
    ENVIRONMENT="test",
    DATABASE_URL=os.environ.get("TEST_DATABASE_URL", f"sqlite+aiosqlite:///{_tmp}/test.db"),
    SECRET_KEY="test-secret-key-test-secret-key-test-secret",
    ENCRYPTION_KEYS="v1:" + base64.b64encode(b"\x01" * 32).decode(),
    ENCRYPTION_ACTIVE_KEY_ID="v1",
    FINGERPRINT_KEY=base64.b64encode(b"\x02" * 32).decode(),
    EVIDENCE_LOCAL_DIR=f"{_tmp}/evidence",
    EVIDENCE_MAX_FILE_BYTES="100000",
    BACKEND_CORS_ORIGINS="http://localhost",
)

import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402

from app.core.security import create_access_token, hash_password  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import AsyncSessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.enums import Role  # noqa: E402
from app.models.models import User  # noqa: E402

PASSWORD = "correct horse battery staple"
VISA_PAN = "4111 1111 1111 1111"
MC_PAN = "5555555555554444"
PDF = b"%PDF-1.4\n%fake receipt\n"


@pytest_asyncio.fixture(autouse=True)
async def _db():
    shutil.rmtree(os.environ["EVIDENCE_LOCAL_DIR"], ignore_errors=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield


@pytest_asyncio.fixture
async def client():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test/api/v1") as c:
        yield c


async def make_user(email: str, role: Role = Role.MERCHANT) -> tuple[User, dict]:
    async with AsyncSessionLocal() as db:
        user = User(id=uuid.uuid4(), email=email, hashed_password=hash_password(PASSWORD), role=role)
        db.add(user)
        await db.commit()
        await db.refresh(user)
    token = create_access_token(str(user.id), role.value)
    return user, {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def merchant():
    return await make_user("merchant@example.com")


@pytest_asyncio.fixture
async def merchant_h(merchant):
    return merchant[1]


@pytest_asyncio.fixture
async def other_h():
    return (await make_user("other@example.com"))[1]


@pytest_asyncio.fixture
async def admin_h():
    return (await make_user("admin@example.com", Role.ADMIN))[1]


async def tokenize(client, headers, pan=VISA_PAN, month=12, year=2099) -> str:
    r = await client.post("/cards/tokenize", json={"pan": pan, "exp_month": month, "exp_year": year}, headers=headers)
    assert r.status_code in (200, 201), r.text
    return r.json()["token"]


def dispute_body(token: str, **over) -> dict:
    body = {
        "card_token": token,
        "transaction_id": "txn_1001",
        "transaction_date": "2026-06-01",
        "amount_minor": 12500,
        "currency": "usd",
        "claim_type": "goods_not_received",
        "description": "Customer says the parcel never arrived",
    }
    body.update(over)
    return body


async def open_dispute(client, headers, pan=VISA_PAN, **over) -> dict:
    token = await tokenize(client, headers, pan)
    r = await client.post("/disputes", json=dispute_body(token, **over), headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def pdf() -> bytes:
    return PDF
