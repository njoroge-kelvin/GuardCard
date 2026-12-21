import asyncio
import glob
import os
import pathlib

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models.models import Evidence
from app.services import malware_scan
from tests.conftest import PDF, open_dispute, upload


async def test_roundtrip_is_encrypted_at_rest_and_hash_is_recorded(client, merchant_h):
    import hashlib

    d = await open_dispute(client, merchant_h)
    secret = PDF + b"SENSITIVE-CUSTOMER-NAME-JANE-DOE"
    r = await upload(client, merchant_h, d["id"], "shipping_proof", "../../etc/passwd.pdf", secret)
    assert r.status_code == 201, r.text
    ev = r.json()
    assert ev["original_filename"] == "passwd.pdf" and ev["file_type"] == "application/pdf"
    assert (
        ev["file_hash"] == hashlib.sha256(secret).hexdigest()
        and ev["size_bytes"] == len(secret)
        and ev["uploaded_at"]
    )

    files = [
        f
        for f in glob.glob(os.path.join(settings.EVIDENCE_LOCAL_DIR, "**", "*"), recursive=True)
        if os.path.isfile(f)
    ]
    assert len(files) == 1
    assert b"SENSITIVE-CUSTOMER-NAME" not in pathlib.Path(files[0]).read_bytes()
    assert (os.stat(files[0]).st_mode & 0o077) == 0  # owner-only permissions

    dl = await client.get(f"/disputes/{d['id']}/evidence/{ev['id']}/download", headers=merchant_h)
    assert (
        dl.status_code == 200
        and dl.content == secret
        and dl.headers["content-disposition"].startswith("attachment")
    )
    assert (
        hashlib.sha256(dl.content).hexdigest() == ev["file_hash"]
    )  # integrity: what comes back is what went in


async def test_stored_metadata_row(client, merchant):
    user, h = merchant
    d = await open_dispute(client, h)
    ev = (await upload(client, h, d["id"], "receipt")).json()
    async with AsyncSessionLocal() as db:
        row = (await db.execute(select(Evidence))).scalar_one()
    assert (
        str(row.id) == ev["id"]
        and row.uploaded_by == user.id
        and len(row.storage_key) == 32
        and row.storage_key != row.original_filename
    )


async def test_access_control(client, merchant_h, other_h, admin_h):
    d = await open_dispute(client, merchant_h)
    ev = (await upload(client, merchant_h, d["id"])).json()
    assert (
        await client.get(f"/disputes/{d['id']}/evidence/{ev['id']}/download", headers=other_h)
    ).status_code == 404
    assert (await upload(client, other_h, d["id"])).status_code == 404
    assert (
        await client.get(f"/disputes/{d['id']}/evidence/{ev['id']}/download", headers=admin_h)
    ).status_code == 200


async def test_rejects_bad_files(client, merchant_h):
    did = (await open_dispute(client, merchant_h))["id"]
    assert (
        await upload(client, merchant_h, did, name="x.exe", data=b"MZ\x90\x00")
    ).status_code == 422
    assert (
        await upload(client, merchant_h, did, name="x.pdf", data=b"<html>not a pdf</html>")
    ).status_code == 422
    assert (await upload(client, merchant_h, did, data=b"")).status_code == 422
    assert (
        await upload(client, merchant_h, did, data=PDF + b"0" * settings.EVIDENCE_MAX_FILE_BYTES)
    ).status_code == 413
    assert (await upload(client, merchant_h, did, category="bogus")).status_code == 422
    assert (
        await upload(client, merchant_h, did, name="log.txt", data=b"GET /download 200\n")
    ).status_code == 201


async def test_oversized_request_is_rejected_before_parsing(client, merchant_h):
    did = (await open_dispute(client, merchant_h))["id"]
    big = b"%PDF-" + b"0" * (settings.EVIDENCE_MAX_FILE_BYTES + 200_000)
    assert (await upload(client, merchant_h, did, data=big)).status_code == 413


async def test_duplicates_and_post_submission_uploads_are_refused(client, merchant_h):
    did = (await open_dispute(client, merchant_h))["id"]
    assert (await upload(client, merchant_h, did)).status_code == 201
    assert (await upload(client, merchant_h, did)).status_code == 409
    assert len(glob.glob(os.path.join(settings.EVIDENCE_LOCAL_DIR, "**", "*"), recursive=True)) >= 1
    await client.patch(f"/disputes/{did}/state", json={"state": "under_review"}, headers=merchant_h)
    assert (await upload(client, merchant_h, did, data=PDF + b"x")).status_code == 409


async def test_per_dispute_file_limit(client, merchant_h, monkeypatch):
    monkeypatch.setattr(settings, "EVIDENCE_MAX_FILES_PER_DISPUTE", 2)
    did = (await open_dispute(client, merchant_h))["id"]
    codes = [
        (await upload(client, merchant_h, did, data=PDF + bytes([i]))).status_code for i in range(3)
    ]
    assert codes == [201, 201, 409]


# --- malware scanning ---------------------------------------------------------------------------------------
async def test_eicar_test_file_is_rejected(client, merchant_h):
    did = (await open_dispute(client, merchant_h))["id"]
    r = await upload(client, merchant_h, did, name="a.txt", data=malware_scan.EICAR)
    assert r.status_code == 422 and "malware" in r.json()["detail"]
    assert not [
        f
        for f in glob.glob(os.path.join(settings.EVIDENCE_LOCAL_DIR, "**", "*"), recursive=True)
        if os.path.isfile(f)
    ]


async def _fake_clamd(reply: bytes, received: list):
    async def handle(reader, writer):
        assert await reader.readexactly(10) == b"zINSTREAM\0"
        body = b""
        while True:
            size = int.from_bytes(await reader.readexactly(4), "big")
            if size == 0:
                break
            body += await reader.readexactly(size)
        received.append(body)
        writer.write(reply)
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


async def test_clamav_clean_infected_and_unreachable(client, merchant_h, monkeypatch):
    did = (await open_dispute(client, merchant_h))["id"]
    monkeypatch.setattr(settings, "CLAMAV_HOST", "127.0.0.1")

    got: list = []
    server, port = await _fake_clamd(b"stream: OK\0", got)
    monkeypatch.setattr(settings, "CLAMAV_PORT", port)
    async with server:
        assert (await upload(client, merchant_h, did, data=PDF + b"clean")).status_code == 201
    assert got == [PDF + b"clean"]  # the exact bytes were streamed to the scanner

    server, port = await _fake_clamd(b"stream: Win.Test.Malware-1 FOUND\0", [])
    monkeypatch.setattr(settings, "CLAMAV_PORT", port)
    async with server:
        r = await upload(client, merchant_h, did, data=PDF + b"dirty")
    assert r.status_code == 422 and "Win.Test.Malware-1" in r.json()["detail"]

    monkeypatch.setattr(settings, "CLAMAV_PORT", 1)  # nothing listening
    assert (
        await upload(client, merchant_h, did, data=PDF + b"x")
    ).status_code == 503  # fail closed
    monkeypatch.setattr(settings, "CLAMAV_FAIL_CLOSED", False)
    assert (
        await upload(client, merchant_h, did, data=PDF + b"x")
    ).status_code == 201  # fail open when configured


@pytest.mark.parametrize("bad", ["../../etc/passwd", "con\x00trol.pdf", "a\\b\\c.pdf"])
async def test_filenames_are_sanitised(client, merchant_h, bad):
    did = (await open_dispute(client, merchant_h))["id"]
    r = await upload(client, merchant_h, did, name=bad, data=PDF + bad.encode())
    assert (
        r.status_code == 201
        and "/" not in r.json()["original_filename"]
        and "\\" not in r.json()["original_filename"]
    )
    assert "\x00" not in r.json()["original_filename"]
