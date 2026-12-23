"""Offline tests for bale_joiner (no network, no real account).

Run from the project folder:
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import csv
import json
import base64
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest import mock

PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))

import bale_joiner as joiner  # noqa: E402
from bale import bale_pb2 as pb  # noqa: E402
from bale import auth as bale_auth  # noqa: E402


class LoginCompatTests(unittest.TestCase):
    @staticmethod
    def _jwt(issuer: str = "https://web.bale.ai", expires_in: int = 3600) -> str:
        header = base64.urlsafe_b64encode(
            json.dumps({"alg": "RS256", "typ": "JWT"}).encode()
        ).decode().rstrip("=")
        payload = base64.urlsafe_b64encode(
            json.dumps({"iss": issuer, "exp": int(time.time()) + expires_in, "payload": "x"}).encode()
        ).decode().rstrip("=")
        return f"{header}.{payload}.signature"

    def test_default_web_build_is_injected_into_auth_headers(self):
        original = bale_auth._default_headers
        self.addCleanup(setattr, bale_auth, "_default_headers", original)
        with mock.patch.dict(os.environ, {"BALE_APP_VERSION": ""}):
            chosen = joiner.apply_bale_web_version()
        self.assertEqual(chosen, joiner.BALE_WEB_APP_VERSION)
        headers = bale_auth._default_headers()
        self.assertEqual(headers["app_version"], chosen)
        self.assertEqual(headers["mt_app_version"], chosen)
        self.assertEqual(headers["browser_type"], "1")

    def test_bale_app_version_env_overrides_the_default(self):
        original = bale_auth._default_headers
        self.addCleanup(setattr, bale_auth, "_default_headers", original)
        with mock.patch.dict(os.environ, {"BALE_APP_VERSION": "200001"}):
            chosen = joiner.apply_bale_web_version()
        self.assertEqual(chosen, "200001")
        self.assertEqual(bale_auth._default_headers()["app_version"], "200001")

    def test_login_only_exits_without_processing_targets(self):
        with mock.patch.object(joiner, "load_env_file"), \
             mock.patch.object(joiner, "setup_logging"), \
             mock.patch.object(joiner, "do_login", return_value="new-token") as login:
            result = joiner.main(["--login-only", "--phone", "989120000000"])
        self.assertEqual(result, 0)
        login.assert_called_once_with("989120000000", save=True)

    def test_browser_token_must_belong_to_bale(self):
        bale_token = self._jwt()
        other_token = self._jwt("https://accounts.google.com")
        self.assertTrue(joiner._valid_bale_token(bale_token))
        self.assertFalse(joiner._valid_bale_token(other_token))
        self.assertFalse(joiner._valid_bale_token(self._jwt(expires_in=-60)))

    def test_browser_token_prefers_access_token_cookie(self):
        token = self._jwt()
        candidates = [
            {"source": "indexeddb", "key": "idb:db:store:some_token", "token": self._jwt()},
            {"source": "cookie", "key": "access_token@.bale.ai", "token": token},
        ]
        self.assertEqual(joiner._pick_browser_token(candidates), token)

    def test_browser_login_flag_exits_without_targets(self):
        with mock.patch.object(joiner, "load_env_file"), \
             mock.patch.object(joiner, "setup_logging"), \
             mock.patch.object(joiner, "do_browser_login", return_value="browser-token") as login:
            result = joiner.main(["--login-browser"])
        self.assertEqual(result, 0)
        login.assert_called_once_with(timeout=600.0)


class ParseTargetTests(unittest.TestCase):
    def test_username(self):
        self.assertEqual(joiner.parse_target("@Example_Group").kind, "username")
        self.assertEqual(joiner.parse_target("@Example_Group").value, "example_group")
        self.assertEqual(joiner.parse_target("example_group").value, "example_group")

    def test_username_link(self):
        target = joiner.parse_target("https://ble.ir/example_group")
        self.assertEqual((target.kind, target.value), ("username", "example_group"))
        target = joiner.parse_target("ble.ir/example_group")
        self.assertEqual((target.kind, target.value), ("username", "example_group"))

    def test_invite_link_preserves_case(self):
        target = joiner.parse_target("https://ble.ir/join/AbC_123-xyz")
        self.assertEqual((target.kind, target.value), ("invite", "AbC_123-xyz"))
        target = joiner.parse_target("ble.ir/join/AbC_123-xyz")
        self.assertEqual((target.kind, target.value), ("invite", "AbC_123-xyz"))

    def test_forced_forms(self):
        self.assertEqual(joiner.parse_target("invite:AbC_123-xyz").kind, "invite")
        self.assertEqual(joiner.parse_target("username:Some_Group").value, "some_group")

    def test_invalid(self):
        for raw in ("", "@", "https://ble.ir/join/", "https://example.com/not-bale", "invite:short"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                joiner.parse_target(raw)


class FileInputTests(unittest.TestCase):
    def test_txt_input_and_invalid_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "targets.txt"
            path.write_text("# comment\n@example_group\nhttps://example.com/nope\ninvite:x\n", encoding="utf-8")
            entries = joiner.load_input_targets(path)
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0].target.value, "example_group")
        self.assertIsNone(entries[1].target)
        self.assertIn("[redacted input]", entries[1].error)
        self.assertIsNone(entries[2].target)
        self.assertNotIn("invite:x", entries[2].error)

    def test_csv_detects_link_column(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "targets.csv"
            with path.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.writer(handle)
                writer.writerow(["title", "link"])
                writer.writerow(["Example", "@example_group"])
            entries = joiner.load_input_targets(path)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].target.value, "example_group")

    def test_json_input(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "targets.json"
            path.write_text(json.dumps({"targets": ["@example_group", {"url": "ble.ir/example_channel"}]}), encoding="utf-8")
            entries = joiner.load_input_targets(path)
        self.assertEqual([entry.target.value for entry in entries], ["example_group", "example_channel"])

    def test_xlsx_input_when_dependency_available(self):
        try:
            from openpyxl import Workbook
        except ImportError:
            self.skipTest("openpyxl is not installed")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "targets.xlsx"
            workbook = Workbook()
            sheet = workbook.active
            sheet.append(["title", "url"])
            sheet.append(["Example", "@example_group"])
            workbook.save(path)
            entries = joiner.load_input_targets(path)
        self.assertEqual(entries[0].target.value, "example_group")

    def test_checkpoint_resume_and_input_change_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "targets.txt"
            source.write_text("@example_group\n", encoding="utf-8")
            state_path = root / "progress.json"
            state = joiner.load_checkpoint(state_path, source, joiner.sha256_file(source))
            target = joiner.parse_target("@example_group")
            state["processed"][joiner.target_fingerprint(target)] = {"status": "JOINED"}
            joiner.save_checkpoint(state_path, state)
            loaded = joiner.load_checkpoint(state_path, source, joiner.sha256_file(source))
            self.assertEqual(len(loaded["processed"]), 1)
            source.write_text("@different_group\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "input file changed"):
                joiner.load_checkpoint(state_path, source, joiner.sha256_file(source))

    def test_checkpoint_is_bound_to_account_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "targets.txt"
            source.write_text("@example_group\n", encoding="utf-8")
            state_path = root / "progress.json"
            state = joiner.load_checkpoint(
                state_path, source, joiner.sha256_file(source), account_id="account-a"
            )
            joiner.save_checkpoint(state_path, state)
            with self.assertRaisesRegex(ValueError, "different or unidentified Bale account"):
                joiner.load_checkpoint(
                    state_path, source, joiner.sha256_file(source), account_id="account-b"
                )

    def test_account_fingerprint_uses_stable_jwt_subject(self):
        def token(subject, marker):
            payload = base64.urlsafe_b64encode(
                json.dumps({"sub": subject, "marker": marker}).encode()
            ).decode().rstrip("=")
            return f"header.{payload}.signature-{marker}"

        self.assertEqual(
            joiner.account_fingerprint(token("user-123", "one")),
            joiner.account_fingerprint(token("user-123", "two")),
        )
        self.assertNotEqual(
            joiner.account_fingerprint(token("user-123", "one")),
            joiner.account_fingerprint(token("user-456", "one")),
        )

    def test_retry_after_hint_is_extracted(self):
        error = RuntimeError("429 rate limit; retry after 27 seconds")
        self.assertEqual(joiner.retry_after_seconds(error), 27.0)
        self.assertEqual(joiner.rate_limit_wait(1, 27.0), 37.0)
        self.assertEqual(joiner.rate_limit_wait(1), 10)
        self.assertEqual(joiner.rate_limit_wait(2), 20)

    def test_invite_target_is_redacted_in_logs_and_state_labels(self):
        target = joiner.parse_target("https://ble.ir/join/SuperSecretInviteToken")
        self.assertNotIn("SuperSecretInviteToken", joiner.safe_target_label(target))
        self.assertEqual(len(joiner.target_fingerprint(target)), 64)

    def test_retry_input_preserves_original_format_for_all_supported_types(self):
        targets = ["@example_group", "https://ble.ir/join/AbC_123-xyz"]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for suffix in (".txt", ".csv", ".xlsx", ".json"):
                path = root / f"retry{suffix}"
                joiner.write_retry_input(path, suffix, targets)
                entries = joiner.load_input_targets(path)
                self.assertEqual([entry.raw for entry in entries], targets, suffix)

    def test_failure_exports_keep_reasons_separate_from_replay_input(self):
        entries = [
            joiner.InputTarget(1, "@failed_group", joiner.parse_target("@failed_group")),
            joiner.InputTarget(2, "https://ble.ir/join/AbC_123-xyz", joiner.parse_target("https://ble.ir/join/AbC_123-xyz")),
            joiner.InputTarget(3, "@success_group", joiner.parse_target("@success_group")),
            joiner.InputTarget(4, "invite:x", error="invalid invite token: '[redacted]'"),
        ]
        failed = {
            "target_sha256": joiner.target_fingerprint(entries[0].target),
            "target": "@failed_group", "status": "NOT_FOUND", "detail": "could not resolve group",
            "time": "2026-01-01T00:00:00+00:00",
        }
        invite_failed = {
            "target_sha256": joiner.target_fingerprint(entries[1].target),
            "target": "invite:[redacted]#12345678", "status": "JOIN_NOT_CONFIRMED",
            "detail": "membership could not be verified", "time": "2026-01-01T00:00:00+00:00",
        }
        success = {
            "target_sha256": joiner.target_fingerprint(entries[2].target),
            "target": "@success_group", "status": "JOINED", "detail": "membership verified",
        }
        invalid = {"row": 4, "status": "INVALID_INPUT", "detail": entries[3].error}
        report, retry = joiner.build_failure_exports(entries, [failed, invite_failed, success, invalid], None)
        self.assertEqual([item["status"] for item in report], ["NOT_FOUND", "JOIN_NOT_CONFIRMED", "INVALID_INPUT"])
        self.assertEqual(retry, ["@failed_group", "https://ble.ir/join/AbC_123-xyz"])
        self.assertNotIn("AbC_123-xyz", json.dumps(report))
        self.assertNotIn("invite:x", json.dumps(report))

        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "failed.csv"
            joiner.write_failed_report(report_path, report)
            with report_path.open(encoding="utf-8-sig", newline="") as handle:
                saved = list(csv.DictReader(handle))
            self.assertEqual([item["status"] for item in saved], ["NOT_FOUND", "JOIN_NOT_CONFIRMED", "INVALID_INPUT"])


class FakeBale:
    """Small in-memory stand-in for BaleClient.call()."""

    def __init__(
        self,
        *,
        nick: str = "example_group",
        member: bool = False,
        empty_full_group: bool = False,
        empty_contacts: bool = False,
        empty_join: bool = False,
        empty_preview: bool = False,
        invite_member: bool = False,
    ) -> None:
        self.nick = nick
        self.member = member
        self.empty_full_group = empty_full_group
        self.empty_contacts = empty_contacts
        self.empty_join = empty_join
        self.empty_preview = empty_preview
        self.invite_member = invite_member
        self.calls: list[tuple[str, str]] = []
        self.join_public_calls = 0
        self.join_invite_calls = 0

    async def call(self, service, method, request, timeout=10.0):
        self.calls.append((service, method))

        if method == "SearchContacts":
            if self.empty_contacts:
                return pb.SearchContactsResponse()
            response = pb.SearchContactsResponse()
            group_peer = response.groupPeers.add()
            group_peer.groupId = 777
            return response

        if method == "GetFullGroup":
            if self.empty_full_group:
                return pb.GetFullGroupResponse()
            response = pb.GetFullGroupResponse()
            group = response.fullGroup
            group.id = 777
            group.accessHash = 42
            group.title = "Test Group"
            group.nick.value = self.nick
            group.isMember.value = self.member
            group.membersCount.value = 123
            group.groupType = 0
            return response

        if method == "JoinPublicGroup":
            peer_fields = {field.name for field in request.peer.DESCRIPTOR.fields}
            assert peer_fields == {"type", "id"}, peer_fields
            self.join_public_calls += 1
            if self.empty_join:
                return pb.JoinPublicGroupResponse()
            self.member = True
            response = pb.JoinPublicGroupResponse()
            response.group.id = 777
            response.group.isMember.value = True
            return response

        if method == "GetGroupPreview":
            if self.empty_preview:
                return pb.GetGroupPreviewResponse()
            response = pb.GetGroupPreviewResponse()
            group = response.group
            group.id = 888
            group.accessHash = 99
            group.title = "Invite Group"
            group.nick.value = "invite_group"
            group.isMember.value = self.invite_member
            group.membersCount.value = 10
            return response

        if method == "JoinGroup":
            self.join_invite_calls += 1
            if self.empty_join:
                return pb.JoinGroupResponse()
            self.invite_member = True
            response = pb.JoinGroupResponse()
            response.group.id = 888
            response.group.isMember.value = True
            return response

        raise AssertionError(f"unexpected RPC: {service}.{method}")

    async def connect(self):
        return None

    async def close(self):
        return None


class RateLimitedBale(FakeBale):
    async def call(self, service, method, request, timeout=10.0):
        if method == "SearchContacts":
            raise RuntimeError("429 rate limit: private details must not be logged")
        return await super().call(service, method, request, timeout)


class RateLimitedOnceBale(FakeBale):
    def __init__(self):
        super().__init__()
        self.rate_limit_once = True

    async def call(self, service, method, request, timeout=10.0):
        if method == "SearchContacts" and self.rate_limit_once:
            self.rate_limit_once = False
            raise RuntimeError("429 rate limit")
        return await super().call(service, method, request, timeout)


class ConnectFailsOnceBale(FakeBale):
    def __init__(self):
        super().__init__()
        self.connect_attempts = 0

    async def connect(self):
        self.connect_attempts += 1
        if self.connect_attempts == 1:
            raise OSError("temporary network outage")


class OneTargetRpcFailsBale(FakeBale):
    async def call(self, service, method, request, timeout=10.0):
        if method == "SearchContacts" and str(request.request) == "broken_group":
            return pb.SearchContactsResponse()
        return await super().call(service, method, request, timeout)


class TransientRpcFailsOnceBale(FakeBale):
    def __init__(self):
        super().__init__()
        self.fail_once = True

    async def call(self, service, method, request, timeout=10.0):
        if method == "SearchContacts" and self.fail_once:
            self.fail_once = False
            raise OSError("temporary network outage")
        return await super().call(service, method, request, timeout)


class JoinRateLimitedBale(FakeBale):
    async def call(self, service, method, request, timeout=10.0):
        if method == "JoinPublicGroup":
            raise RuntimeError("429 flood wait")
        return await super().call(service, method, request, timeout)


class JoinFlowTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        patcher = mock.patch.object(joiner, "append_jsonl", lambda *args, **kwargs: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_username_join(self):
        client = FakeBale()
        result = await joiner.Joiner(client, timeout=1, attempts=1).join_target(
            joiner.parse_target("@example_group")
        )
        self.assertEqual(result["status"], "JOINED")
        self.assertEqual(result["title"], "Test Group")
        self.assertEqual(client.join_public_calls, 1)

    async def test_username_join_is_rejected_when_nick_does_not_match(self):
        client = FakeBale(nick="somebody_else")
        result = await joiner.Joiner(client, timeout=1, attempts=1).join_target(
            joiner.parse_target("@example_group")
        )
        self.assertEqual(result["status"], "NOT_FOUND")
        self.assertEqual(client.join_public_calls, 0)


    async def test_username_already_member(self):
        client = FakeBale(member=True)
        result = await joiner.Joiner(client, timeout=1, attempts=1).join_target(
            joiner.parse_target("@example_group")
        )
        self.assertEqual(result["status"], "ALREADY_MEMBER")
        self.assertEqual(client.join_public_calls, 0)

    async def test_dry_run_never_joins(self):
        client = FakeBale()
        result = await joiner.Joiner(client, timeout=1, attempts=1, dry_run=True).join_target(
            joiner.parse_target("@example_group")
        )
        self.assertEqual(result["status"], "DRY_RUN")
        self.assertEqual(client.join_public_calls, 0)

    async def test_join_not_confirmed_when_join_is_empty(self):
        client = FakeBale(empty_join=True)
        result = await joiner.Joiner(client, timeout=1, attempts=1).join_target(
            joiner.parse_target("@example_group")
        )
        self.assertEqual(result["status"], "JOIN_NOT_CONFIRMED")

    async def test_invite_join(self):
        client = FakeBale()
        result = await joiner.Joiner(client, timeout=1, attempts=1).join_target(
            joiner.parse_target("https://ble.ir/join/AbC_123-xyz")
        )
        self.assertEqual(result["status"], "JOINED")
        self.assertEqual(result["title"], "Invite Group")
        self.assertEqual(client.join_invite_calls, 1)

    async def test_invite_already_member(self):
        client = FakeBale(invite_member=True)
        result = await joiner.Joiner(client, timeout=1, attempts=1).join_target(
            joiner.parse_target("invite:AbC_123-xyz")
        )
        self.assertEqual(result["status"], "ALREADY_MEMBER")
        self.assertEqual(client.join_invite_calls, 0)

    async def test_empty_preview_still_attempts_invite_join(self):
        client = FakeBale(empty_preview=True)
        result = await joiner.Joiner(client, timeout=1, attempts=1).join_target(
            joiner.parse_target("invite:AbC_123-xyz")
        )
        self.assertEqual(result["status"], "JOINED")
        self.assertEqual(client.join_invite_calls, 1)

    async def test_empty_preview_and_empty_join_is_uncertain(self):
        client = FakeBale(empty_preview=True, empty_join=True)
        result = await joiner.Joiner(client, timeout=1, attempts=1).join_target(
            joiner.parse_target("invite:AbC_123-xyz")
        )
        self.assertEqual(result["status"], "UNCERTAIN")
        self.assertEqual(client.join_invite_calls, 1)

    async def test_dry_run_with_empty_preview_does_not_join(self):
        client = FakeBale(empty_preview=True)
        result = await joiner.Joiner(client, timeout=1, attempts=1, dry_run=True).join_target(
            joiner.parse_target("invite:AbC_123-xyz")
        )
        self.assertEqual(result["status"], "NOT_FOUND")
        self.assertEqual(client.join_invite_calls, 0)

    async def test_empty_search_contacts_response_is_uncertain(self):
        client = FakeBale(empty_contacts=True)
        result = await joiner.Joiner(client, timeout=1, attempts=1).join_target(
            joiner.parse_target("@example_group")
        )
        self.assertEqual(result["status"], "UNCERTAIN")
        self.assertEqual(client.join_public_calls, 0)

    async def test_search_contacts_resolves_exact_group(self):
        client = FakeBale()
        result = await joiner.Joiner(client, timeout=1, attempts=1).join_target(
            joiner.parse_target("@example_group")
        )
        self.assertEqual(result["status"], "JOINED")
        self.assertIn(("bale.users.v1.Users", "SearchContacts"), client.calls)
        self.assertNotIn(("bale.search.v1.Search", "SearchPeer"), client.calls)

    async def test_rate_limit_is_reported_without_retrying_join(self):
        client = RateLimitedBale()
        result = await joiner.Joiner(client, timeout=1, attempts=3).join_target(
            joiner.parse_target("@example_group")
        )
        self.assertEqual(result["status"], "RATE_LIMITED")
        self.assertEqual(client.join_public_calls, 0)
        self.assertIn("pause before retrying", result["detail"])

    async def test_join_rate_limit_is_not_swallowed_by_membership_verification(self):
        client = JoinRateLimitedBale()
        result = await joiner.Joiner(client, timeout=1, attempts=3).join_target(
            joiner.parse_target("@example_group")
        )
        self.assertEqual(result["status"], "RATE_LIMITED")
        self.assertEqual(client.calls.count((joiner.GROUPS_SVC, "GetFullGroup")), 1)

    async def test_file_join_defaults_to_join_without_confirmation_prompt(self):
        client = FakeBale()
        instance = joiner.Joiner(client, timeout=1, attempts=1)
        with mock.patch("builtins.input", side_effect=AssertionError("join must not prompt")):
            result = await instance.join_target(joiner.parse_target("@example_group"))
        self.assertEqual(result["status"], "JOINED")
        self.assertEqual(client.join_public_calls, 1)


class BatchResumeTests(unittest.IsolatedAsyncioTestCase):
    async def test_terminal_target_error_does_not_stop_later_targets(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "targets.txt"
            source.write_text("@broken_group\n@example_group\n", encoding="utf-8")
            entries = joiner.load_input_targets(source)
            args = SimpleNamespace(
                timeout=1, attempts=1, dry_run=False, input_file=None, delay=0,
                state_file=str(root / "progress.json"), json_out=str(root / "summary.json"),
            )
            client = OneTargetRpcFailsBale()
            with mock.patch("bale.BaleClient", return_value=client), \
                 mock.patch.object(joiner, "append_jsonl", lambda *args, **kwargs: None):
                summary = await joiner.run(args, "unused-token", entries)

            self.assertEqual(summary["counts"], {"UNCERTAIN": 1, "JOINED": 1})
            self.assertEqual(client.join_public_calls, 1)

    async def test_batch_reconnects_after_transient_rpc_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "targets.txt"
            source.write_text("@example_group\n", encoding="utf-8")
            entries = joiner.load_input_targets(source)
            args = SimpleNamespace(
                timeout=1, attempts=1, dry_run=False, input_file=None, delay=0,
                state_file=str(root / "progress.json"), json_out=str(root / "summary.json"),
            )
            client = TransientRpcFailsOnceBale()
            sleeps = []

            async def fake_sleep(seconds):
                sleeps.append(seconds)

            with mock.patch("bale.BaleClient", return_value=client), \
                 mock.patch.object(joiner, "append_jsonl", lambda *args, **kwargs: None), \
                 mock.patch.object(joiner.asyncio, "sleep", side_effect=fake_sleep):
                summary = await joiner.run(args, "unused-token", entries)

            self.assertEqual(summary["counts"], {"JOINED": 1})
            self.assertEqual(sleeps, [5])

    async def test_batch_retries_transient_connection_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "targets.txt"
            source.write_text("@example_group\n", encoding="utf-8")
            entries = joiner.load_input_targets(source)
            args = SimpleNamespace(
                timeout=1, attempts=1, dry_run=False, input_file=None, delay=0,
                state_file=str(root / "progress.json"), json_out=str(root / "summary.json"),
            )
            client = ConnectFailsOnceBale()
            sleeps = []

            async def fake_sleep(seconds):
                sleeps.append(seconds)

            with mock.patch("bale.BaleClient", return_value=client), \
                 mock.patch.object(joiner, "append_jsonl", lambda *args, **kwargs: None), \
                 mock.patch.object(joiner.asyncio, "sleep", side_effect=fake_sleep):
                summary = await joiner.run(args, "unused-token", entries)

            self.assertEqual(summary["counts"], {"JOINED": 1})
            self.assertEqual(client.connect_attempts, 2)
            self.assertEqual(sleeps, [10])

    async def test_batch_waits_and_retries_rate_limited_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "targets.txt"
            source.write_text("@example_group\n", encoding="utf-8")
            state_path = root / "progress.json"
            entries = joiner.load_input_targets(source)
            checkpoint = joiner.load_checkpoint(
                state_path, source, joiner.sha256_file(source), account_id="account-a"
            )
            args = SimpleNamespace(
                timeout=1, attempts=1, dry_run=False, input_file=str(source), delay=0,
                state_file=str(state_path), json_out=str(root / "summary.json"),
            )
            client = RateLimitedOnceBale()
            sleeps = []

            async def fake_sleep(seconds):
                sleeps.append(seconds)

            with mock.patch("bale.BaleClient", return_value=client), \
                 mock.patch.object(joiner, "append_jsonl", lambda *args, **kwargs: None), \
                 mock.patch.object(joiner, "LOG_DIR", root / "logs"), \
                 mock.patch.object(joiner.asyncio, "sleep", side_effect=fake_sleep):
                summary = await joiner.run(args, "unused-token", entries, checkpoint)

            self.assertEqual(summary["counts"], {"JOINED": 1})
            self.assertEqual(sleeps, [10])
            self.assertEqual(client.join_public_calls, 1)
            self.assertEqual(checkpoint["rate_limit_attempts"], {})

    async def test_file_run_persists_join_and_skips_it_on_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "targets.txt"
            source.write_text("@example_group\n", encoding="utf-8")
            state_path = root / "progress.json"
            summary_path = root / "summary.json"
            entries = joiner.load_input_targets(source)
            checkpoint = joiner.load_checkpoint(state_path, source, joiner.sha256_file(source))
            args = SimpleNamespace(
                timeout=1, attempts=1, dry_run=False, input_file=str(source), delay=0,
                state_file=str(state_path), json_out=str(summary_path),
            )

            first_client = FakeBale()
            with mock.patch("bale.BaleClient", return_value=first_client), \
                 mock.patch.object(joiner, "append_jsonl", lambda *args, **kwargs: None), \
                 mock.patch.object(joiner, "LOG_DIR", root / "logs"), \
                 mock.patch("builtins.input", side_effect=AssertionError("batch join must not prompt")):
                first = await joiner.run(args, "unused-token", entries, checkpoint)
            self.assertEqual(first["counts"]["JOINED"], 1)
            self.assertTrue(state_path.is_file())
            self.assertTrue((root / "logs" / "failed_with_reasons.csv").is_file())
            self.assertTrue((root / "logs" / "failed_targets.txt").is_file())
            self.assertEqual(first_client.join_public_calls, 1)

            resumed_state = joiner.load_checkpoint(state_path, source, joiner.sha256_file(source))
            second_client = FakeBale()
            with mock.patch("bale.BaleClient", return_value=second_client), \
                 mock.patch.object(joiner, "append_jsonl", lambda *args, **kwargs: None), \
                 mock.patch.object(joiner, "LOG_DIR", root / "logs"):
                second = await joiner.run(args, "unused-token", entries, resumed_state)
            self.assertEqual(second["resume_skipped"], 1)
            self.assertEqual(second_client.calls, [])
            self.assertEqual(second_client.join_public_calls, 0)


if __name__ == "__main__":
    unittest.main()
