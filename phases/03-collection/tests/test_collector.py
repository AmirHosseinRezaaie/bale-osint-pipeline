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
from collection.collector import collect_targets
from collection.config import Settings
from collection.input_loader import load_phase2_json
from collection.service import CollectionError, GroupHandle, Page, ResolvedTarget
from collection.storage import raw_messages_path

USER = "sample_user_01"
NUMERIC = "09121234567"
UID = 1001
SENDER_HASH = 555
GROUP_HASH = 77


def _message(rid, date, *, source="search", group_id=1):
    return {
        "rid": rid, "date": date, "sender_id": UID, "kind": "text", "text": f"m{rid}",
        "media": None, "reply_to_rid": None, "edited_at": None,
        "raw_variant": "textMessage", "source": source, "group_id": group_id,
        "access_hash": GROUP_HASH, "sender_access_hash": SENDER_HASH,
    }


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.input_path = self.root / "common_groups.json"
        self.input_path.write_text(json.dumps({
            "results": [
                {"row_number": 2, "username": USER, "result": {
                    "identifier_type": "username", "match_method": "exact_nick",
                    "groups": [{"group_id": 1, "title": "Group A", "is_member": True,
                                "access_hash": None}]}},
                {"row_number": 3, "username": NUMERIC, "result": {
                    "identifier_type": "numeric", "match_method": "numeric_unique_profile",
                    "groups": [{"group_id": 2, "title": "Group B", "is_member": True,
                                "access_hash": 5}]}},
            ]
        }), encoding="utf-8")
        self.source = load_phase2_json(self.input_path)
        self.settings = Settings(
            input_file=self.input_path,
            checkpoint_file=self.root / "output" / "checkpoint.json",
            output_dir=self.root / "output",
            raw_dir=self.root / "output" / "raw",
            method="search",
            fallback=True,
            refresh=False,
            page_size=40,
            max_pages=0,
            max_messages=0,
            request_delay=0,
            max_retries=0,
            retry_backoff=0,
        )
        self.logger = logging.getLogger(f"collector-test-{id(self)}")
        self.logger.addHandler(logging.NullHandler())
        self.calls = {"search": 0, "history": 0, "resolve": 0}

    def tearDown(self):
        self.temp.cleanup()

    # ------------------------------------------------------------------ #

    def _pages(self, mapping):
        calls = self.calls

        async def fake(client, *, group_id, group_access_hash, sender_uid,
                       load_more_state=None, timeout=20.0, from_date=0,
                       since_date=0, sender_access_hash=0, **kwargs):
            calls["search"] += 1
            return mapping[load_more_state]

        return fake

    def _history(self, mapping):
        calls = self.calls

        async def fake(client, *, group_id, group_access_hash, sender_uid,
                       before_date=None, limit=50, timeout=20.0, since_date=0,
                       sender_access_hash=0, **kwargs):
            calls["history"] += 1
            return mapping[before_date]

        return fake

    def _collect(self, *, search=None, history=None, settings=None, usernames=None, resume=False):
        calls = self.calls

        async def default_resolve(client, username, timeout=20.0, group_hints=()):
            calls["resolve"] += 1
            return ResolvedTarget(username, UID, "exact_nick", SENDER_HASH)

        async def default_handle(client, group_id, access_hash=0, timeout=20.0):
            return GroupHandle(group_id, int(access_hash or GROUP_HASH),
                               f"Group {group_id}", True)

        async def unexpected(*args, **kwargs):
            raise AssertionError("unexpected collection call")

        checkpoint_path = (settings or self.settings).checkpoint_file
        checkpoint = Checkpoint.open(
            checkpoint_path, self.source, usernames or [USER],
            resume=resume, refresh=(settings or self.settings).refresh, run_id="run1",
        )
        active = settings or self.settings
        with patch("collection.collector.search_page", side_effect=search or unexpected), \
                patch("collection.collector.history_page", side_effect=history or unexpected), \
                patch("collection.collector.ensure_group_handle", side_effect=default_handle), \
                patch("collection.collector.resolve_target", side_effect=default_resolve):
            summary = asyncio.run(collect_targets(
                None, checkpoint, self.logger, active, usernames or [USER], run_id="run1",
            ))
        return summary, checkpoint

    def _page(self, messages, *, next_state=None, before_date=None, raw_entries=None,
              oldest=None, reported=0):
        return Page(
            messages=messages, next_state=next_state, before_date=before_date,
            reported_total=reported, skipped=0,
            raw_entries=len(messages) if raw_entries is None else raw_entries,
            oldest_date=oldest,
        )

    # ------------------------------------------------------------------ #

    def test_search_pages_are_collected_and_all_outputs_written(self):
        pages = {
            None: self._page([_message(1, 10)], next_state=b"p2", reported=2),
            b"p2": self._page([_message(2, 20)]),
        }
        summary, checkpoint = self._collect(search=self._pages(pages))

        self.assertEqual(summary["messages"], 2)
        self.assertEqual(checkpoint.target(USER)["status"], "success")
        group = checkpoint.group(USER, 1)
        self.assertEqual((group["status"], group["collected"], group["pages"], group["method_used"]),
                         ("success", 2, 2, "search"))
        self.assertEqual(group["access_hash"], GROUP_HASH)

        merged = json.loads((self.root / "output" / "messages" / f"{USER}.json").read_text(encoding="utf-8"))
        self.assertEqual(merged["totals"]["messages"], 2)
        self.assertEqual(merged["schema_version"], 2)
        self.assertEqual(merged["run_id"], "run1")
        self.assertNotIn("source", merged["groups"][0]["messages"][0])
        self.assertEqual(merged["groups"][0]["messages"][0]["access_hash"], GROUP_HASH)
        self.assertEqual(merged["groups"][0]["messages"][0]["sender_access_hash"], SENDER_HASH)

        method_json = self.root / "output" / "methods" / "search" / f"{USER}.json"
        self.assertTrue(method_json.is_file())
        self.assertEqual(json.loads(method_json.read_text(encoding="utf-8"))["method"], "search")

        jsonl = self.root / "output" / "messages" / f"{USER}.jsonl"
        self.assertEqual(len(jsonl.read_text(encoding="utf-8").strip().splitlines()), 2)

    def test_batch_processes_every_target(self):
        def pages_factory():
            async def fake(client, *, group_id, group_access_hash, sender_uid,
                           load_more_state=None, timeout=20.0, from_date=0,
                           since_date=0, sender_access_hash=0, **kwargs):
                self.calls["search"] += 1
                return self._page([_message(group_id * 100 + 1, 10, group_id=group_id)])
            return fake

        summary, checkpoint = self._collect(
            search=pages_factory(), usernames=[USER, NUMERIC],
        )

        self.assertEqual(summary["targets"], 2)
        self.assertEqual(summary["success"], 2)
        self.assertEqual(checkpoint.target(USER)["status"], "success")
        self.assertEqual(checkpoint.target(NUMERIC)["status"], "success")
        self.assertEqual(self.calls["resolve"], 2)
        for name in (USER, NUMERIC):
            self.assertTrue((self.root / "output" / "messages" / f"{name}.json").is_file())

    def test_fallback_to_history_when_search_finds_nothing(self):
        search = self._pages({None: self._page([], raw_entries=0)})
        history = self._history({None: self._page([_message(3, 30, source="history")],
                                                  raw_entries=40, oldest=30)})
        summary, checkpoint = self._collect(search=search, history=history)

        group = checkpoint.group(USER, 1)
        self.assertEqual(summary["messages"], 1)
        self.assertEqual((group["method_used"], group["status"]), ("history", "success"))
        self.assertEqual(group["methods_tried"], ["search", "history"])
        self.assertEqual(self.calls["history"], 1)
        history_json = self.root / "output" / "methods" / "history" / f"{USER}.json"
        self.assertTrue(history_json.is_file())
        merged = json.loads((self.root / "output" / "messages" / f"{USER}.json").read_text(encoding="utf-8"))
        self.assertEqual(merged["totals"]["messages"], 1)

    def test_fallback_after_a_permanent_search_error(self):
        async def broken(client, **kwargs):
            raise CollectionError("boom", "rpc_error")

        history = self._history({None: self._page([_message(4, 40, source="history")],
                                                  raw_entries=40, oldest=40)})
        summary, checkpoint = self._collect(search=broken, history=history)
        self.assertEqual(summary["messages"], 1)
        self.assertEqual(checkpoint.group(USER, 1)["method_used"], "history")

    def test_fallback_does_not_run_for_auth_errors(self):
        async def unauthorized(client, **kwargs):
            raise CollectionError("auth", "auth_error")

        summary, checkpoint = self._collect(search=unauthorized)
        self.assertTrue(summary["auth_error"])
        self.assertEqual(checkpoint.target(USER)["status"], "failed")
        self.assertEqual(checkpoint.target(USER)["reason_code"], "auth_error")

    def test_transient_error_is_retried_then_succeeds(self):
        attempts = {"count": 0}

        async def flaky(client, **kwargs):
            attempts["count"] += 1
            if attempts["count"] == 1:
                raise CollectionError("empty", "empty_search_page")
            return self._page([_message(5, 50)], raw_entries=20, oldest=50)

        settings = replace(self.settings, max_retries=1)
        summary, checkpoint = self._collect(search=flaky, settings=settings)
        self.assertEqual(attempts["count"], 2)
        self.assertEqual(summary["success"], 1)
        self.assertEqual(checkpoint.group(USER, 1)["attempts"], 2)

    def test_refresh_appends_only_new_messages(self):
        # Seed an existing successful group with one collected message.
        checkpoint_path = self.settings.checkpoint_file
        checkpoint = Checkpoint.open(checkpoint_path, self.source, [USER], resume=False, run_id="run0")
        from collection.storage import append_messages
        append_messages(raw_messages_path(self.settings.raw_dir, USER, 1), [_message(10, 900)])
        checkpoint.update_group(USER, 1, status="success", collected=1, newest_date=900, pages=1)
        checkpoint.update_target(USER, status="success", uid=UID, access_hash=SENDER_HASH)

        settings = replace(self.settings, refresh=True)
        self._collect(
            search=self._pages({None: self._page([_message(10, 900), _message(11, 950)])}),
            settings=settings,
            resume=True,
        )
        reopened = Checkpoint.open(
            checkpoint_path, self.source, [USER], resume=True, refresh=False,
        )
        group = reopened.group(USER, 1)
        self.assertEqual((group["status"], group["collected"]), ("success", 2))
        raw = (self.settings.raw_dir / USER / "1.jsonl").read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(raw), 2)

    def test_zero_max_pages_means_unlimited(self):
        pages = {
            None: self._page([_message(1, 10)], next_state=b"p2"),
            b"p2": self._page([_message(2, 20)], next_state=b"p3"),
            b"p3": self._page([_message(3, 30)]),
        }
        summary, checkpoint = self._collect(search=self._pages(pages))
        group = checkpoint.group(USER, 1)
        self.assertEqual((group["pages"], group["truncated"]), (3, False))
        self.assertEqual(summary["messages"], 3)

    def test_target_missing_from_phase2_is_reported_as_skipped(self):
        self._collect(
            search=self._pages({None: self._page([])}),
            usernames=["not_in_phase2"],
        )
        checkpoint = Checkpoint.open(
            self.settings.checkpoint_file, self.source, ["not_in_phase2"], resume=True,
        )
        target = checkpoint.target("not_in_phase2")
        self.assertEqual((target["status"], target["reason_code"]), ("skipped", "not_in_phase2"))


if __name__ == "__main__":
    unittest.main()
