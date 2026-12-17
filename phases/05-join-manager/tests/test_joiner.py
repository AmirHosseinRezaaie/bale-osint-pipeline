import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from join_manager.joiner import join_group
from join_manager.models import GroupTask

try:
    from bale import bale_pb2 as pb
except Exception:  # pragma: no cover
    pb = None

requires_bale = unittest.skipUnless(pb is not None, "bale-sdk is not installed")


def task(username="sample_one", group_id=1, access_hash=11) -> GroupTask:
    return GroupTask(
        session="s1",
        key=f"id:{group_id}" if group_id else f"username:{username}",
        group_id=group_id,
        username=username,
        title="Sample",
        access_hash=access_hash,
    )


class FakeClient:
    def __init__(self, *, member=False, nick="sample_one", join_sets_member=True,
                 join_answer_member=None, errors=None, contacts=None, full=True):
        self.member = member
        self.nick = nick
        self.join_sets_member = join_sets_member
        self.join_answer_member = join_answer_member
        self.errors = errors or {}
        self.contacts = contacts
        self.full = full
        self.calls = []

    def _full_group(self):
        response = pb.GetFullGroupResponse()
        response.fullGroup.id = 1
        response.fullGroup.title = "Sample group"
        response.fullGroup.nick.value = self.nick
        response.fullGroup.accessHash = 11
        response.fullGroup.isMember.value = self.member
        response.fullGroup.membersCount.value = 10
        return response

    async def call(self, service, method, request, timeout=None):
        self.calls.append((service, method, request))
        if method in self.errors:
            raise self.errors[method]
        if method == "SearchContacts":
            if self.contacts is not None:
                return self.contacts
            return pb.SearchContactsResponse(
                users=[pb.User(id=1, nick=pb.StringValue(value=self.nick))],
                userPeers=[pb.UserPeer(uid=1, accessHash=11)],
            )
        if method == "GetFullGroup":
            return self._full_group() if self.full else pb.GetFullGroupResponse()
        if method == "JoinPublicGroup":
            if self.join_sets_member:
                self.member = True
            response = pb.JoinPublicGroupResponse()
            response.group.id = 1
            response.group.isMember.value = (
                self.member if self.join_answer_member is None else self.join_answer_member
            )
            return response
        raise AssertionError(f"unexpected RPC method: {method}")


def run(client, group, **kwargs):
    return asyncio.run(join_group(client, group, **kwargs))


@requires_bale
class JoinerTests(unittest.TestCase):
    def test_already_member_never_sends_a_join(self):
        client = FakeClient(member=True)
        result = run(client, task())
        self.assertEqual(result.status, "ALREADY_MEMBER")
        self.assertNotIn("JoinPublicGroup", [call[1] for call in client.calls])

    def test_public_join_is_verified(self):
        client = FakeClient(member=False)
        result = run(client, task())
        self.assertEqual(result.status, "JOINED")
        self.assertIn("JoinPublicGroup", [call[1] for call in client.calls])

    def test_join_without_confirmation_is_not_success(self):
        client = FakeClient(member=False, join_sets_member=False, join_answer_member=False)
        result = run(client, task())
        self.assertEqual(result.status, "JOIN_NOT_CONFIRMED")
        self.assertFalse(result.success)

    def test_private_group_without_username_requires_invite(self):
        client = FakeClient(member=False, nick="")
        result = run(client, task(username=None))
        self.assertEqual(result.status, "INVITE_REQUIRED")
        self.assertNotIn("JoinPublicGroup", [call[1] for call in client.calls])

    def test_dry_run_sends_no_join(self):
        client = FakeClient(member=False)
        result = run(client, task(), dry_run=True)
        self.assertEqual(result.status, "DRY_RUN")
        self.assertNotIn("JoinPublicGroup", [call[1] for call in client.calls])

    def test_rate_limit_is_retryable(self):
        client = FakeClient(errors={"SearchContacts": Exception("429 Too Many Requests, retry after 7")})
        result = run(client, task())
        self.assertEqual(result.status, "RATE_LIMITED")
        self.assertTrue(result.retryable)
        self.assertEqual(result.retry_after, 7.0)

    def test_auth_error_is_reported(self):
        client = FakeClient(errors={"SearchContacts": Exception("Unauthenticated session")})
        result = run(client, task())
        self.assertEqual(result.status, "AUTH_ERROR")

    def test_transport_error_is_retryable(self):
        client = FakeClient(errors={"SearchContacts": TimeoutError("timeout")})
        result = run(client, task())
        self.assertEqual(result.status, "TRANSIENT")
        self.assertTrue(result.retryable)

    def test_unknown_username_is_not_found(self):
        client = FakeClient(contacts=pb.SearchContactsResponse())
        result = run(client, task())
        self.assertEqual(result.status, "NOT_FOUND")

    def test_non_matching_nickname_is_rejected(self):
        client = FakeClient(nick="someone_else")
        result = run(client, task(username="sample_one"))
        self.assertEqual(result.status, "NOT_FOUND")


if __name__ == "__main__":
    unittest.main()
