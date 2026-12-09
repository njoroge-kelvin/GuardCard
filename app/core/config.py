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
    # JWT signing keys, comma-separated "key_id:secret" pairs (secret >= 32 chars). Tokens carry the
    # key id in their header, so rotation is: add a new key, make it active, remove the old one
    # after the longest token lifetime (refresh tokens) has passed.
    #   python -m app.cli generate-keys
    JWT_KEYS: str = ""
    JWT_ACTIVE_KEY_ID: str = ""
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    BCRYPT_ROUNDS: int = 12  # work factor; each +1 doubles the cost

    # --- Cryptography / key management -------------------------------------
    # Key-encryption keys (KEKs), comma-separated "key_id:base64(32 bytes)" pairs.
    # Old keys must stay listed until every record has been re-wrapped (see
    # `python -m app.cli rotate-keys` / POST /admin/rotate-keys). Generate one with:
    #   python -c "import os,base64; print('v1:' + base64.b64encode(os.urandom(32)).decode())"
    ENCRYPTION_KEYS: str = ""
    # Which key in ENCRYPTION_KEYS wraps newly created data keys.
    ENCRYPTION_ACTIVE_KEY_ID: str = ""
    # base64(32+ bytes) HMAC key for PAN fingerprints. Deliberately separate from the
    # encryption keys: it must never be derivable from, or used as, an encryption key.
    FINGERPRINT_KEY: str = ""

    # Days a merchant has to respond after a dispute is opened (network deadlines vary).
    DISPUTE_RESPONSE_DAYS: int = 30

    # --- Rate limiting (slowapi). Format: "<count>/<second|minute|hour|day>" -------------
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_LOGIN: str = "5/minute"
    RATE_LIMIT_TOKENIZE: str = "30/minute"
    RATE_LIMIT_DEFAULT: str = "120/minute"
    # "memory://" is per-process; use e.g. "redis://host:6379" when running more than one worker/instance.
    RATE_LIMIT_STORAGE_URI: str = "memory://"

    # --- Logging / headers -----------------------------------------------------------
    LOG_LEVEL: str = "INFO"
    # Send Strict-Transport-Security. None = on in production only (TLS is terminated upstream).
    HSTS_ENABLED: bool | None = None

    # --- Evidence storage --------------------------------------------------
    EVIDENCE_STORAGE_BACKEND: Literal["local", "s3"] = "local"
    EVIDENCE_LOCAL_DIR: str = "./data/evidence"
    EVIDENCE_S3_BUCKET: str = ""
    EVIDENCE_S3_PREFIX: str = "evidence/"
    EVIDENCE_S3_ENDPOINT_URL: str | None = None  # e.g. MinIO / localstack
    EVIDENCE_MAX_FILE_BYTES: int = 4 * 1024 * 1024  # per file
    EVIDENCE_MAX_FILES_PER_DISPUTE: int = 50
    # Malware scanning of uploads via ClamAV (clamd INSTREAM over TCP). When CLAMAV_HOST is unset only the
    # built-in checks (EICAR test signature) run. With CLAMAV_FAIL_CLOSED an unreachable scanner rejects uploads.
    CLAMAV_HOST: str | None = None
    CLAMAV_PORT: int = 3310
    CLAMAV_TIMEOUT_SECONDS: float = 10.0
    CLAMAV_FAIL_CLOSED: bool = True

    @property
    def cors_origins(self) -> list[str]:
        if self.BACKEND_CORS_ORIGINS == "*":
            return ["*"]
        return [origin.strip() for origin in self.BACKEND_CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def hsts_enabled(self) -> bool:
        return self.ENVIRONMENT == "production" if self.HSTS_ENABLED is None else self.HSTS_ENABLED


settings = Settings()
