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


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generate-keys")
    p = sub.add_parser("create-admin")
    p.add_argument("email")
    args = parser.parse_args()

    if args.cmd == "generate-keys":
        generate_keys()
    if args.cmd == "create-admin":
        password = os.environ.get("GUARDCARD_ADMIN_PASSWORD") or getpass.getpass("Password: ")
        asyncio.run(create_admin(args.email, password))


if __name__ == "__main__":
    main()
