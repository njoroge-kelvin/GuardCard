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

```mermaid
%% GuardCard - System Architecture
flowchart TD

subgraph group_api["API and access"]
  node_api_app["API application<br/>[main.py]"]
  node_api_router["API router<br/>[router.py]"]
  node_auth_api["Authentication API<br/>[auth.py]"]
  node_dispute_api["Disputes API<br/>[disputes.py]"]
  node_reason_api["Reason-code API<br/>[reason_codes.py]"]
  node_token_api["Token API<br/>[tokens.py]"]
  node_admin_api["Admin API<br/>[admin.py]"]
  node_access_deps["Auth and access<br/>[deps.py]"]
end

subgraph group_disputes["Dispute workflows"]
  node_claim_classifier["Claim classifier"]
  node_reason_engine["Reason-code engine"]
  node_evidence_workflow["Evidence handling<br/>[evidence.py]"]
  node_evidence_validation["Evidence validator"]
  node_state_machine["Dispute lifecycle<br/>[state_machine.py]"]
  node_evidence_storage["Evidence storage<br/>[storage.py]"]
  node_malware_scan["Malware scanning<br/>[malware_scan.py]"]
end

subgraph group_security["Security services"]
  node_tokenizer["Card tokenizer"]
  node_crypto["Envelope crypto<br/>[crypto.py]"]
  node_key_rotation["Key rotation<br/>[key_rotation.py]"]
  node_security_core["Password and JWT<br/>[security.py]"]
  node_config["Configuration<br/>[config.py]"]
end

subgraph group_data["Persistence and records"]
  node_audit["Audit trail<br/>[audit.py]"]
  node_schemas["API schemas<br/>[schemas.py]"]
  node_models["Domain records<br/>[models.py]"]
  node_enums["Domain enums<br/>[enums.py]"]
  node_db_session["Database sessions<br/>[session.py]"]
  node_reference_data["Network reference data<br/>[reference_data.py]"]
end

node_merchant(("Merchant"))
node_database[("Relational database")]

node_merchant -->|"uses API"| node_api_app
node_api_app -->|"mounts routes"| node_api_router
node_api_router -->|"registers"| node_auth_api
node_api_router -->|"registers"| node_dispute_api
node_api_router -->|"registers"| node_reason_api
node_api_router -->|"registers"| node_token_api
node_api_router -->|"registers"| node_admin_api
node_auth_api -->|"verifies credentials"| node_security_core
node_auth_api -->|"records actions"| node_audit
node_access_deps -->|"decodes tokens"| node_security_core
node_access_deps -->|"requests session"| node_db_session
node_dispute_api -->|"classifies claims"| node_claim_classifier
node_dispute_api -->|"resolves codes"| node_reason_engine
node_dispute_api -->|"handles evidence"| node_evidence_workflow
node_dispute_api -->|"validates evidence"| node_evidence_validation
node_dispute_api -->|"changes state"| node_state_machine
node_dispute_api -->|"uses card tokens"| node_tokenizer
node_evidence_workflow -->|"stores files"| node_evidence_storage
node_evidence_workflow -->|"scans uploads"| node_malware_scan
node_state_machine -->|"checks requirements"| node_evidence_validation
node_token_api -->|"tokenizes cards"| node_tokenizer
node_tokenizer -->|"encrypts card data"| node_crypto
node_admin_api -->|"rotates keys"| node_key_rotation
node_key_rotation -->|"rewraps keys"| node_crypto
node_reason_api -->|"queries codes"| node_reason_engine
node_reason_engine -->|"queries mappings"| node_models
node_evidence_validation -->|"reads requirements"| node_models
node_dispute_api -->|"records actions"| node_audit
node_tokenizer -->|"records token events"| node_audit
node_db_session -->|"opens sessions"| node_database
node_reference_data -->|"defines seeded records"| node_models
node_dispute_api -->|"uses request models"| node_schemas

click node_api_app "https://github.com/njoroge-kelvin/guardcard/blob/main/app/main.py"
click node_api_router "https://github.com/njoroge-kelvin/guardcard/blob/main/app/api/router.py"
click node_auth_api "https://github.com/njoroge-kelvin/guardcard/blob/main/app/api/endpoints/auth.py"
click node_dispute_api "https://github.com/njoroge-kelvin/guardcard/blob/main/app/api/endpoints/disputes.py"
click node_reason_api "https://github.com/njoroge-kelvin/guardcard/blob/main/app/api/endpoints/reason_codes.py"
click node_token_api "https://github.com/njoroge-kelvin/guardcard/blob/main/app/api/endpoints/tokens.py"
click node_admin_api "https://github.com/njoroge-kelvin/guardcard/blob/main/app/api/endpoints/admin.py"
click node_access_deps "https://github.com/njoroge-kelvin/guardcard/blob/main/app/api/deps.py"
click node_claim_classifier "https://github.com/njoroge-kelvin/guardcard/blob/main/app/services/dispute_classifier.py"
click node_reason_engine "https://github.com/njoroge-kelvin/guardcard/blob/main/app/services/reason_code_engine.py"
click node_evidence_workflow "https://github.com/njoroge-kelvin/guardcard/blob/main/app/services/evidence.py"
click node_evidence_validation "https://github.com/njoroge-kelvin/guardcard/blob/main/app/services/evidence_validator.py"
click node_state_machine "https://github.com/njoroge-kelvin/guardcard/blob/main/app/services/state_machine.py"
click node_evidence_storage "https://github.com/njoroge-kelvin/guardcard/blob/main/app/services/storage.py"
click node_malware_scan "https://github.com/njoroge-kelvin/guardcard/blob/main/app/services/malware_scan.py"
click node_tokenizer "https://github.com/njoroge-kelvin/guardcard/blob/main/app/services/tokenizer_engine.py"
click node_crypto "https://github.com/njoroge-kelvin/guardcard/blob/main/app/core/crypto.py"
click node_key_rotation "https://github.com/njoroge-kelvin/guardcard/blob/main/app/services/key_rotation.py"
click node_security_core "https://github.com/njoroge-kelvin/guardcard/blob/main/app/core/security.py"
click node_config "https://github.com/njoroge-kelvin/guardcard/blob/main/app/core/config.py"
click node_audit "https://github.com/njoroge-kelvin/guardcard/blob/main/app/services/audit.py"
click node_schemas "https://github.com/njoroge-kelvin/guardcard/blob/main/app/schemas/schemas.py"
click node_models "https://github.com/njoroge-kelvin/guardcard/blob/main/app/models/models.py"
click node_enums "https://github.com/njoroge-kelvin/guardcard/blob/main/app/models/enums.py"
click node_db_session "https://github.com/njoroge-kelvin/guardcard/blob/main/app/db/session.py"
click node_reference_data "https://github.com/njoroge-kelvin/guardcard/blob/main/app/seed/reference_data.py"

classDef toneNeutral fill:#f8fafc,stroke:#334155,stroke-width:1.5px,color:#0f172a
classDef toneBlue fill:#dbeafe,stroke:#2563eb,stroke-width:1.5px,color:#172554
classDef toneAmber fill:#fef3c7,stroke:#d97706,stroke-width:1.5px,color:#78350f
classDef toneMint fill:#dcfce7,stroke:#16a34a,stroke-width:1.5px,color:#14532d
classDef toneRose fill:#ffe4e6,stroke:#e11d48,stroke-width:1.5px,color:#881337
classDef toneIndigo fill:#e0e7ff,stroke:#4f46e5,stroke-width:1.5px,color:#312e81
classDef toneTeal fill:#ccfbf1,stroke:#0f766e,stroke-width:1.5px,color:#134e4a

class node_api_app,node_api_router,node_auth_api,node_dispute_api,node_reason_api,node_token_api,node_admin_api,node_access_deps toneBlue
class node_claim_classifier,node_reason_engine,node_evidence_workflow,node_evidence_validation,node_state_machine,node_evidence_storage,node_malware_scan,node_database toneAmber
class node_tokenizer,node_crypto,node_key_rotation,node_security_core,node_config toneMint
class node_audit,node_schemas,node_models,node_enums,node_db_session,node_reference_data toneRose
class node_merchant toneIndigo
```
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
