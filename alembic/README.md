Migrations use `DATABASE_URL` from the app settings / environment (async `postgresql+asyncpg://` URL).

```
export DATABASE_URL="postgresql+asyncpg://user:pass@localhost:5432/dbname"
alembic upgrade head                                # apply
alembic revision --autogenerate -m "describe change"   # after changing models (review the output!)
alembic check                                       # fails if models and migrations have drifted
```

`0001_initial_schema` creates users, cards, disputes, dispute_events, evidence and audit_logs.
