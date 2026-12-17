import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dispatcher.models import GroupTarget, SessionSpec
from dispatcher.planner import PlanError, PlanningConstraints, build_plan


def groups(count, start=1):
    return [
        GroupTarget(key=f"id:{start + index}", group_id=start + index, username=None,
                    title=f"Group {start + index}", access_hash=0)
        for index in range(count)
    ]


def sessions(*specs):
    return [SessionSpec(name=name, max_groups=max_groups, enabled=enabled)
            for name, max_groups, enabled in specs]


def plan(group_list, session_list, **overrides):
    constraints = PlanningConstraints(**overrides)
    return build_plan(
        group_list, session_list, constraints,
        groups_fingerprint="groups", sessions_fingerprint="sessions",
        groups_file="groups.csv", sessions_file="sessions.json",
    )


class BalancedPlannerTests(unittest.TestCase):
    def test_equal_capacities_are_filled_round_robin_like(self):
        result = plan(groups(10), sessions(("s1", 4, True), ("s2", 4, True), ("s3", 4, True)))
        self.assertEqual([assignment.load for assignment in result.assignments], [4, 3, 3])
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.assigned_count, 10)

    def test_unequal_capacities_follow_utilization(self):
        result = plan(groups(10), sessions(("small", 2, True), ("big", 8, True)))
        self.assertEqual([assignment.load for assignment in result.assignments], [2, 8])

    def test_groups_are_sorted_and_plan_is_deterministic(self):
        shuffled = list(reversed(groups(6)))
        first = plan(shuffled, sessions(("s1", 3, True), ("s2", 3, True)))
        second = plan(groups(6), sessions(("s1", 3, True), ("s2", 3, True)))
        self.assertEqual(first.plan_id, second.plan_id)
        for assignment in first.assignments:
            ids = [group.group_id for group in assignment.groups]
            self.assertEqual(ids, sorted(ids))

    def test_reserved_slots_reduce_capacity(self):
        result = plan(groups(4), sessions(("s1", 3, True), ("s2", 3, True)), reserved_slots=1)
        self.assertEqual([assignment.load for assignment in result.assignments], [2, 2])
        self.assertEqual(result.stats["total_capacity"], 4)

    def test_global_limit_caps_a_larger_session_limit(self):
        result = plan(groups(4), sessions(("s1", 100, True)), max_groups_per_session=2)
        self.assertEqual(result.assigned_count, 2)
        self.assertEqual(len(result.unassigned), 2)
        self.assertEqual(result.stats["total_capacity"], 2)


class ConstraintTests(unittest.TestCase):
    def test_insufficient_capacity_leaves_groups_unassigned(self):
        result = plan(groups(10), sessions(("s1", 3, True), ("s2", 3, True)))
        self.assertEqual(result.status, "insufficient_capacity")
        self.assertEqual(result.assigned_count, 6)
        self.assertEqual(len(result.unassigned), 4)
        self.assertEqual(result.stats["shortfall"], 4)
        self.assertFalse(result.overflow)

    def test_allow_overflow_assigns_everyone_and_flags_it(self):
        result = plan(groups(10), sessions(("s1", 3, True), ("s2", 3, True)), allow_overflow=True)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.assigned_count, 10)
        self.assertEqual(result.unassigned, [])
        self.assertTrue(result.overflow)

    def test_disabled_sessions_are_excluded(self):
        result = plan(groups(6), sessions(("s1", 3, True), ("off", 50, False), ("s2", 3, True)))
        self.assertEqual([assignment.session.name for assignment in result.assignments], ["s1", "s2"])
        self.assertEqual(sum(assignment.load for assignment in result.assignments), 6)

    def test_no_enabled_session_is_an_error(self):
        with self.assertRaises(PlanError) as raised:
            plan(groups(1), sessions(("off", 5, False)))
        self.assertEqual(raised.exception.code, "no_enabled_sessions")

    def test_zero_usable_capacity_is_an_error(self):
        with self.assertRaises(PlanError) as raised:
            plan(groups(1), sessions(("s1", 1, True)), reserved_slots=1)
        self.assertEqual(raised.exception.code, "no_capacity")


class RoundRobinTests(unittest.TestCase):
    def test_round_robin_cycles_in_manifest_order(self):
        result = plan(groups(7), sessions(("s1", 4, True), ("s2", 4, True)), strategy="round_robin")
        self.assertEqual([assignment.load for assignment in result.assignments], [4, 3])

    def test_round_robin_skips_full_sessions(self):
        result = plan(groups(5), sessions(("s1", 1, True), ("s2", 4, True)), strategy="round_robin")
        self.assertEqual([assignment.load for assignment in result.assignments], [1, 4])


if __name__ == "__main__":
    unittest.main()
