import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from join_manager.input_loader import (
    InputFileError,
    load_manifest,
    load_plan,
    resolve_accounts,
)


def plan_payload() -> dict:
    return {
        "schema_version": 1,
        "plan_id": "plan-1",
        "status": "ok",
        "totals": {"groups": 3, "assigned": 3, "unassigned": 0, "sessions": 2},
        "sessions": [
            {"name": "s1", "enabled": True, "token_file": None, "groups": [
                {"group_id": 1, "username": "sample_one", "title": "One", "access_hash": 11, "key": "id:1"},
                {"group_id": 2, "username": None, "title": "Two", "access_hash": 0, "key": "id:2"},
            ]},
            {"name": "s2", "enabled": True, "token_file": None, "groups": [
                {"group_id": 3, "username": "sample_three", "title": "Three", "access_hash": 33, "key": "id:3"},
            ]},
        ],
    }


def manifest_payload(include_s1=True, include_extra=True) -> dict:
    sessions = []
    if include_s1:
        sessions.append({"name": "s1", "enabled": True})
    sessions.append({"name": "s2", "enabled": True})
    if include_extra:
        sessions.append({"name": "extra", "enabled": True})
    return {"sessions": sessions}


class PlanLoaderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _plan(self, payload=None) -> Path:
        path = self.root / "dispatch_plan.json"
        path.write_text(json.dumps(payload or plan_payload()), encoding="utf-8")
        return path

    def test_plan_sessions_and_groups_are_loaded(self):
        loaded = load_plan(self._plan())
        self.assertEqual(loaded.plan_id, "plan-1")
        self.assertEqual(loaded.status, "ok")
        self.assertEqual(loaded.groups, 3)
        self.assertEqual([len(session.groups) for session in loaded.sessions], [2, 1])
        self.assertEqual(loaded.sessions[0].groups[0].username, "sample_one")
        self.assertEqual(len(loaded.sha256), 64)

    def test_invalid_plans_are_rejected(self):
        cases = [
            {"schema_version": 2, "plan_id": "x", "sessions": []},
            {"schema_version": 1, "plan_id": "", "sessions": []},
            {"schema_version": 1, "plan_id": "x", "sessions": []},
            {"schema_version": 1, "plan_id": "x", "status": "weird", "sessions": []},
        ]
        for payload in cases:
            with self.subTest(payload=payload):
                with self.assertRaises(InputFileError):
                    load_plan(self._plan(payload))
        with self.assertRaises(InputFileError):
            load_plan(self.root / "missing.json")

    def test_groups_without_identifier_are_skipped(self):
        payload = plan_payload()
        payload["sessions"][0]["groups"].append({"title": "no id"})
        loaded = load_plan(self._plan(payload))
        self.assertEqual(loaded.groups, 3)


class ManifestAndTokenTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.tokens = self.root / "sessions"
        self.tokens.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def _manifest(self, payload=None) -> Path:
        path = self.root / "sessions.json"
        path.write_text(json.dumps(payload or manifest_payload()), encoding="utf-8")
        return path

    def _plan(self) -> Path:
        path = self.root / "plan.json"
        path.write_text(json.dumps(plan_payload()), encoding="utf-8")
        return path

    def _token(self, name, value="token-value"):
        (self.tokens / f"{name}.token").write_text(value, encoding="utf-8")

    def test_manifest_parses_and_reports_invalid_entries(self):
        path = self._manifest({"sessions": [
            {"name": "s1"}, {"name": "s1"}, {"enabled": True}, "bad",
        ]})
        loaded = load_manifest(path)
        self.assertEqual([session.name for session in loaded.sessions], ["s1"])
        self.assertEqual([item["reason"] for item in loaded.rejected],
                         ["duplicate_name", "missing_name", "session_not_object"])

    def test_accounts_are_matched_and_tokens_loaded(self):
        self._token("s1")
        self._token("s2", "second-token")
        plan = load_plan(self._plan())
        accounts, issues = resolve_accounts(
            load_manifest(self._manifest()), plan, self.tokens,
        )
        self.assertEqual([account.name for account in accounts], ["s1", "s2"])
        self.assertEqual(accounts[1].token, "second-token")
        self.assertEqual([issue.reason for issue in issues], ["not_in_plan"])

    def test_missing_and_invalid_tokens_are_reported(self):
        self._token("s1", "bad\ntoken")
        plan = load_plan(self._plan())
        accounts, issues = resolve_accounts(
            load_manifest(self._manifest()), plan, self.tokens,
        )
        reasons = {(issue.session, issue.reason) for issue in issues}
        self.assertIn(("s1", "invalid_token"), reasons)
        self.assertIn(("s2", "missing_token"), reasons)
        self.assertEqual(accounts, [])

    def test_session_filter_limits_accounts(self):
        self._token("s1")
        self._token("s2")
        plan = load_plan(self._plan())
        accounts, _ = resolve_accounts(
            load_manifest(self._manifest()), plan, self.tokens, session_filter=("s2",),
        )
        self.assertEqual([account.name for account in accounts], ["s2"])

    def test_manifest_and_plan_session_mismatch_is_reported(self):
        self._token("s1")
        self._token("s2")
        plan = load_plan(self._plan())
        accounts, issues = resolve_accounts(
            load_manifest(self._manifest(manifest_payload(include_s1=False))), plan, self.tokens,
        )
        self.assertEqual([account.name for account in accounts], ["s2"])
        self.assertIn(("s1", "not_in_manifest"), {(i.session, i.reason) for i in issues})


if __name__ == "__main__":
    unittest.main()
