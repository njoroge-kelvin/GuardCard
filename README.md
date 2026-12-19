# GuardCard

GuardCard is a compliance-first RESTful API service that acts as a core dispute (chargeback) management system for merchants and payment gateways. It streamlines chargeback workflows while adhering to card-network rules and data-security practices.

Stack: **Python 3.11+ / FastAPI**, **PostgreSQL** (SQLAlchemy 2 async + Alembic), `cryptography` (AES-256-GCM), `bcrypt`.

---

## Quick start

```bash
cp .env.example .env
python -m app.cli generate-keys >> .env     # SECRET_KEY, ENCRYPTION_KEYS, FINGERPRINT_KEY (edit .env afterwards to tidy)
docker compose up --build                    # runs migrations, then the API on :8000
docker compose exec app python -m app.cli create-admin you@example.com
```

Interactive docs: <http://localhost:8000/docs>. Without Docker: `pip install -e ".[test]"`, point `DATABASE_URL` at Postgres, `alembic upgrade head`, `uvicorn app.main:app`.

Tests: `pytest` (SQLite, fast) or `TEST_DATABASE_URL=postgresql+asyncpg://... pytest` (also runs the row-locking concurrency test). The suite covers crypto, tokenizer, rules engine, state machine, CE 3.0, storage (local + S3 via moto) and every API flow.

## Workflow

```
POST /auth/register, /auth/login            merchant accounts (admins are created via the CLI only)
POST /cards/tokenize                        mock PAN -> token (PAN is encrypted, never returned)
POST /disputes                              open a dispute; network + reason code assigned automatically
PUT  /disputes/{id}/prior-transactions      history for Visa Compelling Evidence 3.0
POST /disputes/{id}/evidence                upload a file (multipart: category + file)
GET  /disputes/{id}/validation              dry-run pre-submission checks
POST /disputes/{id}/submit                  Open -> Under Review (validated first; 422 explains what is missing)
POST /disputes/{id}/accept                  merchant concedes: Open -> Lost
POST /disputes/{id}/resolve                 admin records the network decision: Under Review -> Won | Lost
GET  /reason-codes[?network=] , /reason-codes/resolve
```

Statuses are `open`, `under_review`, `won`, `lost`. `won`/`lost` are terminal; every transition is stored in an append-only event history and runs under a row lock, so concurrent conflicting requests cannot both succeed.

## Compliance implementation

### PCI DSS tokenization & storage
* **No plaintext PANs, anywhere.** `app/services/tokenizer.py` is the only module that touches a raw PAN. It validates (ASCII digits, Luhn, Visa/Mastercard brand, expiry), encrypts PAN + expiry, and returns a `tok_...` token. Stored in the clear: last 4 digits and brand only.
* **CVV/CVC is refused** (unknown fields are rejected), since sensitive authentication data must not be stored after authorisation.
* **Detokenization is not exposed over HTTP.** `tokenizer.detokenize()` exists for in-process use only.
* **PAN-safe errors/logs.** The 422 handler strips echoed input, `CardData.__repr__` hides the PAN, audit rows never carry card data.
* **Duplicate detection** via a keyed HMAC-SHA256 fingerprint (a bare hash of a PAN is brute-forceable). Re-submitting the same PAN returns the same token and refreshes its expiry.

### Cryptography & key management (`app/core/crypto.py`)
* **AES-256-GCM envelope encryption.** Each card and each evidence file gets its own random data key; the data key is wrapped by a versioned master key. Ciphertext is bound (AAD) to its record, so swapping ciphertext between rows fails to decrypt.
* **Rotation:** add a new key to `ENCRYPTION_KEYS`, set `ENCRYPTION_ACTIVE_KEY_ID`, restart instances, run `python -m app.cli rotate-keys` (re-wraps only the small data keys). Remove the old key only after restarting all instances and a re-run reports 0.
* **Fail-fast startup:** the app refuses to boot with missing/short keys, and in `production` also with wildcard CORS.
* Keys are loaded from the environment through a `KeyProvider` interface. **For production, implement that interface against a KMS/HSM** (AWS KMS, GCP KMS, Vault) so master keys never sit in process environment.
* Passwords: **bcrypt** (cost 12, SHA-256 pre-hash so long passphrases aren't truncated), constant-time-ish login that doesn't reveal which emails exist. Failed logins are audit-logged.

### Reason code rules engine (`app/services/reason_codes.py`)
Maps a network-agnostic `claim_type` plus the card's network to the official code, e.g. unauthorized card-absent -> **Visa 10.4 (Other Fraud - Card-Absent Environment)** / **Mastercard 4837 (No Cardholder Authorization)**. Twelve claim types are covered on both networks. The tables are plain data.

### Compelling evidence processor (`app/services/compelling_evidence.py`, `app/services/evidence.py`)
* Uploads are sniffed by magic bytes (PDF/PNG/JPEG/TIFF, plus TXT/CSV), size- and count-limited, de-duplicated by SHA-256, **encrypted before they reach storage** (local disk or S3), and stored under opaque keys.
* Before `submit`, a dispute needs either (a) a file in a category that supports its claim type, or (b) for **Visa 10.4**, satisfied **Compelling Evidence 3.0**: >= 2 prior undisputed transactions 120-365 days earlier, each matching the disputed one on >= 2 of IP / device ID / account ID / shipping address (one of them IP or device; shipping address too for physical goods).

## Things to verify before production use

* **Network rules are encoded from public documentation as best known, not from the licensed rulebooks.** Check the reason-code tables and the CE 3.0 thresholds (constants at the top of `compelling_evidence.py`) against the current Visa and Mastercard documentation. Mastercard has no formally named "CE 3.0", so Mastercard disputes get the documentary check only.
* **Evidence categories are merchant-declared.** The system verifies file type/size/integrity, not that a file proves what its category claims; a human reviewer decides that at "Under Review".
* **Network submission is not implemented.** `Under Review` is a local state, and the outcome is recorded by an admin through `/resolve`. Integrating with an acquirer/processor API is the natural next step.
* Add rate limiting (login, tokenize) and an upload size cap at your reverse proxy; chunked uploads without `Content-Length` are only capped there.
* This service handles cardholder data, so a real deployment also needs the surrounding PCI DSS controls (network segmentation, TLS termination, log retention, access reviews, and so on) that code alone can't provide.
