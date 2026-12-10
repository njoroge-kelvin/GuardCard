# PCI DSS mapping (v4.0)

This maps GuardCard's controls to the PCI DSS requirements they help with. It is an engineering aid, not an
assessment: PCI compliance is a property of an entire environment (network, hosting, people, processes), and only a
QSA can validate it. "Partial" and "Not covered" entries are deliberate and listed so nobody assumes otherwise.

The aim is to keep the system's **cardholder data environment (CDE) small**: card numbers are accepted at exactly
one endpoint, stored encrypted, and never returned.

| Req. | Topic | What GuardCard does | Status |
| --- | --- | --- | --- |
| 3.2 | Minimise storage | PAN and expiry are stored only as AES-256-GCM ciphertext; BIN and last four are kept in clear for display. CVV is rejected by schema (`extra="forbid"`) and never stored, so there is no sensitive authentication data after authorisation. | Implemented |
| 3.3 | Mask PAN when displayed | API responses carry token, BIN, last four only. There is no endpoint that returns a PAN. | Implemented |
| 3.5 | Render PAN unreadable | Envelope encryption (`app/core/crypto.py`): per-record DEK, AES-256-GCM, AAD bound to the record. The duplicate-detection fingerprint is HMAC-SHA256 with a separate key. | Implemented |
| 3.6 / 3.7 | Key management | Versioned KEKs, KEK rotation by re-wrap (`docs/KEY_MANAGEMENT.md`). Keys come from the environment; a KMS/HSM implements the `KeyProvider` protocol. Split knowledge / dual control and key custodians are procedural. | Partial |
| 4.2 | Strong cryptography in transit | TLS terminated at the proxy, HSTS and security headers (`docs/TRANSPORT_SECURITY.md`). TLS configuration itself is outside this repository. | Partial |
| 6.2 / 6.3 | Secure development, vulnerability management | Typed code, linting, tests in CI. Dependency scanning and code review are process. | Partial |
| 6.4 | Public-facing apps | Rate limiting, request size caps, validated input, PAN-safe error responses. A WAF is not included. | Partial |
| 7.2 | Least privilege | Role-based access (`admin`, `merchant_user`), tenant isolation by merchant on every dispute and card query, detokenisation not exposed over HTTP. | Implemented |
| 8.2 / 8.3 | Authentication | bcrypt (SHA-256 prehashed, configurable cost), password policy on registration, short-lived access tokens, refresh tokens, login rate limit. MFA is not implemented. | Partial |
| 10.2 | Audit logs | Authentication, tokenisation, detokenisation, dispute, evidence and admin events with user, action, target and time (`docs/AUDIT.md`). | Implemented |
| 10.3 | Protect audit logs | Append-only trigger plus a least-privilege role; shipping logs to separate storage is deployment work. | Partial |
| 10.5 | Retention | 12-month guidance documented; enforced by operations. | Partial |
| 3.4 / 10.x | No PAN in logs | Structured logging redacts PAN-shaped values, bearer tokens and secrets in messages, fields and tracebacks; access logs never include bodies or query strings. Tested with synthetic PANs on success and failure paths. | Implemented |
| 1, 2, 5, 9, 11, 12 | Network, hardening, anti-malware on hosts, physical, testing, policy | Out of scope for application code. Uploaded evidence is scanned (EICAR built in, ClamAV optional). | Not covered |

## Known gaps

- Evidence category (which requirement an upload satisfies) is declared by the merchant; it is validated by file type
  and size, not by content.
- Rate limits default to per-process memory; use a shared store with several instances.
- Network (Visa/Mastercard) rules and Compelling Evidence 3.0 thresholds are encoded from public documentation and must
  be verified against the licensed rulebooks.
