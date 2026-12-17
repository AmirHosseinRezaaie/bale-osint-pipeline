"""Deterministic group-to-session assignment for Phase 04."""
from __future__ import annotations

from dataclasses import dataclass

from .models import (
    DispatchPlan,
    GroupTarget,
    SessionAssignment,
    SessionSpec,
    compute_plan_id,
    now_iso,
)


class PlanError(RuntimeError):
    """The plan cannot be produced under the given constraints."""

    def __init__(self, message: str, code: str = "plan_failed"):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class PlanningConstraints:
    max_groups_per_session: int = 500
    reserved_slots: int = 0
    strategy: str = "balanced"
    allow_overflow: bool = False


def _group_sort_key(group: GroupTarget) -> tuple[int, int, str]:
    return (0 if group.group_id is not None else 1, group.group_id or 0, group.key)


def build_plan(
    groups: list[GroupTarget],
    sessions: list[SessionSpec],
    constraints: PlanningConstraints,
    *,
    groups_fingerprint: str,
    sessions_fingerprint: str,
    groups_file: str,
    sessions_file: str,
) -> DispatchPlan:
    """Assign every group to exactly one enabled session.

    The distribution is deterministic: the same inputs and constraints always
    produce the same plan and therefore the same ``plan_id``.
    """
    enabled = [session for session in sessions if session.enabled]
    if not enabled:
        raise PlanError("No enabled session is available.", "no_enabled_sessions")

    capacities = {
        session.name: session.capacity(constraints.max_groups_per_session, constraints.reserved_slots)
        for session in enabled
    }
    usable = [session for session in enabled if capacities[session.name] > 0]
    if not usable:
        raise PlanError(
            "Every enabled session has zero usable capacity after reserved slots.",
            "no_capacity",
        )

    total_capacity = sum(capacities[session.name] for session in usable)
    ordered_groups = sorted(groups, key=_group_sort_key)
    assignments = [SessionAssignment(session=session) for session in enabled]
    by_name = {assignment.session.name: assignment for assignment in assignments}

    overflow = len(ordered_groups) > total_capacity and constraints.allow_overflow
    if len(ordered_groups) > total_capacity and not constraints.allow_overflow:
        to_assign = ordered_groups[:total_capacity]
        unassigned = ordered_groups[total_capacity:]
        status = "insufficient_capacity"
    else:
        to_assign = ordered_groups
        unassigned = []
        status = "ok"

    if constraints.strategy == "round_robin":
        _assign_round_robin(to_assign, usable, capacities, by_name, overflow)
    else:
        _assign_balanced(to_assign, usable, capacities, by_name, overflow)

    for assignment in assignments:
        assignment.groups.sort(key=_group_sort_key)

    per_session = []
    for assignment in assignments:
        capacity = capacities[assignment.session.name]
        per_session.append({
            "name": assignment.session.name,
            "capacity": capacity,
            "assigned": assignment.load,
            "utilization": round(assignment.load / capacity, 4) if capacity else None,
            "enabled": assignment.session.enabled,
        })
    stats = {
        "total_groups": len(ordered_groups),
        "assigned": sum(assignment.load for assignment in assignments),
        "unassigned": len(unassigned),
        "total_capacity": total_capacity,
        "shortfall": max(0, len(ordered_groups) - total_capacity),
        "overflow": overflow,
        "sessions": per_session,
    }
    plan_id = compute_plan_id(
        constraints.strategy, constraints.max_groups_per_session,
        constraints.reserved_slots, assignments, unassigned,
    )
    return DispatchPlan(
        plan_id=plan_id,
        created_at=now_iso(),
        strategy=constraints.strategy,
        limit=constraints.max_groups_per_session,
        reserved=constraints.reserved_slots,
        overflow=overflow,
        status=status,
        groups_fingerprint=groups_fingerprint,
        sessions_fingerprint=sessions_fingerprint,
        groups_file=groups_file,
        sessions_file=sessions_file,
        assignments=assignments,
        unassigned=unassigned,
        stats=stats,
    )


def _assign_balanced(
    groups: list[GroupTarget],
    usable: list[SessionSpec],
    capacities: dict[str, int],
    by_name: dict[str, SessionAssignment],
    allow_overflow: bool,
) -> None:
    """Least-loaded first, measured as load/capacity so unequal limits stay fair."""
    for group in groups:
        candidates = [
            (session, by_name[session.name]) for session in usable
            if by_name[session.name].load < capacities[session.name]
        ]
        if candidates:
            session, assignment = min(
                candidates,
                key=lambda item: (
                    item[1].load / capacities[item[0].name],
                    item[1].load,
                    usable.index(item[0]),
                ),
            )
        elif allow_overflow:
            session, assignment = min(
                ((session, by_name[session.name]) for session in usable),
                key=lambda item: (item[1].load, usable.index(item[0])),
            )
        else:
            return
        assignment.groups.append(group)


def _assign_round_robin(
    groups: list[GroupTarget],
    usable: list[SessionSpec],
    capacities: dict[str, int],
    by_name: dict[str, SessionAssignment],
    allow_overflow: bool,
) -> None:
    """Cycle through sessions in manifest order, skipping sessions that are full."""
    cursor = 0
    for group in groups:
        placed = False
        for _ in range(len(usable)):
            session = usable[cursor % len(usable)]
            cursor += 1
            assignment = by_name[session.name]
            if assignment.load < capacities[session.name] or allow_overflow:
                assignment.groups.append(group)
                placed = True
                break
        if not placed:
            return
