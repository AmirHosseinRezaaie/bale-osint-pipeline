"""Offline tests for bale_joiner (no network, no real account).

Run from the project folder:
    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))

import bale_joiner as joiner  # noqa: E402
from bale import bale_pb2 as pb  # noqa: E402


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

    async def test_empty_preview_is_not_found(self):
        client = FakeBale(empty_preview=True)
        result = await joiner.Joiner(client, timeout=1, attempts=1).join_target(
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


if __name__ == "__main__":
    unittest.main()
