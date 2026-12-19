from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    PROJECT_NAME: str = "GuardCard"
    API_V1_PREFIX: str = "/api/v1"
    ENVIRONMENT: Literal["development", "test", "production"] = "development"

    # Must use an async driver, e.g. postgresql+asyncpg://user:pass@host:5432/dbname
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/app"

    # Comma-separated list of allowed origins, e.g. "http://localhost:3000,https://example.com"
    BACKEND_CORS_ORIGINS: str = "*"

    # --- Auth -------------------------------------------------------------
    # HS256 signing key for access tokens. Generate: python -c "import secrets; print(secrets.token_urlsafe(48))"
    SECRET_KEY: str = ""
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30

    # --- Cryptography / key management -------------------------------------
    # Key-encryption keys (KEKs), comma-separated "key_id:base64(32 bytes)" pairs.
    # Old keys must stay listed until every record has been re-wrapped (see
    # `python -m app.cli rotate-keys`). Generate one with:
    #   python -c "import os,base64; print('v1:' + base64.b64encode(os.urandom(32)).decode())"
    ENCRYPTION_KEYS: str = ""
    # Which key in ENCRYPTION_KEYS wraps newly created data keys.
    ENCRYPTION_ACTIVE_KEY_ID: str = ""
    # base64(32+ bytes) HMAC key for PAN fingerprints. Deliberately separate from the
    # encryption keys: it must never be derivable from, or used as, an encryption key.
    FINGERPRINT_KEY: str = ""

    # Days a merchant has to respond after a dispute is opened (network deadlines vary).
    DISPUTE_RESPONSE_DAYS: int = 30

    # --- Evidence storage --------------------------------------------------
    EVIDENCE_STORAGE_BACKEND: Literal["local", "s3"] = "local"
    EVIDENCE_LOCAL_DIR: str = "./data/evidence"
    EVIDENCE_S3_BUCKET: str = ""
    EVIDENCE_S3_PREFIX: str = "evidence/"
    EVIDENCE_S3_ENDPOINT_URL: str | None = None  # e.g. MinIO / localstack
    EVIDENCE_MAX_FILE_BYTES: int = 4 * 1024 * 1024  # per file
    EVIDENCE_MAX_FILES_PER_DISPUTE: int = 50

    @property
    def cors_origins(self) -> list[str]:
        if self.BACKEND_CORS_ORIGINS == "*":
            return ["*"]
        return [origin.strip() for origin in self.BACKEND_CORS_ORIGINS.split(",") if origin.strip()]


settings = Settings()
