import sys
import asyncio
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common_groups.service import CommonGroupsError, groups_from_response, normalize_username, resolve_user


class CommonGroupsTests(unittest.TestCase):
    def test_normalize_username(self):
        self.assertEqual(normalize_username(" @sample_user "), "sample_user")

    def test_rejects_invalid_username(self):
        for value in ("", "@bad name", "https://ble.ir/ali", "@@ali"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_username(value)

    def test_resolves_exact_nick_and_uses_peer_hash(self):
        response = NS(users=[NS(id=42, nick=NS(value="ali_6236"), accessHash=0)],
                      userPeers=[NS(uid=42, accessHash=9876)])
        self.assertEqual(resolve_user(response, "ali_6236"), (42, 9876))

    def test_does_not_accept_partial_username_match(self):
        response = NS(users=[NS(id=42, nick=NS(value="ali_62360"), accessHash=123)], userPeers=[])
        with self.assertRaises(CommonGroupsError):
            resolve_user(response, "ali_6236")

    def test_resolves_numeric_identifier_when_bale_returns_one_profile_without_matching_nick(self):
        response = NS(
            users=[NS(id=1001, nick=NS(value=""), accessHash=0)],
            userPeers=[NS(uid=1001, accessHash=111222333)],
        )
        self.assertEqual(resolve_user(response, "09121234567"), (1001, 111222333))

    def test_numeric_fallback_rejects_multiple_profiles(self):
        response = NS(
            users=[
                NS(id=101, nick=NS(value=""), accessHash=111),
                NS(id=102, nick=NS(value=""), accessHash=222),
            ],
            userPeers=[],
        )
        with self.assertRaises(CommonGroupsError) as raised:
            resolve_user(response, "09121234567")
        self.assertEqual(raised.exception.code, "ambiguous_user")

    def test_numeric_fallback_is_not_used_for_regular_usernames(self):
        response = NS(users=[NS(id=42, nick=NS(value=""), accessHash=123)], userPeers=[])
        with self.assertRaises(CommonGroupsError):
            resolve_user(response, "ali_6236")

    def test_numeric_handle_with_persian_and_arabic_digits_is_normalized(self):
        self.assertEqual(normalize_username(" @۰۹۱۲۱۲۳۴۵۶۷ "), "09121234567")
        self.assertEqual(normalize_username("@٠٩١٢١٢٣٤٥٦٧"), "09121234567")

    def test_profile_without_access_hash_is_not_accepted(self):
        response = NS(users=[NS(id=42, nick=NS(value="ali_6236"), accessHash=0)], userPeers=[])
        with self.assertRaises(CommonGroupsError) as raised:
            resolve_user(response, "ali_6236")
        self.assertEqual(raised.exception.code, "missing_access_hash")

    def test_empty_numeric_search_is_transient_and_skips_load_users(self):
        from bale import bale_pb2 as pb
        from common_groups.service import find_common_groups

        methods = []

        class FakeClient:
            async def call(self, service, method, request, timeout=None):
                methods.append(method)
                if method == "SearchContacts":
                    return pb.SearchContactsResponse()  # Bale returned nothing
                self.fail(f"Unexpected RPC method: {method}")

        with self.assertRaises(CommonGroupsError) as raised:
            asyncio.run(find_common_groups(FakeClient(), "09121234567"))
        self.assertEqual(raised.exception.code, "empty_user_lookup")
        self.assertEqual(methods, ["SearchContacts"])

    def test_numeric_resolution_reports_provenance_without_second_lookup(self):
        from bale import bale_pb2 as pb
        from common_groups.service import find_common_groups

        methods = []

        class FakeClient:
            async def call(self, service, method, request, timeout=None):
                methods.append(method)
                if method == "SearchContacts":
                    return pb.SearchContactsResponse(
                        userPeers=[pb.UserPeer(uid=1001, accessHash=111222333)]
                    )
                if method == "GetMutualGroups":
                    return pb.GetMutualGroupsResponse()
                self.fail(f"Unexpected RPC method: {method}")

        result = asyncio.run(find_common_groups(FakeClient(), "@09121234567"))
        self.assertEqual(methods, ["SearchContacts", "GetMutualGroups"])
        self.assertEqual(result["identifier_type"], "numeric")
        self.assertEqual(result["match_method"], "numeric_unique_profile")

    def test_regular_username_reports_exact_nick_match(self):
        from bale import bale_pb2 as pb
        from common_groups.service import find_common_groups

        class FakeClient:
            async def call(self, service, method, request, timeout=None):
                if method == "SearchContacts":
                    return pb.SearchContactsResponse(
                        users=[pb.User(id=42, nick=pb.StringValue(value="ali_6236"))],
                        userPeers=[pb.UserPeer(uid=42, accessHash=9876)],
                    )
                if method == "GetMutualGroups":
                    return pb.GetMutualGroupsResponse()
                self.fail(f"Unexpected RPC method: {method}")

        result = asyncio.run(find_common_groups(FakeClient(), "ali_6236"))
        self.assertEqual(result["identifier_type"], "username")
        self.assertEqual(result["match_method"], "exact_nick")

    def test_numeric_identifier_reaches_mutual_groups_rpc(self):
        from bale import bale_pb2 as pb
        from common_groups.service import find_common_groups

        expected_uid = 1001
        expected_hash = 111222333

        class FakeClient:
            def __init__(self):
                self.calls = []

            async def call(self, service, method, request, timeout=None):
                self.calls.append((service, method, request))
                if method == "SearchContacts":
                    return pb.SearchContactsResponse(
                        userPeers=[pb.UserPeer(uid=expected_uid, accessHash=expected_hash)]
                    )
                if method == "LoadUsers":
                    return pb.LoadUsersResponse(
                        users=[pb.User(id=expected_uid, nick=pb.StringValue(value=""))]
                    )
                if method == "GetMutualGroups":
                    return pb.GetMutualGroupsResponse()
                self.fail(f"Unexpected RPC method: {method}")

        client = FakeClient()
        result = asyncio.run(find_common_groups(client, "09121234567"))

        self.assertEqual(result["target"], "@09121234567")
        self.assertEqual(result["count"], 0)
        mutual_call = next(call for call in client.calls if call[1] == "GetMutualGroups")
        self.assertEqual(mutual_call[2].peer.uid, expected_uid)
        self.assertEqual(mutual_call[2].peer.accessHash, expected_hash)

    def test_groups_are_enriched_and_deduplicated(self):
        mutual = NS(groups=[NS(groupId=7, accessHash=77), NS(groupId=7, accessHash=77), NS(groupId=8, accessHash=88)])
        details = NS(groups=[NS(id=7, title="Sample group", nick=NS(value="sample_group"),
                                isMember=NS(value=True), membersCount=NS(value=123),
                                groupType=2, ownerUid=NS(value=42))])
        result = groups_from_response(mutual, details)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["title"], "Sample group")
        self.assertEqual(result[0]["username"], "sample_group")
        self.assertIsNone(result[0]["public_link"])
        self.assertTrue(result[0]["is_member"])
        self.assertEqual(result[0]["members_count"], 123)
        self.assertEqual(result[0]["owner_uid"], 42)
        self.assertEqual(result[1]["title"], "")
        self.assertIsNone(result[1]["public_link"])


if __name__ == "__main__":
    unittest.main()
