import asyncio
import json
import logging
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collection.checkpoint import Checkpoint
from collection.collector import collect_target
from collection.config import Settings
from collection.input_loader import load_phase2_json
from collection.service import CollectionError, GroupHandle, Page, ResolvedTarget

TARGET = "sample_user_01"
UID = 1001


def _message(rid, date):
    return {"rid": rid, "date": date, "sender_id": UID, "kind": "text",
            "text": f"m{rid}", "media": None, "reply_to_rid": None,
            "edited_at": None, "raw_variant": "textMessage",
            "source": "search", "group_id": 1}


def _payload(second_group_member=True):
    return {
        "results": [
            {
                "row_number": 2,
                "username": TARGET,
                "result": {
                    "identifier_type": "username",
                    "match_method": "exact_nick",
                    "groups": [
                        {"group_id": 1, "title": "Group A", "is_member": True, "access_hash": None},
                        {"group_id": 2, "title": "Group B", "is_member": second_group_member,
                         "access_hash": 5},
                    ],
                },
            }
        ]
    }


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.input_path = self.root / "common_groups.json"
        self.input_path.write_text(json.dumps(_payload()), encoding="utf-8")
        self.source = load_phase2_json(self.input_path)
        self.checkpoint_path = self.root / "output" / "collection_checkpoint.json"
        self.settings = Settings(
            input_file=self.input_path,
            checkpoint_file=self.checkpoint_path,
            output_dir=self.root / "output",
            raw_dir=self.root / "output" / "raw",
            method="search",
            page_size=50,
            max_pages=10,
            max_messages=0,
            resume=True,
            request_delay=0,
            max_retries=1,
            retry_backoff=0,
        )
        self.checkpoint = Checkpoint.open(self.checkpoint_path, self.source, TARGET)
        self.logger = logging.getLogger(f"collector-test-{id(self)}")
        self.logger.addHandler(logging.NullHandler())
        self.calls = {"resolve": 0, "handle": 0, "search": 0}
        self.output_path = self.root / "output" / "messages" / f"{TARGET}.json"

    def tearDown(self):
        self.temp.cleanup()

    # ------------------------------------------------------------------ #

    def _collect(self, search, *, settings=None, handle=None, resolve=None, history=None):
        calls = self.calls

        async def default_handle(client, group_id, access_hash=0, timeout=20.0):
            calls["handle"] += 1
            return GroupHandle(group_id, int(access_hash or 1), f"Group {group_id}", True)

        async def default_resolve(client, username, timeout=20.0, group_hints=()):
            calls["resolve"] += 1
            return ResolvedTarget(username, UID, "exact_nick")

        async def unexpected_history(*args, **kwargs):
            raise AssertionError("history_page must not be called in this scenario")

        with patch("collection.collector.search_page", side_effect=search), \
                patch("collection.collector.history_page", side_effect=history or unexpected_history), \
                patch("collection.collector.ensure_group_handle",
                      side_effect=handle or default_handle), \
                patch("collection.collector.resolve_target",
                      side_effect=resolve or default_resolve):
            return asyncio.run(collect_target(
                None, self.checkpoint, self.logger, settings or self.settings, TARGET,
                output_path=self.output_path,
            ))

    def _paged(self, pages):
        """Build a fake search_page that returns pages keyed by the cursor."""
        calls = self.calls

        async def fake(client, *, group_id, group_access_hash, sender_uid,
                       load_more_state=None, timeout=20.0):
            calls["search"] += 1
            return pages[load_more_state]
        return fake

    @staticmethod
    def _page(messages, *, next_state=None, reported_total=0):
        return Page(messages=messages, next_state=next_state,
                    reported_total=reported_total, raw_entries=len(messages))

    # ------------------------------------------------------------------ #

    def test_pages_are_collected_and_exported(self):
        self.checkpoint = Checkpoint.open(
            self.checkpoint_path, self.source.restrict_to({1}), TARGET, resume=False,
        )
        pages = {
            None: self._page([_message(1, 10)], next_state=b"p2", reported_total=3),
            b"p2": self._page([_message(2, 20)]),
        }
        summary = self._collect(self._paged(pages))

        self.assertEqual(summary["messages"], 2)
        self.assertEqual(summary["success"], 1)
        self.assertEqual(summary["failed"], 0)
        group = self.checkpoint.group(TARGET, 1)
        self.assertEqual((group["status"], group["collected"], group["pages"]), ("success", 2, 2))
        payload = json.loads(self.output_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["totals"]["messages"], 2)
        self.assertEqual(payload["groups"][0]["reported_total"], 3)
        raw = self.root / "output" / "raw" / TARGET / "1.jsonl"
        self.assertEqual(len(raw.read_text(encoding="utf-8").strip().splitlines()), 2)

    def test_repeated_rids_are_deduplicated(self):
        self.checkpoint = Checkpoint.open(
            self.checkpoint_path, self.source.restrict_to({1}), TARGET, resume=False,
        )
        pages = {
            None: self._page([_message(1, 10)], next_state=b"p2"),
            b"p2": self._page([_message(1, 10), _message(2, 20)]),
        }
        summary = self._collect(self._paged(pages))
        self.assertEqual(summary["messages"], 2)
        self.assertEqual(self.checkpoint.group(TARGET, 1)["collected"], 2)

    def test_transient_failure_is_retried_then_succeeds(self):
        attempts: dict[int, int] = {}

        async def flaky(client, *, group_id, group_access_hash, sender_uid,
                        load_more_state=None, timeout=20.0):
            attempts[group_id] = attempts.get(group_id, 0) + 1
            if group_id == 1 and attempts[group_id] == 1:
                raise CollectionError("empty", "empty_search_page")
            return self._page([_message(1, 10)])

        summary = self._collect(flaky)
        self.assertEqual(summary["success"], 2)
        self.assertEqual(attempts[1], 2)
        self.assertEqual(self.checkpoint.group(TARGET, 1)["attempts"], 2)

    def test_failed_group_stays_retryable(self):
        async def broken(client, *, group_id, group_access_hash, sender_uid,
                         load_more_state=None, timeout=20.0):
            raise CollectionError("boom", "rpc_error")

        summary = self._collect(broken)
        self.assertEqual(summary["failed"], 2)
        record = self.checkpoint.group(TARGET, 1)
        self.assertEqual((record["status"], record["reason_code"]), ("failed", "rpc_error"))
        self.assertEqual(len(self.checkpoint.pending_groups(TARGET)), 2)

    def test_authentication_failure_stops_the_run(self):
        async def unauthenticated(client, *, group_id, group_access_hash, sender_uid,
                                  load_more_state=None, timeout=20.0):
            raise CollectionError("auth", "auth_error")

        summary = self._collect(unauthenticated)
        self.assertEqual(summary["failed"], 1)
        self.assertEqual(self.checkpoint.group(TARGET, 2)["status"], "pending")
        self.assertEqual(self.calls["handle"], 1)

    def test_group_the_account_left_is_not_searched(self):
        self.input_path.write_text(json.dumps(_payload(second_group_member=False)), encoding="utf-8")
        source = load_phase2_json(self.input_path)
        self.checkpoint = Checkpoint.open(self.checkpoint_path, source, TARGET, resume=False)
        pages = {None: self._page([_message(1, 10)])}

        summary = self._collect(self._paged(pages))

        self.assertEqual(summary["success"], 1)
        record = self.checkpoint.group(TARGET, 2)
        self.assertEqual((record["status"], record["reason_code"]), ("failed", "not_member"))
        self.assertEqual(self.calls["handle"], 1)

    def test_message_cap_truncates_the_group(self):
        source = self.source.restrict_to({1})
        self.checkpoint = Checkpoint.open(self.checkpoint_path, source, TARGET, resume=False)
        pages = {
            None: self._page([_message(1, 10)], next_state=b"p2"),
            b"p2": self._page([_message(2, 20)]),
        }
        settings = replace(self.settings, max_messages=1)
        summary = self._collect(self._paged(pages), settings=settings)
        record = self.checkpoint.group(TARGET, 1)
        self.assertEqual((record["status"], record["collected"], record["truncated"]),
                         ("success", 1, True))
        self.assertEqual(summary["messages"], 1)
        self.assertEqual(summary["truncated"], 1)

    def test_from_date_becomes_the_first_history_cursor(self):
        source = self.source.restrict_to({1})
        self.checkpoint = Checkpoint.open(self.checkpoint_path, source, TARGET, resume=False)
        settings = replace(self.settings, method="history", from_date=1_700_000_000_000)
        cursors = []

        async def fake_history(client, *, group_id, group_access_hash, sender_uid,
                               before_date=None, limit=50, timeout=20.0, since_date=0):
            cursors.append(before_date)
            return Page(messages=[], before_date=None, raw_entries=40, skipped=40)

        self._collect(self._paged({}), settings=settings, history=fake_history)

        self.assertEqual(cursors, [1_700_000_000_000])

    def test_empty_page_limit_stops_the_scan(self):
        source = self.source.restrict_to({1})
        self.checkpoint = Checkpoint.open(self.checkpoint_path, source, TARGET, resume=False)
        settings = replace(self.settings, method="history", empty_page_limit=2)
        calls = {"count": 0}

        async def fake_history(client, *, group_id, group_access_hash, sender_uid,
                               before_date=None, limit=50, timeout=20.0, since_date=0):
            calls["count"] += 1
            return Page(
                messages=[], before_date=1000 - calls["count"],
                raw_entries=40, skipped=40,
            )

        summary = self._collect(self._paged({}), settings=settings, history=fake_history)

        record = self.checkpoint.group(TARGET, 1)
        self.assertEqual(calls["count"], 2)
        self.assertEqual((record["status"], record["scanned"], record["truncated"]),
                         ("success", 80, True))
        self.assertEqual(summary["truncated"], 1)

    def test_resume_skips_completed_groups(self):
        from collection.storage import append_messages, raw_messages_path

        self.checkpoint.update_group(TARGET, 1, status="success", collected=2, pages=1)
        append_messages(
            raw_messages_path(self.settings.raw_dir, TARGET, 1),
            [_message(1, 10), _message(2, 20)],
        )
        pages = {None: self._page([_message(3, 30)])}
        summary = self._collect(self._paged(pages))
        self.assertEqual(self.calls["search"], 1)
        self.assertEqual(summary["messages"], 3)
        self.assertEqual(self.checkpoint.group(TARGET, 1)["collected"], 2)
        self.assertEqual(self.checkpoint.group(TARGET, 2)["collected"], 1)

    def test_target_is_resolved_only_once(self):
        pages = {None: self._page([_message(9, 90)])}
        self._collect(self._paged(pages))
        self._collect(self._paged(pages))
        self.assertEqual(self.calls["resolve"], 1)
        self.assertEqual(self.checkpoint.target(TARGET)["uid"], UID)

    def test_empty_search_result_completes_with_zero_messages(self):
        source = self.source.restrict_to({1})
        self.checkpoint = Checkpoint.open(self.checkpoint_path, source, TARGET, resume=False)
        settings = replace(self.settings, method="search")

        summary = self._collect(
            self._paged({None: self._page([])}),
            settings=settings,
        )

        self.assertEqual(summary["messages"], 0)
        record = self.checkpoint.group(TARGET, 1)
        self.assertEqual(
            (record["status"], record["method_used"], record["scanned"]),
            ("success", "search", 0),
        )

    def test_zero_max_pages_means_unlimited(self):
        source = self.source.restrict_to({1})
        self.checkpoint = Checkpoint.open(self.checkpoint_path, source, TARGET, resume=False)
        settings = replace(self.settings, max_pages=0)
        pages = {
            None: self._page([_message(1, 10)], next_state=b"p2"),
            b"p2": self._page([_message(2, 20)], next_state=b"p3"),
            b"p3": self._page([_message(3, 30)]),
        }
        summary = self._collect(self._paged(pages), settings=settings)
        record = self.checkpoint.group(TARGET, 1)
        self.assertEqual((record["status"], record["pages"], record["truncated"]),
                         ("success", 3, False))
        self.assertEqual((summary["messages"], summary["truncated"]), (3, 0))


if __name__ == "__main__":
    unittest.main()
