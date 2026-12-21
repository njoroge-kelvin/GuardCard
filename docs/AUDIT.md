# Audit trail

`audit_log` records security-relevant events: who (`actor_id`), what (`action`), on what (`target_type`,
`target_id`), details (`detail`, JSON) and when (`timestamp`). Details never contain PANs, CVVs, passwords or
tokens.

## What is recorded

| Action | When |
| --- | --- |
| `user.register`, `auth.login`, `auth.login_failed`, `auth.refresh` | account and session events |
| `user.update` | an admin changes a user's role or merchant |
| `card.tokenize` / `card.detokenize` | a card is stored / decrypted (detokenization is not exposed over HTTP) |
| `dispute.create`, `dispute.classify`, `dispute.transition`, `dispute.prior_transactions` | dispute lifecycle (state changes also go to `dispute_state_history`) |
| `reason_code.create`, `reason_code.update`, `reason_code.map` | admin edits to reference data |
| `evidence.upload`, `evidence.download` | evidence handling |
| `keys.rotate` | key rotation runs |

Audit rows are written in the same transaction as the change they describe, so a rolled-back change leaves no
record and a committed change always has one.

## Immutability

On PostgreSQL a trigger rejects `UPDATE`, `DELETE` and `TRUNCATE` on `audit_log` (SQLSTATE
`insufficient_privilege`), including for the table owner. Also run the application as a role that cannot
modify the table in the first place:

```sql
REVOKE ALL ON audit_log FROM guardcard_app;
GRANT SELECT, INSERT ON audit_log TO guardcard_app;
```

(`guardcard_app` is whatever role your `DATABASE_URL` uses; run migrations as a separate, more privileged role.)

SQLite, used only for fast local tests, has no such trigger. Production must be PostgreSQL.

## Retention

PCI DSS requires at least 12 months of audit history, with the most recent 3 months immediately available.
Keep at least that, longer if your regulator says so. Purging is a deliberate DBA action:

```sql
ALTER TABLE audit_log DISABLE TRIGGER audit_log_no_update_delete;
DELETE FROM audit_log WHERE timestamp < now() - interval '13 months';
ALTER TABLE audit_log ENABLE TRIGGER audit_log_no_update_delete;
```

Export to write-once storage before purging. The trigger protects against accidents and application bugs; it
does not protect against a database superuser, so ship logs off-box as well.
