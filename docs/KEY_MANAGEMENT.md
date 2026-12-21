# Key management

GuardCard encrypts card data (PAN + expiry) and dispute evidence with **envelope encryption**:

- Every record gets its own random 256-bit data key (DEK). The record is sealed with AES-256-GCM.
- The DEK is wrapped (AES-256-GCM) by a key-encryption key (KEK) identified by a `key_id`.
- The AAD binds each ciphertext to its record (`card:{id}`, `evidence:{dispute_id}:{evidence_id}`), so a
  blob copied onto another row fails authentication.
- The PAN duplicate-detection fingerprint is an HMAC-SHA256 under `FINGERPRINT_KEY`, which is independent
  of the KEKs.

## Configuration

| Variable | Meaning |
| --- | --- |
| `ENCRYPTION_KEYS` | `key_id:base64(32 bytes)` pairs, comma separated. Every KEK still referenced by stored data must be listed. |
| `ENCRYPTION_ACTIVE_KEY_ID` | KEK used for all new writes. |
| `FINGERPRINT_KEY` | base64, at least 32 bytes. Changing it breaks duplicate detection for existing cards. |
| `JWT_KEYS` / `JWT_ACTIVE_KEY_ID` | Token signing keys, rotated separately (see below). |

Generate values with `python -m app.cli generate-keys`. The application refuses to start (and
`validate_security_config()` raises) on missing, short or malformed keys, an active id that is not listed, or a
wildcard CORS origin in production.

In production load these from a secrets manager. The `KeyProvider` interface in `app/core/crypto.py` is the seam
for a KMS/HSM: implement `wrap`/`unwrap` against it and the KEK never has to leave the HSM. **No KMS provider is
implemented here.** The bundled provider reads keys from the environment.

## Rotating a KEK

1. Generate a new key and append it: `ENCRYPTION_KEYS=v1:...,v2:...`. Keep `v1`.
2. Set `ENCRYPTION_ACTIVE_KEY_ID=v2` and deploy. New writes use `v2`; old rows still read with `v1`.
3. Re-wrap existing rows: `python -m app.cli rotate-keys` (or `POST /api/v1/admin/rotate-keys`, admin only).
   Only the small wrapped DEK is rewritten and the ciphertext is untouched. Work is committed per batch,
   so an interrupted job can simply be run again. The result reports `remaining_on_old_keys`.
4. When `remaining_on_old_keys` is `0` for both tables, remove `v1` from `ENCRYPTION_KEYS`. Note that backups taken
   before the rotation still need `v1` to be restored.

Every rotation run writes a `keys.rotate` audit record.

### Rotating the DEKs themselves

Re-wrapping changes who protects the DEK, not the DEK. If a DEK may be exposed, decrypt and re-encrypt the record,
which produces a fresh DEK and nonce. There is no bulk job for this yet: it requires decrypting card data, so it should
be a deliberate, audited operation rather than a background task.

## Rotating JWT signing keys

`JWT_KEYS=k1:secret1,k2:secret2` with `JWT_ACTIVE_KEY_ID=k2`. Tokens carry a `kid` header and verify against the
matching key, so tokens signed with `k1` stay valid. Drop `k1` once `REFRESH_TOKEN_EXPIRE_DAYS` has passed.

## Compromise response

- KEK exposed: add a new KEK, rotate as above, then retire the old one. Also treat backups made under it as exposed.
- `FINGERPRINT_KEY` exposed: fingerprints become guessable for PANs in a small space. Rotate the key and recompute
  fingerprints (requires decrypting every card), which is out of band for now.
- JWT key exposed: remove it from `JWT_KEYS` immediately. This signs out everyone who holds tokens signed by it.
