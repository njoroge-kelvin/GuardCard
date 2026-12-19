"""Dispute lifecycle: Open -> Under Review -> Won | Lost (and Open -> Lost on accepted liability).

Won and Lost are terminal. Every transition is recorded as an append-only DisputeEvent.
"""

from datetime import UTC, datetime

from app.models.enums import DisputeStatus as S
from app.models.enums import Role
from app.models.models import Dispute, DisputeEvent, User

# (from, to) -> roles allowed to perform it
TRANSITIONS: dict[tuple[S, S], frozenset[Role]] = {
    (S.OPEN, S.UNDER_REVIEW): frozenset({Role.MERCHANT, Role.ADMIN}),  # submit evidence
    (S.OPEN, S.LOST): frozenset({Role.MERCHANT, Role.ADMIN}),  # accept liability
    (S.UNDER_REVIEW, S.WON): frozenset({Role.ADMIN}),  # network decision
    (S.UNDER_REVIEW, S.LOST): frozenset({Role.ADMIN}),  # network decision
}

TERMINAL = frozenset({S.WON, S.LOST})


class TransitionError(Exception):
    pass


class InvalidTransition(TransitionError):
    pass


class TransitionForbidden(TransitionError):
    pass


def apply_transition(dispute: Dispute, to: S, actor: User, note: str | None = None) -> DisputeEvent:
    """Mutates the dispute and returns the event to persist. Caller must hold a row lock."""
    allowed_roles = TRANSITIONS.get((dispute.status, to))
    if allowed_roles is None:
        raise InvalidTransition(f"Cannot move a dispute from '{dispute.status.value}' to '{to.value}'")
    if actor.role not in allowed_roles:
        raise TransitionForbidden("You are not permitted to perform this transition")
    event = DisputeEvent(
        dispute_id=dispute.id,
        from_status=dispute.status,
        to_status=to,
        actor_id=actor.id,
        note=note,
    )
    dispute.status = to
    if to in TERMINAL:
        dispute.resolved_at = datetime.now(UTC)
    return event
