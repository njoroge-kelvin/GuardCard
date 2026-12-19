from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import AuditLog, User


def audit(
    db: AsyncSession,
    actor: User | None,
    action: str,
    resource_type: str,
    resource_id: object | None = None,
    **detail: object,
) -> None:
    """Queue an audit row in the caller's transaction (so it commits/rolls back with the action).

    Never pass PANs, tokens, passwords or file contents in ``detail``.
    """
    db.add(
        AuditLog(
            actor_id=actor.id if actor else None,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id is not None else None,
            detail={k: str(v) for k, v in detail.items()},
        )
    )
