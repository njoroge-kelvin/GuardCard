"""Evidence ingestion: validate, encrypt, store."""

import hashlib
import os
import re
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import Envelope, get_crypto
from app.models.enums import DisputeState, EvidenceCategory
from app.models.models import Dispute, Evidence, User
from app.services import malware_scan
from app.services.storage import get_storage


class EvidenceError(ValueError):
    """Client-correctable problem with an upload (maps to 4xx)."""

    def __init__(self, message: str, status_code: int = 422) -> None:
        super().__init__(message)
        self.status_code = status_code


# magic-number sniffing: never trust the client-declared Content-Type
_SIGNATURES: list[tuple[bytes, str]] = [
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"II*\x00", "image/tiff"),
    (b"MM\x00*", "image/tiff"),
]
_TEXT_EXTENSIONS = {".txt": "text/plain", ".csv": "text/csv", ".log": "text/plain"}


def sniff_content_type(data: bytes, filename: str) -> str | None:
    for magic, ctype in _SIGNATURES:
        if data.startswith(magic):
            return ctype
    ext = os.path.splitext(filename)[1].lower()
    if ext in _TEXT_EXTENSIONS and b"\x00" not in data:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            return None
        return _TEXT_EXTENSIONS[ext]
    return None


def clean_filename(name: str) -> str:
    base = os.path.basename(name.replace("\\", "/"))
    base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip()
    return (base or "upload")[:255]


def _aad(dispute_id: uuid.UUID, evidence_id: uuid.UUID) -> bytes:
    return f"evidence:{dispute_id}:{evidence_id}".encode()


async def add_evidence(
    db: AsyncSession,
    dispute: Dispute,
    user: User,
    category: EvidenceCategory,
    filename: str,
    data: bytes,
) -> Evidence:
    if dispute.state != DisputeState.OPEN:
        raise EvidenceError("Evidence can only be added while the dispute is open", 409)
    if not data:
        raise EvidenceError("File is empty")
    if len(data) > settings.EVIDENCE_MAX_FILE_BYTES:
        raise EvidenceError(f"File exceeds {settings.EVIDENCE_MAX_FILE_BYTES} bytes", 413)
    filename = clean_filename(filename)
    file_type = sniff_content_type(data, filename)
    if file_type is None:
        raise EvidenceError("Unsupported file type. Allowed: PDF, PNG, JPEG, TIFF, TXT, CSV")
    try:
        verdict = await malware_scan.scan(data)
    except malware_scan.ScannerUnavailable:
        raise EvidenceError("Malware scanning is unavailable; try again later", 503) from None
    if not verdict.clean:
        raise EvidenceError(f"File rejected by malware scan ({verdict.detail})")

    count = (
        await db.execute(
            select(func.count()).select_from(Evidence).where(Evidence.dispute_id == dispute.id)
        )
    ).scalar_one()
    if count >= settings.EVIDENCE_MAX_FILES_PER_DISPUTE:
        raise EvidenceError("Evidence file limit reached for this dispute", 409)

    digest = hashlib.sha256(data).hexdigest()
    evidence_id = uuid.uuid4()
    env = get_crypto().encrypt(data, _aad(dispute.id, evidence_id))
    storage_key = uuid.uuid4().hex
    storage = get_storage()
    await storage.put(storage_key, env.ciphertext)

    evidence = Evidence(
        id=evidence_id,
        dispute_id=dispute.id,
        uploaded_by=user.id,
        category=category,
        original_filename=filename,
        file_type=file_type,
        size_bytes=len(data),
        file_hash=digest,
        storage_key=storage_key,
        enc_key_id=env.key_id,
        enc_wrapped_dek=env.wrapped_dek,
        enc_nonce=env.nonce,
    )
    try:
        async with db.begin_nested():
            db.add(evidence)
    except IntegrityError:
        await storage.delete(storage_key)
        raise EvidenceError("This file has already been uploaded to the dispute", 409) from None
    return evidence


async def read_evidence(evidence: Evidence) -> bytes:
    ciphertext = await get_storage().get(evidence.storage_key)
    env = Envelope(evidence.enc_key_id, evidence.enc_wrapped_dek, evidence.enc_nonce, ciphertext)
    return get_crypto().decrypt(env, _aad(evidence.dispute_id, evidence.id))
