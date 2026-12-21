# GuardCard

GuardCard is a compliance-first RESTful API service designed to act as a core dispute management system for modern merchants and payment gateways. It streamlines chargeback workflows while strictly adhering to card network rules and data security standards.

---

##  Core Features & Compliance Implementation

### PCI DSS Tokenization & Storage
* **Zero Plaintext PANs:** The system strictly forbids storing raw Primary Account Numbers (PANs).
* **Isolated Tokenizer Engine:** A dedicated module ingests mock PANs and returns secure tokens.
* **Cryptographic Security:** Cards are secured using AES-256 encryption alongside strict Key Management practices.

### Reason Code Rules Engine
* **Automated Mapping:** Maps incoming dispute claims to official card network regulatory codes.
* **Visa Support:** Identifies and assigns codes like **Visa 10.4 (Other Fraud)**.
* **Mastercard Support:** Identifies and assigns codes like **Mastercard 4837 (No Cardholder Authorization)**.

### Compelling Evidence Processor
* **Merchant Defense Workflows:** Allows users to upload critical evidence files (e.g., receipts, digital tracking logs).
* **Pre-Submission Validation:** Evaluates uploads against Mastercard and Visa **"Compelling Evidence 3.0"** requirements before submitting to the network.

---

### Technical Architecture

### Backend Stack Options
* **Node.js** (TypeScript)
* **Python** (FastAPI)
* **Java** (Spring Boot)

### Security & Cryptography
* **Data at Rest:** Native crypto libraries for robust AES-256 encryption.
* **Authentication:** Bcrypt for secure user password and credential hashing.

### Database Engine
* **Supported Systems:** PostgreSQL or MongoDB.
* **State Machine:** Tracks complete dispute life cycles across key states: `Open`, `Under Review`, `Won`, and `Lost`.

---

## Getting started

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
cp .env.example .env
python -m app.cli generate-keys        # paste the output into .env
docker compose up -d db
alembic upgrade head
python -m app.cli create-admin admin@example.com
uvicorn app.main:app --reload          # http://localhost:8000/docs
```

## Tests and checks

```bash
pytest                                  # SQLite, fast
TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/guardcard_test pytest   # PostgreSQL
ruff check . && ruff format --check . && mypy app
alembic check                           # models and migrations agree
python scripts/export_docs.py           # refresh docs/API.md and the Postman collection
```

## Layout

| Path | Contents |
| --- | --- |
| `app/core` | configuration, envelope encryption, passwords/JWT, logging, rate limiting, middleware |
| `app/models` | SQLAlchemy models and enums |
| `app/services` | tokenizer, reason-code engine, classifier, evidence handling and validation, state machine, key rotation |
| `app/api` | FastAPI routers (`/api/v1`) |
| `app/seed` | reference data (reason codes, mappings, evidence requirements) |
| `alembic/versions` | migrations: schema steps plus the reference-data seeds |

## Documentation

- [API reference](docs/API.md) and a [Postman collection](docs/guardcard.postman_collection.json)
- [Key management and rotation](docs/KEY_MANAGEMENT.md)
- [Transport security](docs/TRANSPORT_SECURITY.md)
- [Audit trail](docs/AUDIT.md)
- [PCI DSS mapping](docs/PCI_DSS_MAPPING.md)

## Verify before production

Reason codes, the category mapping and the Compelling Evidence 3.0 thresholds were encoded from public Visa and
Mastercard material. Have compliance check every row against the current licensed rulebooks. Card data is
encrypted with keys read from the environment; use a KMS/HSM-backed `KeyProvider` for production.
