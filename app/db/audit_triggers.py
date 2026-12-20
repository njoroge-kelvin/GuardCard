"""Database-level immutability for the audit log (PostgreSQL).

A trigger (rather than only a REVOKE) is used because it also stops the table owner and any
role that was granted UPDATE/DELETE by mistake. Retention purges must be a deliberate DBA action:

    ALTER TABLE audit_log DISABLE TRIGGER audit_log_no_update_delete;  -- then purge, then re-enable

In addition, run the application with a database role that has only INSERT/SELECT on audit_log
(see docs/AUDIT.md for the GRANT statements).
"""

from sqlalchemy import DDL

FUNCTION_SQL = """
CREATE OR REPLACE FUNCTION audit_log_reject_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_log is append-only (% not permitted)', TG_OP USING ERRCODE = 'insufficient_privilege';
END;
$$ LANGUAGE plpgsql
"""

ROW_TRIGGER_SQL = """
CREATE TRIGGER audit_log_no_update_delete BEFORE UPDATE OR DELETE ON audit_log
FOR EACH ROW EXECUTE FUNCTION audit_log_reject_mutation()
"""

TRUNCATE_TRIGGER_SQL = """
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
FOR EACH STATEMENT EXECUTE FUNCTION audit_log_reject_mutation()
"""

DROP_SQL = [
    "DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log",
    "DROP TRIGGER IF EXISTS audit_log_no_update_delete ON audit_log",
    "DROP FUNCTION IF EXISTS audit_log_reject_mutation()",
]

CREATE_SQL = [FUNCTION_SQL, ROW_TRIGGER_SQL, TRUNCATE_TRIGGER_SQL]

# One DDL element per statement (asyncpg cannot run several statements in one call).
# "%" is doubled because DDL() applies %-style substitution to its text.
AUDIT_LOG_IMMUTABLE_DDL = [DDL(s.strip().replace("%", "%%")) for s in CREATE_SQL]
