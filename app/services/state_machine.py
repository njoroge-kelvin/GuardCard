"""Dispute lifecycle: open -> under_review -> won | lost.   Won and lost are terminal.

``transition_dispute`` is the ONLY place that assigns ``Dispute.state``. Route handlers must never do it
(tests/test_state_machine.py parses the source tree and fails if they do).
"""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import DisputeState as S
from app.models.enums import Role
from app.models.models import Dispute, DisputeStateHistory, User, as_utc
from app.services.evidence_validator import (
    ValidationResult,
    load_requirements,
    validate_evidence,
)

VALID_TRANSITIONS: dict[S, frozenset[S]] = {
    S.OPEN: frozenset({S.UNDER_REVIEW}),
    S.UNDER_REVIEW: frozenset({S.WON, S.LOST}),
    S.WON: frozenset(),
    S.LOST: frozenset(),
}
TERMINAL_STATES = frozenset(s for s, outs in VALID_TRANSITIONS.items() if not outs)

# (from, to) -> roles allowed to perform it
TRANSITION_ROLES: dict[tuple[S, S], frozenset[Role]] = {
    (S.OPEN, S.UNDER_REVIEW): frozenset({Role.MERCHANT_USER, Role.ADMIN}),  # submit evidence
    (S.UNDER_REVIEW, S.WON): frozenset({Role.ADMIN}),  # network decision
    (S.UNDER_REVIEW, S.LOST): frozenset({Role.ADMIN}),  # network decision
}


class TransitionError(Exception):
    status_code = 409


class InvalidTransition(TransitionError):
    status_code = 409


class TransitionForbidden(TransitionError):
    status_code = 403


class TransitionBlocked(TransitionError):
    """A valid transition refused by a precondition (manual review, deadline, evidence validation)."""

    def __init__(
        self,
        message: str,
        status_code: int = 409,
        validation: ValidationResult | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.validation = validation


def check_transition(current: S, to: S, role: Role) -> None:
    """Raise unless ``role`` may move a dispute from ``current`` to ``to``."""
    if to not in VALID_TRANSITIONS[current]:
        raise InvalidTransition(f"Cannot move a dispute from '{current.value}' to '{to.value}'")
    if role not in TRANSITION_ROLES[(current, to)]:
        raise TransitionForbidden("You are not permitted to perform this transition")


async def transition_dispute(
    db: AsyncSession, dispute: Dispute, to: S, actor: User, reason: str | None = None
) -> DisputeStateHistory:
    """Validate and apply a state change; returns the persisted history row.

    The caller must hold a row lock on ``dispute`` (``SELECT ... FOR UPDATE``) so concurrent
    conflicting requests serialise.
    """
    check_transition(dispute.state, to, actor.role)

    if (dispute.state, to) == (S.OPEN, S.UNDER_REVIEW):
        if dispute.needs_manual_review:
            raise TransitionBlocked(
                "Dispute needs manual classification by an administrator before submission"
            )
        if as_utc(dispute.response_due_at) < datetime.now(UTC):
            raise TransitionBlocked("The response deadline for this dispute has passed")
        result = validate_evidence(dispute, await load_requirements(db, dispute))
        if not result.passed:  # hard block: nothing reaches the network without passing validation
            raise TransitionBlocked("Evidence does not meet submission requirements", 422, result)

    history = DisputeStateHistory(
        dispute_id=dispute.id,
        from_state=dispute.state,
        to_state=to,
        actor_id=actor.id,
        reason=reason,
    )
    dispute.state = to
    if to in TERMINAL_STATES:
        dispute.resolved_at = datetime.now(UTC)
    db.add(history)
    await db.flush()
    return history
