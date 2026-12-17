import asyncio
import io
import json
import logging
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collection.cli import _apply_overrides, _build_queue, _run_batch, build_parser, main
from collection.config import BASE_DIR, Settings
from collection.input_loader import load_phase2_json
from collection.service import CollectionError

try:
    from bale import bale_pb2 as pb
except Exception:  # pragma: no cover - bale-sdk is optional for the offline suite
    pb = None

BALE_AVAILABLE = pb is not None
SAMPLE = BASE_DIR / "input" / "common_groups.sample.json"


def _input_payload() -> dict:
    return {
        "results": [
            {"row_number": 2, "username": "sample_user_01", "result": {
                "identifier_type": "username", "match_method": "exact_nick",
                "groups": [{"group_id": 5, "title": "Group A", "is_member": True,
                            "access_hash": None}]}},
            {"row_number": 3, "username": "sample_user_02", "result": {
                "identifier_type": "username", "match_method": "exact_nick",
                "groups": [{"group_id": 6, "title": "Group B", "is_member": True,
                            "access_hash": None}]}},
        ]
    }


class OverrideTests(unittest.TestCase):
    def test_cli_values_override_environment_settings(self):
        args = build_parser().parse_args([
            "@sample_user_01", "--method", "history", "--page-size", "10",
            "--max-pages", "5", "--max-messages", "300", "--timeout", "7",
            "--delay", "0.5", "--refresh", "--watch", "--cycles", "4",
            "--cycle-delay", "12", "--no-fallback-history", "--allow-input-change",
            "--redact", "phone,mention",
        ])
        settings = _apply_overrides(Settings(), args)
        self.assertEqual(settings.method, "history")
        self.assertEqual(settings.page_size, 10)
        self.assertEqual(settings.max_pages, 5)
        self.assertEqual(settings.max_messages, 300)
        self.assertEqual(settings.rpc_timeout, 7)
        self.assertEqual(settings.request_delay, 0.5)
        self.assertTrue(settings.refresh)
        self.assertTrue(settings.watch)
        self.assertEqual(settings.max_cycles, 4)
        self.assertEqual(settings.cycle_delay, 12)
        self.assertFalse(settings.fallback)
        self.assertTrue(settings.allow_input_change)
        self.assertEqual(settings.redact, ("phone", "mention"))

    def test_absent_cli_values_keep_environment_settings(self):
        args = build_parser().parse_args(["@sample_user_01"])
        self.assertEqual(_apply_overrides(Settings(), args), Settings())

    def test_zero_max_pages_means_no_cap(self):
        args = build_parser().parse_args(["@sample_user_01", "--max-pages", "0"])
        self.assertEqual(_apply_overrides(Settings(), args).max_pages, 0)

    def test_since_and_from_dates_are_converted(self):
        args = build_parser().parse_args([
            "@sample_user_01", "--from-date", "2024-06-01", "--since-date", "2024-01-01",
        ])
        settings = _apply_overrides(Settings(), args)
        self.assertEqual(settings.from_date, 1717200000000)
        self.assertEqual(settings.since_date, 1704067200000)

    def test_inverted_date_window_is_rejected(self):
        args = build_parser().parse_args([
            "@sample_user_01", "--from-date", "2023-01-01", "--since-date", "2024-01-01",
        ])
        with self.assertRaises(CollectionError):
            _apply_overrides(Settings(), args)

    def test_invalid_overrides_are_rejected(self):
        for flags in (
            ["--page-size", "0"],
            ["--page-size", "501"],
            ["--max-pages", "-1"],
            ["--max-messages", "-1"],
            ["--timeout", "0"],
            ["--delay", "-1"],
            ["--cycles", "-1"],
            ["--cycle-delay", "-1"],
            ["--empty-page-limit", "-1"],
            ["--redact", "password"],
            ["--since-date", "yesterday"],
        ):
            with self.subTest(flags=flags):
                args = build_parser().parse_args(["@sample_user_01", *flags])
                with self.assertRaises(CollectionError):
                    _apply_overrides(Settings(), args)

    def test_queue_merges_users_file_and_all_users(self):
        with tempfile.TemporaryDirectory() as directory:
            users_file = Path(directory) / "users.txt"
            users_file.write_text("sample_user_02\nsample_user_01\n", encoding="utf-8")
            source = load_phase2_json(SAMPLE)
            args = build_parser().parse_args(["--users-file", str(users_file), "--all"])
            queue, rejected = _build_queue(source, args)
        self.assertEqual(rejected, 0)
        self.assertEqual(queue[0], "sample_user_02")
        self.assertEqual(len(queue), len(set(name.casefold() for name in queue)))

    def test_queue_requires_an_input_source(self):
        source = load_phase2_json(SAMPLE)
        args = build_parser().parse_args([])
        with self.assertRaises(CollectionError):
            _build_queue(source, args)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.settings = Settings(
            input_file=SAMPLE,
            checkpoint_file=self.root / "output" / "checkpoint.json",
            output_dir=self.root / "output",
            raw_dir=self.root / "output" / "raw",
            log_file=self.root / "logs" / "collection.log",
        )

    def tearDown(self):
        logger = logging.getLogger("bale_collection")
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)
        self.temp.cleanup()

    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(Settings, "from_environment", return_value=self.settings), \
                redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_list_groups_exits_without_a_token(self):
        code, out, _ = self._run(["@sample_user_01", "--input", str(SAMPLE), "--list-groups"])
        self.assertEqual(code, 0)
        self.assertIn("Mutual groups: 1", out)

    def test_list_groups_rejects_multiple_targets(self):
        with tempfile.TemporaryDirectory() as directory:
            users = Path(directory) / "users.txt"
            users.write_text("sample_user_01\n09121234567\n", encoding="utf-8")
            code, _, err = self._run(["--users-file", str(users), "--input", str(SAMPLE), "--list-groups"])
        self.assertEqual(code, 1)
        self.assertIn("exactly one target", err)

    def test_missing_input_file_is_reported(self):
        code, _, err = self._run(["@sample_user_01", "--input", str(self.root / "nope.json")])
        self.assertEqual(code, 1)
        self.assertIn("INPUT_FILE", err)

    def test_phone_without_login_is_rejected(self):
        code, _, err = self._run(["@sample_user_01", "--phone", "09121234567"])
        self.assertEqual(code, 1)
        self.assertIn("--phone requires --login", err)

    def test_target_is_required_unless_logging_in(self):
        code, _, err = self._run([])
        self.assertEqual(code, 1)
        self.assertIn("Provide a target", err)

    def test_purge_requires_a_retention_window(self):
        code, _, err = self._run(["--purge"])
        self.assertEqual(code, 1)
        self.assertIn("--older-than", err)

    def test_purge_deletes_old_exports_without_a_token(self):
        from collection.storage import target_json_path, write_target_json
        import os
        import time
        old = target_json_path(self.root / "output", "old")
        write_target_json(old, {"x": 1})
        ancient = time.time() - 40 * 86400
        os.utime(old, (ancient, ancient))
        code, out, _ = self._run(["--purge", "--older-than", "30"])
        self.assertEqual(code, 0)
        self.assertIn("Purged 1", out)
        self.assertFalse(old.exists())

    def test_json_out_is_rejected_for_batch_modes(self):
        with tempfile.TemporaryDirectory() as directory:
            users = Path(directory) / "users.txt"
            users.write_text("sample_user_01\n", encoding="utf-8")
            code, _, err = self._run([
                "--users-file", str(users), "--input", str(SAMPLE), "--json-out", "x.json",
            ])
        self.assertEqual(code, 1)
        self.assertIn("only available for a single target", err)

    def test_login_only_returns_zero(self):
        with patch("collection.cli.login", return_value="token"), \
                patch.object(Settings, "from_environment", return_value=self.settings):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = main(["--login", "--no-save"])
        self.assertEqual(code, 0)
        self.assertIn("Login successful", out.getvalue())


@unittest.skipUnless(BALE_AVAILABLE, "bale-sdk is not installed")
class RunBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.input_path = self.root / "common_groups.json"
        self.input_path.write_text(json.dumps(_input_payload()), encoding="utf-8")
        self.source = load_phase2_json(self.input_path)
        self.settings = Settings(
            input_file=self.input_path,
            checkpoint_file=self.root / "output" / "checkpoint.json",
            output_dir=self.root / "output",
            raw_dir=self.root / "output" / "raw",
            log_file=self.root / "logs" / "collection.log",
            request_delay=0,
            retry_backoff=0,
            max_retries=0,
        )
        self.logger = logging.getLogger(f"run-batch-{id(self)}")
        self.logger.addHandler(logging.NullHandler())
        self.calls: list[str] = []

    def tearDown(self):
        logger = logging.getLogger("bale_collection")
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)
        self.temp.cleanup()

    def _fake_bale(self):
        calls = self.calls

        class FakeBaleClient:
            def __init__(self, token):
                self.token = token

            async def connect(self):
                pass

            async def close(self):
                pass

            def is_connected(self):
                return True

            async def call(self, service, method, request, timeout=None):
                calls.append(method)
                if method == "SearchContacts":
                    return pb.SearchContactsResponse(users=[pb.User(
                        id=1001, nick=pb.StringValue(value=request.request),
                    )])
                if method == "GetFullGroup":
                    response = pb.GetFullGroupResponse()
                    response.fullGroup.id = request.peer.groupId
                    response.fullGroup.accessHash = 77
                    response.fullGroup.title = f"Group {request.peer.groupId}"
                    response.fullGroup.isMember.value = True
                    return response
                if method == "SearchMessages":
                    group_id = int(request.query.searchOrCondition.orQuery[1].searchPeerCondition.peer.id)
                    return pb.T_iF_88717(searchResults=[pb.SearchResult(result=pb.T_U_34523(
                        rid=-group_id, date=10, senderId=1001, peer=pb.Bot(type=2, id=group_id),
                        content=pb.Message(textMessage=pb.TextMessage(text="hi")),
                    ))])
                raise AssertionError(f"unexpected RPC method: {method}")

        return SimpleNamespace(BaleClient=FakeBaleClient, bale_pb2=pb)

    def _run_batch(self, usernames, users_file=None):
        return asyncio.run(_run_batch(
            source=self.source,
            checkpoint_path=(self.root / "output" / "checkpoint.json").resolve(),
            usernames=usernames,
            token="test-token",
            settings=self.settings,
            logger=self.logger,
            run_id="run1",
            users_file=users_file,
            reset_checkpoint=False,
        ))

    def test_single_target_batch_writes_all_outputs(self):
        with patch.dict(sys.modules, {"bale": self._fake_bale()}):
            summary, checkpoint = self._run_batch(["sample_user_01"])

        self.assertEqual(summary["messages"], 1)
        self.assertEqual(summary["success"], 1)
        self.assertEqual(self.calls.count("SearchMessages"), 1)
        merged = self.root / "output" / "messages" / "sample_user_01.json"
        self.assertTrue(merged.is_file())
        payload = json.loads(merged.read_text(encoding="utf-8"))
        self.assertEqual(payload["groups"][0]["messages"][0]["access_hash"], 77)
        self.assertTrue((self.root / "output" / "methods" / "search" / "sample_user_01.json").is_file())
        self.assertTrue((self.root / "output" / "messages" / "sample_user_01.jsonl").is_file())

        self.calls.clear()
        with patch.dict(sys.modules, {"bale": self._fake_bale()}):
            summary_again, _ = self._run_batch(["sample_user_01"])
        self.assertEqual(summary_again["messages"], 1)
        self.assertEqual(self.calls.count("SearchMessages"), 0)

    def test_multi_target_batch_collects_everyone(self):
        with patch.dict(sys.modules, {"bale": self._fake_bale()}):
            summary, checkpoint = self._run_batch(["sample_user_01", "sample_user_02"])

        self.assertEqual(summary["targets"], 2)
        self.assertEqual(summary["success"], 2)
        self.assertEqual(summary["messages"], 2)
        self.assertEqual(self.calls.count("SearchMessages"), 2)
        for name in ("sample_user_01", "sample_user_02"):
            self.assertTrue((self.root / "output" / "messages" / f"{name}.json").is_file())

    def test_watch_retries_unresolved_work_until_success(self):
        cycles = {"count": 0}

        async def fake_cycle(client, checkpoint, logger, settings, usernames, run_id=None):
            cycles["count"] += 1
            if cycles["count"] == 1:
                checkpoint.update_group("sample_user_01", 5, status="failed", reason_code="rpc_error")
                checkpoint.update_target("sample_user_01", status="failed", reason_code="rpc_error")
                return {"targets": 1, "success": 0, "failed": 1, "pending": 0,
                        "skipped": 0, "messages": 0, "auth_error": False}
            checkpoint.update_group("sample_user_01", 5, status="success", collected=1)
            checkpoint.update_target("sample_user_01", status="success", reason_code=None)
            return {"targets": 1, "success": 1, "failed": 0, "pending": 0,
                    "skipped": 0, "messages": 1, "auth_error": False}

        settings = replace(self.settings, watch=True, cycle_delay=0, max_cycles=2)
        with patch("collection.cli.collect_targets", side_effect=fake_cycle), \
                patch.dict(sys.modules, {"bale": self._fake_bale()}):
            summary, checkpoint = asyncio.run(_run_batch(
                source=self.source,
                checkpoint_path=(self.root / "output" / "checkpoint.json").resolve(),
                usernames=["sample_user_01"],
                token="test-token",
                settings=settings,
                logger=self.logger,
                run_id="run1",
                users_file=None,
                reset_checkpoint=False,
            ))
        self.assertEqual((summary["success"], summary["failed"]), (1, 0))
        self.assertEqual(checkpoint.target("sample_user_01")["status"], "success")
        self.assertEqual(cycles["count"], 2)


if __name__ == "__main__":
    unittest.main()
