"""Operational commands.

python -m app.cli generate-keys
python -m app.cli create-admin EMAIL            (password via prompt or GUARDCARD_ADMIN_PASSWORD)
python -m app.cli rotate-keys [--batch-size N]  (re-wrap all data keys under the active key)
"""

import argparse
import base64
import os


def generate_keys() -> None:
    print("# Add to your environment / secrets manager (never commit these):")
    print(f"ENCRYPTION_KEYS=v1:{base64.b64encode(os.urandom(32)).decode()}")
    print("ENCRYPTION_ACTIVE_KEY_ID=v1")
    print(f"FINGERPRINT_KEY={base64.b64encode(os.urandom(32)).decode()}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("generate-keys")
    args = parser.parse_args()

    if args.cmd == "generate-keys":
        generate_keys()


if __name__ == "__main__":
    main()
