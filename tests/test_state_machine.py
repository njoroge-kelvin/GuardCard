import ast
import itertools
import pathlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.models.enums import DisputeState as S
from app.models.enums import Role
from app.models.models import Dispute
from app.services import state_machine as sm
from app.services.state_machine import (
    TERMINAL_STATES,
    TRANSITION_ROLES,
    VALID_TRANSITIONS,
    InvalidTransition,
    TransitionBlocked,
    TransitionForbidden,
    check_transition,
)


def test_transition_map_matches_the_specification():
    assert VALID_TRANSITIONS == {
        S.OPEN: {S.UNDER_REVIEW},
        S.UNDER_REVIEW: {S.WON, S.LOST},
        S.WON: set(),
        S.LOST: set(),
    }
    assert TERMINAL_STATES == {S.WON, S.LOST}


@pytest.mark.parametrize("frm,to,role", list(itertools.product(S, S, Role)))
def test_exhaustive_transition_matrix(frm, to, role):
    """Every (from, to, role) combination: allowed iff the edge exists AND the role may use it."""
    edge = to in VALID_TRANSITIONS[frm]
    permitted = edge and role in TRANSITION_ROLES[(frm, to)]
    if permitted:
        check_transition(frm, to, role)
    elif not edge:
        with pytest.raises(InvalidTransition):
            check_transition(frm, to, role)
    else:
        with pytest.raises(TransitionForbidden):
            check_transition(frm, to, role)


@pytest.mark.parametrize("terminal", sorted(TERMINAL_STATES, key=lambda s: s.value))
@pytest.mark.parametrize("to", list(S))
@pytest.mark.parametrize("role", list(Role))
def test_terminal_states_are_immutable(terminal, to, role):
    with pytest.raises(InvalidTransition):
        check_transition(terminal, to, role)


def test_role_table_covers_exactly_the_valid_edges():
    edges = {(a, b) for a, outs in VALID_TRANSITIONS.items() for b in outs}
    assert set(TRANSITION_ROLES) == edges


def test_route_handlers_never_assign_dispute_state_directly():
    """transition_dispute() is the single choke point: no other module may assign `.state =` on a dispute."""
    offenders = []
    for path in pathlib.Path("app").rglob("*.py"):
        if path.name == "state_machine.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            targets = (
                node.targets
                if isinstance(node, ast.Assign)
                else [node.target]
                if isinstance(node, ast.AugAssign)
                else []
            )
            for t in targets:
                if (
                    isinstance(t, ast.Attribute)
                    and t.attr == "state"
                    and not (isinstance(t.value, ast.Name) and t.value.id == "self")
                ):
                    offenders.append(f"{path}:{node.lineno}")
    assert not offenders, f"dispute state assigned outside the state machine: {offenders}"


# --- transition_dispute against a real database ------------------------------------------------
async def test_transition_writes_history_and_sets_resolved_at(client, merchant, admin_h):
    from sqlalchemy import select

    from app.db.session import AsyncSessionLocal
    from tests.conftest import make_user, open_dispute, upload

    user, h = merchant
    d = await open_dispute(client, h)
    await upload(client, h, d["id"])
    admin, _ = await make_user("sm-admin@example.com", Role.ADMIN)
    async with AsyncSessionLocal() as db:
        dispute = (
            await db.execute(select(Dispute).where(Dispute.id == uuid.UUID(d["id"])))
        ).scalar_one()
        hist = await sm.transition_dispute(db, dispute, S.UNDER_REVIEW, user, "submitting")
        assert (hist.from_state, hist.to_state, hist.actor_id, hist.reason) == (
            S.OPEN,
            S.UNDER_REVIEW,
            user.id,
            "submitting",
        )
        assert dispute.resolved_at is None
        await sm.transition_dispute(db, dispute, S.WON, admin, "decided")
        assert dispute.state == S.WON and dispute.resolved_at is not None
        with pytest.raises(InvalidTransition):
            await sm.transition_dispute(db, dispute, S.LOST, admin)
        await db.commit()


async def test_submission_preconditions_block_the_transition(client, merchant):
    from sqlalchemy import select

    from app.db.session import AsyncSessionLocal
    from tests.conftest import open_dispute

    user, h = merchant
    d = await open_dispute(client, h)
    async with AsyncSessionLocal() as db:
        dispute = (
            await db.execute(select(Dispute).where(Dispute.id == uuid.UUID(d["id"])))
        ).scalar_one()
        with pytest.raises(TransitionBlocked) as e:  # no evidence yet
            await sm.transition_dispute(db, dispute, S.UNDER_REVIEW, user)
        assert (
            e.value.status_code == 422
            and e.value.validation is not None
            and not e.value.validation.passed
        )
        assert dispute.state == S.OPEN  # untouched on failure

        dispute.needs_manual_review = True
        with pytest.raises(TransitionBlocked, match="manual classification"):
            await sm.transition_dispute(db, dispute, S.UNDER_REVIEW, user)
        dispute.needs_manual_review = False

        dispute.response_due_at = datetime.now(UTC) - timedelta(days=1)
        with pytest.raises(TransitionBlocked, match="deadline"):
            await sm.transition_dispute(db, dispute, S.UNDER_REVIEW, user)
