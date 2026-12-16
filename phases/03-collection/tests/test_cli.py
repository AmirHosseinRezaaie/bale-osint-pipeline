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

from collection.cli import _apply_overrides, _run_collection, build_parser, main
from collection.config import BASE_DIR, Settings
from collection.service import CollectionError

try:
    from bale import bale_pb2 as pb
except Exception:  # pragma: no cover - bale-sdk is optional for the offline suite
    pb = None

BALE_AVAILABLE = pb is not None
SAMPLE = BASE_DIR / "input" / "common_groups.sample.json"


def _collection_payload() -> dict:
    return {
        "results": [
            {
                "row_number": 2,
                "username": "sample_user_01",
                "result": {
                    "identifier_type": "username",
                    "match_method": "exact_nick",
                    "groups": [
                        {"group_id": 5, "title": "Group A", "is_member": True, "access_hash": None},
                    ],
                },
            }
        ]
    }


class OverrideTests(unittest.TestCase):
    def test_cli_values_override_environment_settings(self):
        args = build_parser().parse_args([
            "@sample_user_01", "--method", "history", "--page-size", "10",
            "--max-pages", "5", "--max-messages", "300", "--timeout", "7",
        ])
        settings = _apply_overrides(Settings(), args)
        self.assertEqual(settings.method, "history")
        self.assertEqual(settings.page_size, 10)
        self.assertEqual(settings.max_pages, 5)
        self.assertEqual(settings.max_messages, 300)
        self.assertEqual(settings.rpc_timeout, 7)

    def test_cli_page_size_is_capped_at_history_service_limit(self):
        args = build_parser().parse_args(["@sample_user_01", "--page-size", "100"])
        self.assertEqual(_apply_overrides(Settings(), args).page_size, 40)

    def test_search_diagnostics_flag_is_available(self):
        args = build_parser().parse_args([
            "@sample_user_01", "--group", "123456", "--search-diagnostics",
            "--probe-text", "known phrase",
        ])
        self.assertTrue(args.search_diagnostics)
        self.assertEqual(args.group, ["123456"])
        self.assertEqual(args.probe_text, "known phrase")

    def test_absent_cli_values_keep_environment_settings(self):
        args = build_parser().parse_args(["@sample_user_01"])
        settings = _apply_overrides(Settings(), args)
        self.assertEqual(settings, Settings())

    def test_since_date_is_converted_to_utc_milliseconds(self):
        args = build_parser().parse_args(["@sample_user_01", "--since-date", "2023-01-01"])
        settings = _apply_overrides(Settings(), args)
        self.assertEqual(settings.since_date, 1672531200000)

    def test_date_window_and_empty_page_limit_are_applied(self):
        args = build_parser().parse_args([
            "@sample_user_01", "--from-date", "2024-06-01", "--since-date", "2024-01-01",
            "--empty-page-limit", "40",
        ])
        settings = _apply_overrides(Settings(), args)
        self.assertEqual(settings.from_date, 1717200000000)
        self.assertEqual(settings.since_date, 1704067200000)
        self.assertEqual(settings.empty_page_limit, 40)

    def test_inverted_date_window_is_rejected(self):
        args = build_parser().parse_args([
            "@sample_user_01", "--from-date", "2023-01-01", "--since-date", "2024-01-01",
        ])
        with self.assertRaises(CollectionError):
            _apply_overrides(Settings(), args)

    def test_invalid_empty_page_limit_is_rejected(self):
        args = build_parser().parse_args(["@sample_user_01", "--empty-page-limit", "-1"])
        with self.assertRaises(CollectionError):
            _apply_overrides(Settings(), args)

    def test_invalid_since_date_is_rejected(self):
        for value in ("2023-13-01", "yesterday", ""):
            with self.subTest(value=value):
                args = build_parser().parse_args(["@sample_user_01", "--since-date", value])
                with self.assertRaises(CollectionError):
                    _apply_overrides(Settings(), args)

    def test_invalid_overrides_are_rejected(self):
        for flags in (
            ["--page-size", "0"],
            ["--page-size", "501"],
            ["--max-pages", "-1"],
            ["--max-messages", "-1"],
            ["--timeout", "0"],
        ):
            with self.subTest(flags=flags):
                args = build_parser().parse_args(["@sample_user_01", *flags])
                with self.assertRaises(CollectionError):
                    _apply_overrides(Settings(), args)

    def test_zero_max_pages_means_no_cap(self):
        args = build_parser().parse_args(["@sample_user_01", "--max-pages", "0"])
        settings = _apply_overrides(Settings(), args)
        self.assertEqual(settings.max_pages, 0)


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
        # Rotating file handlers keep the log file open on Windows; release them
        # before the temporary directory is removed.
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
        self.assertIn("Sample discussion group", out)

    def test_unknown_target_is_reported(self):
        code, _, err = self._run(["@someone_else", "--input", str(SAMPLE)])
        self.assertEqual(code, 1)
        self.assertIn("not found", err)

    def test_missing_input_file_is_reported(self):
        code, _, err = self._run(["@sample_user_01", "--input", str(self.root / "nope.json")])
        self.assertEqual(code, 1)
        self.assertIn("INPUT_FILE", err)

    def test_output_must_not_overwrite_the_input(self):
        code, _, err = self._run([
            "@sample_user_01", "--input", str(SAMPLE), "--json-out", str(SAMPLE),
        ])
        self.assertEqual(code, 1)
        self.assertIn("must not overwrite", err)

    def test_group_filter_rejects_foreign_group_ids(self):
        code, _, err = self._run([
            "@sample_user_01", "--input", str(SAMPLE), "--list-groups", "--group", "1",
        ])
        self.assertEqual(code, 1)
        self.assertIn("None of the requested group ids", err)

    def test_group_filter_accepts_a_reported_group(self):
        code, out, err = self._run([
            "@sample_user_01", "--input", str(SAMPLE), "--list-groups", "--group", "123456",
        ])
        self.assertEqual(code, 0, err)
        self.assertIn("Mutual groups: 1", out)

    def test_phone_without_login_is_rejected(self):
        code, _, err = self._run(["@sample_user_01", "--phone", "09121234567"])
        self.assertEqual(code, 1)
        self.assertIn("--phone requires --login", err)

    def test_target_is_required_unless_logging_in(self):
        code, _, err = self._run([])
        self.assertEqual(code, 1)
        self.assertIn("target username is required", err)

    def test_login_only_returns_zero(self):
        with patch("collection.cli.login", return_value="token"), \
                patch.object(Settings, "from_environment", return_value=self.settings):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = main(["--login", "--no-save"])
        self.assertEqual(code, 0)
        self.assertIn("Login successful", out.getvalue())


@unittest.skipUnless(BALE_AVAILABLE, "bale-sdk is not installed")
class RunCollectionTests(unittest.TestCase):
    """Exercise the full CLI wrapper, the path that hid the missing import."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.input_path = self.root / "common_groups.json"
        self.input_path.write_text(json.dumps(_collection_payload()), encoding="utf-8")
        self.output_path = self.root / "output" / "messages" / "sample_user_01.json"
        self.checkpoint_path = (self.root / "output" / "checkpoint.json").resolve()
        self.settings = Settings(
            input_file=self.input_path,
            checkpoint_file=self.checkpoint_path,
            output_dir=self.root / "output",
            raw_dir=self.root / "output" / "raw",
            log_file=self.root / "logs" / "collection.log",
            request_delay=0,
            retry_backoff=0,
            max_retries=0,
        )
        self.logger = logging.getLogger(f"run-collection-{id(self)}")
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

            async def call(self, service, method, request, timeout=None):
                calls.append(method)
                if method == "SearchContacts":
                    return pb.SearchContactsResponse(
                        users=[pb.User(id=1001, nick=pb.StringValue(value="sample_user_01"))]
                    )
                if method == "GetFullGroup":
                    response = pb.GetFullGroupResponse()
                    response.fullGroup.id = 5
                    response.fullGroup.accessHash = 55
                    response.fullGroup.title = "Group A"
                    response.fullGroup.isMember.value = True
                    return response
                if method == "SearchMessages":
                    return pb.T_iF_88717(
                        loadMoreState=pb.BytesValue(value=b"cursor-1"),
                        searchResults=[pb.SearchResult(result=pb.T_U_34523(
                            rid=-1, date=2, senderId=1001, peer=pb.Bot(type=2, id=5),
                            content=pb.Message(textMessage=pb.TextMessage(text="hi")),
                        ))],
                    )
                if method == "SearchMessageMore":
                    return pb.T_iF_88717()
                raise AssertionError(f"unexpected RPC method: {method}")

        return SimpleNamespace(BaleClient=FakeBaleClient, bale_pb2=pb)

    def _run(self):
        return asyncio.run(_run_collection(
            input_path=self.input_path,
            checkpoint_path=self.checkpoint_path,
            output_path=self.output_path,
            token="test-token",
            settings=self.settings,
            logger=self.logger,
            target="sample_user_01",
            reset_checkpoint=False,
        ))

    def test_end_to_end_then_resume_without_new_searches(self):
        with patch.dict(sys.modules, {"bale": self._fake_bale()}):
            summary, output = self._run()

        self.assertEqual(summary["messages"], 1)
        self.assertEqual(summary["success"], 1)
        self.assertEqual(summary["failed"], 0)
        self.assertEqual(self.calls.count("SearchMessages"), 1)
        self.assertEqual(self.calls.count("SearchMessageMore"), 1)
        self.assertTrue(output.is_file())
        payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(payload["totals"]["messages"], 1)
        self.assertEqual(payload["groups"][0]["status"], "success")
        self.assertEqual(payload["groups"][0]["method_used"], "search")
        self.assertEqual(payload["groups"][0]["messages"][0]["rid"], -1)
        self.assertTrue((self.root / "output" / "raw" / "sample_user_01" / "5.jsonl").is_file())

        self.calls.clear()
        with patch.dict(sys.modules, {"bale": self._fake_bale()}):
            summary_again, _ = self._run()

        self.assertEqual(summary_again["messages"], 1)
        self.assertEqual(self.calls.count("SearchMessages"), 0)
        self.assertEqual(self.calls.count("SearchMessageMore"), 0)


if __name__ == "__main__":
    unittest.main()
