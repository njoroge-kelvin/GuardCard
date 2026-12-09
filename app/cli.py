"""Operational commands.

python -m app.cli generate-keys
python -m app.cli create-admin EMAIL            (password via prompt or GUARDCARD_ADMIN_PASSWORD)
python -m app.cli rotate-keys [--batch-size N]  (re-wrap all data keys under the active key)
"""

import argparse
import asyncio
import base64
import getpass
import os
import secrets
import sys

from sqlalchemy import select

from app.core.security import hash_password
from app.db.session import AsyncSessionLocal
from app.models.enums import Role
from app.models.models import User
from app.services.key_rotation import rotate_keys


def generate_keys() -> None:
    print("# Add to your environment / secrets manager (never commit these):")
    print(f"JWT_KEYS=k1:{secrets.token_urlsafe(48)}")
    print("JWT_ACTIVE_KEY_ID=k1")
    print(f"ENCRYPTION_KEYS=v1:{base64.b64encode(os.urandom(32)).decode()}")
    print("ENCRYPTION_ACTIVE_KEY_ID=v1")
    print(f"FINGERPRINT_KEY={base64.b64encode(os.urandom(32)).decode()}")


async def create_admin(email: str, password: str) -> None:
    if len(password) < 12:
        sys.exit("Password must be at least 12 characters")
    async with AsyncSessionLocal() as db:
        existing = (
            await db.execute(select(User).where(User.email == email.lower()))
        ).scalar_one_or_none()
        if existing:
            sys.exit(f"User {email} already exists")
        db.add(
            User(
                email=email.lower(),
                hashed_password=hash_password(password),
                role=Role.ADMIN,
            )
        )
        await db.commit()
    print(f"Created admin {email}")


async def run_rotation(batch_size: int) -> None:
    counts = await rotate_keys(AsyncSessionLocal, batch_size)
    print(
        f"Re-wrapped {counts['card_tokens']} card token(s) and {counts['evidence']} evidence file(s)."
    )
    print(f"{counts['remaining_on_old_keys']} record(s) still reference an older key.")
    print(
        "Before removing an old key from ENCRYPTION_KEYS: (1) restart every running app instance so it\n"
        "wraps new data under the active key, (2) re-run this command and confirm it reports 0 remaining."
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generate-keys")
    p = sub.add_parser("create-admin")
    p.add_argument("email")
    p = sub.add_parser("rotate-keys")
    p.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args()

    if args.cmd == "generate-keys":
        generate_keys()
    if args.cmd == "create-admin":
        password = os.environ.get("GUARDCARD_ADMIN_PASSWORD") or getpass.getpass("Password: ")
        asyncio.run(create_admin(args.email, password))
    if args.cmd == "rotate-keys":
        asyncio.run(run_rotation(args.batch_size))


if __name__ == "__main__":
    main()
