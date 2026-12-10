# GuardCard API

Generated from the OpenAPI schema by `scripts/export_docs.py`; do not edit by hand. Interactive docs are served at `/docs` (Swagger UI) and `/redoc`, and the raw schema at `/openapi.json`.

Authentication: `POST /api/v1/auth/login` returns an access and a refresh token. Send the access token as `Authorization: Bearer <token>`. Errors use `{"detail": ...}`; validation errors (422) never echo the submitted values, so a PAN sent in the wrong field is not reflected back.

## health

### `GET /api/v1/health`

**Liveness probe**

Responses: `200`

## auth

### `POST /api/v1/auth/register`

**Register a merchant account**

Self-service signup: creates a merchant and its first user. Admin accounts are created via the CLI only.

Request body: `application/json` (`RegisterRequest`)

Responses: `201`, `401`, `422`, `429`

### `POST /api/v1/auth/login`

**Exchange credentials for an access + refresh token**

Request body: `application/x-www-form-urlencoded` (`Body_login_api_v1_auth_login_post`)

Responses: `200`, `401`, `422`, `429`

### `POST /api/v1/auth/refresh`

**Exchange a refresh token for a new token pair**

Refresh tokens are stateless JWTs (no server-side revocation list): deactivating the user or
rotating the JWT signing key invalidates them.

Request body: `application/json` (`RefreshRequest`)

Responses: `200`, `401`, `422`, `429`

### `GET /api/v1/auth/me`

**The authenticated user**

Responses: `200`, `401`, `422`, `429`

## tokenization

### `POST /api/v1/tokenize`

**Exchange a (mock) PAN for a token**

The PAN is validated (Luhn, brand, expiry), encrypted with AES-256-GCM and never returned, logged or
stored in the clear. CVV/CVC is rejected. Only the token, brand, BIN and last 4 digits come back.

Request body: `application/json` (`TokenizeRequest`)

Responses: `201`, `401`, `422`, `429`, `200`

### `GET /api/v1/tokens`

**List card tokens**

| Parameter | In | Required |
| --- | --- | --- |
| `limit` | query | no |
| `offset` | query | no |

Responses: `200`, `401`, `422`, `429`

### `GET /api/v1/tokens/{token}`

**Get one card token**

| Parameter | In | Required |
| --- | --- | --- |
| `token` | path | yes |

Responses: `200`, `401`, `422`, `429`

## disputes

### `GET /api/v1/disputes`

**List disputes**

| Parameter | In | Required |
| --- | --- | --- |
| `state` | query | no |
| `network` | query | no |
| `category` | query | no |
| `merchant_id` | query | no |
| `limit` | query | no |
| `offset` | query | no |

Responses: `200`, `401`, `422`, `429`, `403`, `404`

### `POST /api/v1/disputes`

**Open a dispute**

The card's network comes from its token. The claim is classified into a dispute category, and the
category + network resolve to a reason code. Unclassifiable claims are flagged `needs_manual_review`.

Request body: `application/json` (`DisputeCreate`)

Responses: `201`, `401`, `422`, `429`, `403`, `404`

### `GET /api/v1/disputes/{dispute_id}`

**Get a dispute with its state history**

| Parameter | In | Required |
| --- | --- | --- |
| `dispute_id` | path | yes |

Responses: `200`, `401`, `422`, `429`, `403`, `404`

### `PATCH /api/v1/disputes/{dispute_id}/state`

**Move a dispute to a new state**

The only way to change a dispute's state. `under_review` = submit the defence (validated first);
`won` / `lost` record the network's decision (administrators only). Every change is stored in the history.

Request body: `application/json` (`StateChange`)

| Parameter | In | Required |
| --- | --- | --- |
| `dispute_id` | path | yes |

Responses: `200`, `401`, `422`, `429`, `403`, `404`, `409`

### `POST /api/v1/disputes/{dispute_id}/classify`

**Assign a category to a dispute needing manual review (admin)**

Request body: `application/json` (`ClassifyIn`)

| Parameter | In | Required |
| --- | --- | --- |
| `dispute_id` | path | yes |

Responses: `200`, `401`, `422`, `429`, `403`, `404`

### `PUT /api/v1/disputes/{dispute_id}/prior-transactions`

**Supply history for Visa Compelling Evidence 3.0**

Replaces any previous list. Only while the dispute is open.

Request body: `application/json` (`PriorTransactionsIn`)

| Parameter | In | Required |
| --- | --- | --- |
| `dispute_id` | path | yes |

Responses: `200`, `401`, `422`, `429`, `403`, `404`

### `GET /api/v1/disputes/{dispute_id}/evidence/validate`

**Dry-run the pre-submission validation**

Scores the evidence on file against the network checklist and lists what is satisfied and missing.

| Parameter | In | Required |
| --- | --- | --- |
| `dispute_id` | path | yes |

Responses: `200`, `401`, `422`, `429`, `403`, `404`

### `POST /api/v1/disputes/{dispute_id}/evidence`

**Upload an evidence file**

Allowed: PDF, PNG, JPEG, TIFF, TXT, CSV up to `EVIDENCE_MAX_FILE_BYTES`. Type is detected from the content,
the file is malware-scanned, SHA-256 hashed and encrypted before storage. Identical files are rejected (409).

Request body: `multipart/form-data` (`Body_upload_evidence_api_v1_disputes__dispute_id__evidence_post`)

| Parameter | In | Required |
| --- | --- | --- |
| `dispute_id` | path | yes |

Responses: `201`, `401`, `422`, `429`, `403`, `404`

### `GET /api/v1/disputes/{dispute_id}/evidence/{evidence_id}/download`

**Download an evidence file**

| Parameter | In | Required |
| --- | --- | --- |
| `dispute_id` | path | yes |
| `evidence_id` | path | yes |

Responses: `200`, `401`, `422`, `429`, `403`, `404`

## reason codes

### `GET /api/v1/reason-codes`

**List reason codes**

| Parameter | In | Required |
| --- | --- | --- |
| `network` | query | no |
| `category` | query | no |
| `include_inactive` | query | no |

Responses: `200`, `401`, `422`, `429`

### `POST /api/v1/reason-codes`

**Add a reason code (admin)**

Request body: `application/json` (`ReasonCodeCreate`)

Responses: `201`, `401`, `422`, `429`

### `GET /api/v1/reason-codes/resolve`

**Which code applies to a category?**

| Parameter | In | Required |
| --- | --- | --- |
| `network` | query | yes |
| `dispute_category` | query | yes |

Responses: `200`, `401`, `422`, `429`

### `PATCH /api/v1/reason-codes/{reason_code_id}`

**Edit or deactivate a reason code (admin)**

Request body: `application/json` (`ReasonCodeUpdate`)

| Parameter | In | Required |
| --- | --- | --- |
| `reason_code_id` | path | yes |

Responses: `200`, `401`, `422`, `429`

### `PUT /api/v1/reason-codes/mappings`

**Map a (network, category) to a code (admin)**

Request body: `application/json` (`MappingIn`)

Responses: `200`, `401`, `422`, `429`

### `GET /api/v1/evidence-requirements`

**List the evidence checklist**

| Parameter | In | Required |
| --- | --- | --- |
| `network` | query | no |
| `reason_code` | query | no |

Responses: `200`, `401`, `422`, `429`

## admin

### `POST /api/v1/admin/rotate-keys`

**Re-wrap all data keys under the active master key**

Run after adding a new key to ENCRYPTION_KEYS and making it active (see docs/KEY_MANAGEMENT.md).
Idempotent; only the wrapped data keys change, never the encrypted payloads.

Responses: `200`, `401`, `422`, `429`, `403`

### `PATCH /api/v1/admin/users/{user_id}`

**Change a user's role or active flag**

Request body: `application/json` (`UserUpdate`)

| Parameter | In | Required |
| --- | --- | --- |
| `user_id` | path | yes |

Responses: `200`, `401`, `422`, `429`, `403`
