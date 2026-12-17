import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from dispatcher.exports import (
    PlanFileError,
    PlanLock,
    load_plan,
    plan_summary,
    verify_plan,
    write_assignments_csv,
    write_plan,
    write_queues,
)
from dispatcher.models import GroupTarget, SessionSpec
from dispatcher.planner import PlanningConstraints, build_plan


def _plan(groups=4, capacity=2, sessions=2):
    group_list = [
        GroupTarget(key=f"id:{100 + index}", group_id=100 + index, username=None,
                    title=f"Group {100 + index}", access_hash=0)
        for index in range(groups)
    ]
    session_list = [
        SessionSpec(name=f"session-{index + 1}", max_groups=capacity)
        for index in range(sessions)
    ]
    return build_plan(
        group_list, session_list, PlanningConstraints(max_groups_per_session=capacity),
        groups_fingerprint="groups-sha", sessions_fingerprint="sessions-sha",
        groups_file="groups.csv", sessions_file="sessions.json",
    )


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.output = self.root / "output"

    def tearDown(self):
        self.temp.cleanup()

    def test_plan_json_contains_inputs_constraints_and_assignments(self):
        plan = _plan()
        path = write_plan(plan, self.output / "dispatch_plan.json")
        payload = load_plan(path)
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["generated_by"], "bale-osint-pipeline/phase4")
        self.assertEqual(payload["inputs"]["groups_sha256"], "groups-sha")
        self.assertEqual(payload["constraints"]["max_groups_per_session"], 2)
        self.assertEqual(payload["totals"]["groups"], 4)
        self.assertEqual([session["name"] for session in payload["sessions"]],
                         ["session-1", "session-2"])
        self.assertEqual(payload["sessions"][0]["assigned"], 2)

    def test_queues_are_written_per_session_and_stale_ones_removed(self):
        plan = _plan()
        queues_dir = self.output / "queues"
        queues_dir.mkdir(parents=True)
        stale = queues_dir / "old-session.jsonl"
        stale.write_text("{}\n", encoding="utf-8")

        paths = write_queues(plan, self.output)
        self.assertEqual(len(paths), 2)
        self.assertFalse(stale.exists())
        lines = paths[0].read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 2)
        record = json.loads(lines[0])
        self.assertIn("group_id", record)
        self.assertIn("key", record)

    def test_assignments_csv_lists_unassigned_rows(self):
        plan = build_plan(
            [GroupTarget(f"id:{index}", index, None, f"G{index}", 0) for index in range(1, 6)],
            [SessionSpec("session-1", max_groups=2)],
            PlanningConstraints(max_groups_per_session=2),
            groups_fingerprint="g", sessions_fingerprint="s",
            groups_file="groups.csv", sessions_file="sessions.json",
        )
        path = write_assignments_csv(plan, self.output)
        lines = path.read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(lines[0], "session,group_key,group_id,username,title,origin")
        self.assertEqual(sum(1 for line in lines if line.startswith("<unassigned>")), 3)

    def test_verify_plan_detects_stale_inputs(self):
        plan = _plan()
        path = write_plan(plan, self.output / "dispatch_plan.json")
        ok, reasons = verify_plan(
            path, groups_fingerprint="groups-sha", sessions_fingerprint="sessions-sha",
            max_groups_per_session=2, reserved_slots=0, strategy="balanced",
        )
        self.assertTrue(ok, reasons)
        ok, reasons = verify_plan(
            path, groups_fingerprint="changed", sessions_fingerprint="sessions-sha",
            max_groups_per_session=2, reserved_slots=0, strategy="balanced",
        )
        self.assertFalse(ok)
        self.assertIn("groups file changed", reasons)

    def test_missing_or_invalid_plan_is_rejected(self):
        with self.assertRaises(PlanFileError):
            load_plan(self.output / "missing.json")
        bad = self.output / "bad.json"
        bad.parent.mkdir(parents=True, exist_ok=True)
        bad.write_text("{broken", encoding="utf-8")
        with self.assertRaises(PlanFileError):
            load_plan(bad)

    def test_plan_summary_is_json_safe(self):
        plan = _plan()
        summary = plan_summary(plan)
        self.assertEqual(summary["assigned"], 4)
        self.assertEqual(summary["sessions"][0]["capacity"], 2)
        json.dumps(summary)

    def test_lock_prevents_a_second_writer(self):
        plan_file = self.output / "dispatch_plan.json"
        with PlanLock(plan_file):
            with self.assertRaises(PlanFileError):
                with PlanLock(plan_file):
                    pass
        self.assertFalse((self.output / "dispatch_plan.json.lock").exists())


if __name__ == "__main__":
    unittest.main()
