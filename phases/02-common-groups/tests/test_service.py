import sys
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
