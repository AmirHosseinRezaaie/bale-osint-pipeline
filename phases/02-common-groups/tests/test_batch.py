import asyncio
import io
import logging
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common_groups.batch import process_batch
from common_groups.checkpoint import Checkpoint
from common_groups.input_loader import load_input_file
from common_groups.service import CommonGroupsError


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.input = self.root / "users.txt"
        self.input.write_text("sample_a\nsample_b\nsample_c\n", encoding="utf-8")
        self.checkpoint = Checkpoint.open(self.root / "checkpoint.json", load_input_file(self.input))
        self.logger = logging.getLogger(f"batch-test-{id(self)}")
        self.logger.addHandler(logging.NullHandler())

    def tearDown(self):
        self.temp.cleanup()

    def _restrict_to_target(self, username):
        self.checkpoint.payload["records"][0]["username"] = username
        self.checkpoint.payload["records"] = self.checkpoint.payload["records"][:1]
        self.checkpoint.payload["total"] = 1
        self.checkpoint.save()

    def test_success_and_permanent_rejection_are_checkpointed(self):
        async def fake_lookup(client, username, timeout):
            if username == "sample_b":
                raise CommonGroupsError("not found", "user_not_found")
            return {"target": f"@{username}", "count": 0, "groups": []}

        with patch("common_groups.batch.find_common_groups", side_effect=fake_lookup):
            summary = asyncio.run(process_batch(object(), self.checkpoint, self.logger,
                timeout=10, request_delay=0, max_retries=0, retry_backoff=0))
        self.assertEqual(summary["success"], 2)
        self.assertEqual(summary["rejected"], 1)
        self.assertEqual(self.checkpoint.pending_indices(), [])

    def test_logs_contain_row_and_reason_but_not_username(self):
        log_stream = io.StringIO()
        logger = logging.getLogger(f"batch-redaction-{id(self)}")
        logger.handlers.clear()
        logger.setLevel(logging.INFO)
        handler = logging.StreamHandler(log_stream)
        logger.addHandler(handler)

        async def fake_lookup(client, username, timeout):
            raise CommonGroupsError("private detail", "user_not_found")

        self.checkpoint.payload["records"] = self.checkpoint.payload["records"][:1]
        self.checkpoint.payload["total"] = 1
        self.checkpoint.save()
        with patch("common_groups.batch.find_common_groups", side_effect=fake_lookup):
            asyncio.run(process_batch(object(), self.checkpoint, logger,
                timeout=10, request_delay=0, max_retries=0, retry_backoff=0))
        output = log_stream.getvalue()
        self.assertIn("row=1", output)
        self.assertIn("user_not_found", output)
        self.assertNotIn("sample_a", output)
        self.assertNotIn("private detail", output)
        logger.removeHandler(handler)

    def test_transient_error_retries_then_succeeds(self):
        attempts = {"count": 0}

        async def fake_lookup(client, username, timeout):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise TimeoutError("sensitive raw detail")
            return {"target": f"@{username}", "count": 0, "groups": []}

        client = type("Client", (), {"close": AsyncMock(), "connect": AsyncMock()})()
        # Restrict this test to a single pending target.
        self.checkpoint.payload["records"] = self.checkpoint.payload["records"][:1]
        self.checkpoint.payload["total"] = 1
        self.checkpoint.save()
        with patch("common_groups.batch.find_common_groups", side_effect=fake_lookup), patch("common_groups.batch.asyncio.sleep", new=AsyncMock()):
            summary = asyncio.run(process_batch(client, self.checkpoint, self.logger,
                timeout=10, request_delay=0, max_retries=1, retry_backoff=0))
        self.assertEqual(attempts["count"], 2)
        self.assertEqual(summary["success"], 1)

    def test_authentication_failure_pauses_remaining_targets(self):
        calls = []

        async def fake_lookup(client, username, timeout):
            calls.append(username)
            raise RuntimeError("Unauthenticated")

        with patch("common_groups.batch.find_common_groups", side_effect=fake_lookup):
            summary = asyncio.run(process_batch(object(), self.checkpoint, self.logger,
                timeout=10, request_delay=0, max_retries=0, retry_backoff=0))
        self.assertEqual(calls, ["sample_a"])
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary["pending"], 2)

    def test_numeric_transient_empty_lookup_is_retried_then_succeeds(self):
        self._restrict_to_target("09121234567")
        calls = {"count": 0}

        async def fake_lookup(client, username, timeout):
            calls["count"] += 1
            if calls["count"] < 3:
                raise CommonGroupsError("empty", "empty_user_lookup")
            return {"target": f"@{username}", "count": 0, "groups": []}

        with patch("common_groups.batch.find_common_groups", side_effect=fake_lookup):
            summary = asyncio.run(process_batch(object(), self.checkpoint, self.logger,
                timeout=10, request_delay=0, max_retries=2, retry_backoff=0))
        self.assertEqual(calls["count"], 3)
        self.assertEqual(summary["success"], 1)
        self.assertEqual(self.checkpoint.pending_indices(), [])

    def test_numeric_ambiguity_is_retried_and_left_retryable_not_rejected(self):
        self._restrict_to_target("09121234567")
        calls = {"count": 0}

        async def fake_lookup(client, username, timeout):
            calls["count"] += 1
            raise CommonGroupsError("ambiguous", "ambiguous_user")

        with patch("common_groups.batch.find_common_groups", side_effect=fake_lookup):
            summary = asyncio.run(process_batch(object(), self.checkpoint, self.logger,
                timeout=10, request_delay=0, max_retries=2, retry_backoff=0))
        self.assertEqual(calls["count"], 3)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(summary.get("rejected", 0), 0)
        self.assertEqual(self.checkpoint.pending_indices(), [0])

    def test_numeric_empty_search_result_recovers_through_retry(self):
        from bale import bale_pb2 as pb

        self._restrict_to_target("09121234567")
        searches = {"count": 0}

        class FakeClient:
            async def call(self, service, method, request, timeout=None):
                if method == "SearchContacts":
                    searches["count"] += 1
                    if searches["count"] == 1:
                        return pb.SearchContactsResponse()  # intermittent empty result
                    return pb.SearchContactsResponse(
                        userPeers=[pb.UserPeer(uid=1001, accessHash=111222333)]
                    )
                if method == "GetMutualGroups":
                    return pb.GetMutualGroupsResponse()
                self.fail(f"Unexpected RPC method: {method}")

        summary = asyncio.run(process_batch(FakeClient(), self.checkpoint, self.logger,
            timeout=10, request_delay=0, max_retries=2, retry_backoff=0))
        self.assertEqual(searches["count"], 2)
        self.assertEqual(summary["success"], 1)
        record = self.checkpoint.payload["records"][0]
        self.assertEqual(record["status"], "success")
        self.assertEqual(record["result"]["match_method"], "numeric_unique_profile")

    def test_regular_username_ambiguity_stays_a_permanent_rejection(self):
        self._restrict_to_target("sample_a")
        calls = {"count": 0}

        async def fake_lookup(client, username, timeout):
            calls["count"] += 1
            raise CommonGroupsError("ambiguous", "ambiguous_user")

        with patch("common_groups.batch.find_common_groups", side_effect=fake_lookup):
            summary = asyncio.run(process_batch(object(), self.checkpoint, self.logger,
                timeout=10, request_delay=0, max_retries=2, retry_backoff=0))
        self.assertEqual(calls["count"], 1)
        self.assertEqual(summary["rejected"], 1)
        self.assertEqual(self.checkpoint.pending_indices(), [])


if __name__ == "__main__":
    unittest.main()
