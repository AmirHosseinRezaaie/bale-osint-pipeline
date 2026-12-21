import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collection.service import (
    CollectionError,
    describe_content,
    diagnose_search,
    ensure_group_handle,
    history_page,
    is_numeric_identifier,
    message_from_history,
    message_from_search,
    normalize_username,
    resolve_target,
    sample_content_variants,
    search_page,
)

try:
    from bale import bale_pb2 as pb
except Exception:  # pragma: no cover - bale-sdk is optional for the offline suite
    pb = None

BALE_AVAILABLE = pb is not None
requires_bale = unittest.skipUnless(BALE_AVAILABLE, "bale-sdk is not installed")


class IdentifierTests(unittest.TestCase):
    def test_normalize_username(self):
        self.assertEqual(normalize_username(" @sample_user "), "sample_user")

    def test_numeric_identifier_is_recognized(self):
        self.assertTrue(is_numeric_identifier("09121234567"))
        self.assertFalse(is_numeric_identifier("ali_6236"))
        self.assertFalse(is_numeric_identifier(""))

    def test_digits_are_normalized_only_for_pure_digit_handles(self):
        self.assertEqual(normalize_username(" @۰۹۱۲۱۲۳۴۵۶۷ "), "09121234567")
        self.assertEqual(normalize_username("@٠٩١٢١٢٣٤٥٦٧"), "09121234567")
        self.assertEqual(normalize_username("ali_6236"), "ali_6236")

    def test_invalid_identifiers_are_rejected(self):
        for value in ("", "@@bad", "https://ble.ir/x", "bad name"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                normalize_username(value)


class FakeClient:
    def __init__(self, response=None):
        self.response = response
        self.calls: list[tuple[str, str, object]] = []

    async def call(self, service, method, request, timeout=None):
        self.calls.append((service, method, request))
        return self.response


@requires_bale
class ContentTests(unittest.TestCase):
    def test_text_plain_and_long(self):
        self.assertEqual(
            describe_content(pb.Message(textMessage=pb.TextMessage(text="hello"))),
            ("text", "hello", None, "textMessage"),
        )
        self.assertEqual(
            describe_content(pb.Message(longTextMessage=pb.LongTextMessage(text="long"))),
            ("text", "long", None, "longTextMessage"),
        )

    def test_media_reports_caption_and_dimensions(self):
        media = pb.Media(mimeType="image/jpeg", name="p.jpg", fileSize=9, fileId=7, accessHash=8,
                         caption=pb.TextMessage(text="caption"))
        media.ext.documentExPhoto.w = 640
        media.ext.documentExPhoto.h = 480
        kind, text, info, variant = describe_content(pb.Message(documentMessage=media))
        self.assertEqual(kind, "media")
        self.assertEqual(text, "caption")
        self.assertEqual(variant, "documentMessage")
        self.assertEqual(info["kind"], "photo")
        self.assertEqual(info["width"], 640)
        self.assertEqual(info["height"], 480)
        self.assertEqual(info["mime"], "image/jpeg")
        self.assertEqual(info["caption"], "caption")

    def test_other_variants_are_classified(self):
        empty = pb.Message()
        empty.emptyMessage.SetInParent()
        self.assertEqual(describe_content(empty), ("empty", None, None, "emptyMessage"))
        sticker = pb.Message()
        sticker.stickerMessage.SetInParent()
        self.assertEqual(describe_content(sticker), ("sticker", None, None, "stickerMessage"))
        service = pb.Message()
        service.serviceMessage.text = "joined"
        self.assertEqual(describe_content(service), ("service", "joined", None, "serviceMessage"))
        poll = pb.Message()
        poll.pollMessage.SetInParent()
        self.assertEqual(describe_content(poll), ("poll", None, None, "pollMessage"))
        self.assertEqual(describe_content(None), ("empty", None, None, None))


@requires_bale
class ResolveTargetTests(unittest.TestCase):
    def test_exact_nick_match(self):
        client = FakeClient(pb.SearchContactsResponse(
            users=[pb.User(id=42, nick=pb.StringValue(value="sample_user_01"))],
            userPeers=[pb.UserPeer(uid=42, accessHash=9876)],
        ))
        resolved = asyncio.run(resolve_target(client, "@sample_user_01"))
        self.assertEqual((resolved.uid, resolved.method, resolved.access_hash), (42, "exact_nick", 9876))
        self.assertEqual(client.calls[0][1], "SearchContacts")

    def test_numeric_handle_accepts_one_profile_without_matching_nick(self):
        client = FakeClient(pb.SearchContactsResponse(
            users=[pb.User(id=1001, nick=pb.StringValue(value="real_name"))],
            userPeers=[pb.UserPeer(uid=1001, accessHash=9)],
        ))
        resolved = asyncio.run(resolve_target(client, "09121234567"))
        self.assertEqual((resolved.uid, resolved.method, resolved.access_hash),
                         (1001, "numeric_unique_profile", 9))

    def test_empty_numeric_result_stays_transient(self):
        client = FakeClient(pb.SearchContactsResponse())
        with self.assertRaises(CollectionError) as raised:
            asyncio.run(resolve_target(client, "09121234567"))
        self.assertEqual(raised.exception.code, "empty_user_lookup")

    def test_numeric_ambiguity_is_reported(self):
        client = FakeClient(pb.SearchContactsResponse(
            users=[pb.User(id=1), pb.User(id=2)],
        ))
        with self.assertRaises(CollectionError) as raised:
            asyncio.run(resolve_target(client, "09121234567"))
        self.assertEqual(raised.exception.code, "ambiguous_target")

    def test_regular_username_without_exact_match_is_not_found(self):
        client = FakeClient(pb.SearchContactsResponse(
            users=[pb.User(id=7, nick=pb.StringValue(value="sample_user_01x"))],
        ))
        with self.assertRaises(CollectionError) as raised:
            asyncio.run(resolve_target(client, "sample_user_01"))
        self.assertEqual(raised.exception.code, "target_not_found")


class _ScriptedClient:
    """Dispatch RPCs by method name and record every call."""

    def __init__(self, handlers):
        self.handlers = handlers
        self.calls: list[tuple[str, object]] = []

    async def call(self, service, method, request, timeout=None):
        self.calls.append((method, request))
        handler = self.handlers.get(method)
        if handler is None:
            raise AssertionError(f"unexpected RPC method: {method}")
        return handler(request)


@requires_bale
class ResolveChainTests(unittest.TestCase):
    """Regression tests for the peer-only SearchContacts shape seen in practice."""

    def test_peer_only_search_contacts_is_verified_by_profile(self):
        def full_user(request):
            self.assertEqual(request.peer.uid, 1001)
            response = pb.GetFullUserResponse()
            response.fullUser.id = 1001
            response.fullUser.nick.value = "sample_user_01"
            response.fullUser.accessHash = 9
            return response

        client = _ScriptedClient({
            "SearchContacts": lambda request: pb.SearchContactsResponse(
                userPeers=[pb.UserPeer(uid=1001, accessHash=9)],
            ),
            "GetFullUser": full_user,
        })
        resolved = asyncio.run(resolve_target(client, "@sample_user_01"))
        self.assertEqual((resolved.uid, resolved.method), (1001, "profile_nick"))
        self.assertEqual([method for method, _ in client.calls], ["SearchContacts", "GetFullUser"])

    def test_unverified_peer_falls_back_to_member_search(self):
        def full_user(request):
            response = pb.GetFullUserResponse()
            response.fullUser.id = request.peer.uid
            response.fullUser.nick.value = "sample_user_01" if request.peer.uid == 6 else "someone_else"
            return response

        def members(request):
            self.assertEqual(request.query.query, b"sample_user_01")
            self.assertEqual((request.exPeer.type, request.exPeer.id), (2, 123456))
            response = pb.SearchMembersResponse()
            response.users.add(uid=6, accessHash=0)
            return response

        client = _ScriptedClient({
            "SearchContacts": lambda request: pb.SearchContactsResponse(
                userPeers=[pb.UserPeer(uid=5, accessHash=1)],
            ),
            "GetFullUser": full_user,
            "SearchMembers": members,
        })
        resolved = asyncio.run(resolve_target(client, "sample_user_01", group_hints=[123456]))
        self.assertEqual((resolved.uid, resolved.method), (6, "profile_nick"))
        self.assertEqual(
            [method for method, _ in client.calls],
            ["SearchContacts", "GetFullUser", "SearchMembers", "GetFullUser"],
        )

    def test_global_peer_search_is_the_last_resort(self):
        response = pb.SearchPeerResponse()
        result = response.searchResults.add()
        result.peer.type = 1
        result.peer.id = 7

        def full_user(request):
            full = pb.GetFullUserResponse()
            full.fullUser.id = request.peer.uid
            full.fullUser.nick.value = "sample_user_01"
            return full

        client = _ScriptedClient({
            "SearchContacts": lambda request: pb.SearchContactsResponse(),
            "SearchPeer": lambda request: response,
            "GetFullUser": full_user,
        })
        resolved = asyncio.run(resolve_target(client, "sample_user_01"))
        self.assertEqual((resolved.uid, resolved.method), (7, "profile_nick"))
        self.assertEqual(
            [method for method, _ in client.calls],
            ["SearchContacts", "SearchPeer", "GetFullUser"],
        )

    def test_ambiguous_verified_profiles_are_rejected(self):
        def full_user(request):
            full = pb.GetFullUserResponse()
            full.fullUser.id = request.peer.uid
            full.fullUser.nick.value = "sample_user_01"
            return full

        client = _ScriptedClient({
            "SearchContacts": lambda request: pb.SearchContactsResponse(
                userPeers=[pb.UserPeer(uid=5, accessHash=0), pb.UserPeer(uid=6, accessHash=0)],
            ),
            "GetFullUser": full_user,
        })
        with self.assertRaises(CollectionError) as raised:
            asyncio.run(resolve_target(client, "sample_user_01"))
        self.assertEqual(raised.exception.code, "ambiguous_target")

    def test_missing_profile_ends_in_target_not_found(self):
        def full_user(request):
            full = pb.GetFullUserResponse()
            full.fullUser.id = request.peer.uid
            full.fullUser.nick.value = "someone_else"
            return full

        client = _ScriptedClient({
            "SearchContacts": lambda request: pb.SearchContactsResponse(
                userPeers=[pb.UserPeer(uid=5, accessHash=0)],
            ),
            "GetFullUser": full_user,
            "SearchPeer": lambda request: pb.SearchPeerResponse(),
        })
        with self.assertRaises(CollectionError) as raised:
            asyncio.run(resolve_target(client, "sample_user_01"))
        self.assertEqual(raised.exception.code, "target_not_found")


@requires_bale
class GroupHandleTests(unittest.TestCase):
    def test_known_hash_skips_the_extra_rpc(self):
        client = FakeClient()
        handle = asyncio.run(ensure_group_handle(client, 5, 77))
        self.assertEqual((handle.group_id, handle.access_hash), (5, 77))
        self.assertEqual(client.calls, [])

    def test_missing_hash_is_loaded_from_group_details(self):
        response = pb.GetFullGroupResponse()
        response.fullGroup.id = 5
        response.fullGroup.accessHash = 77
        response.fullGroup.title = "Group A"
        response.fullGroup.isMember.value = True
        client = FakeClient(response)
        handle = asyncio.run(ensure_group_handle(client, 5, 0))
        self.assertEqual((handle.access_hash, handle.title, handle.is_member), (77, "Group A", True))
        request = client.calls[0][2]
        self.assertEqual(request.peer.groupId, 5)
        self.assertEqual(request.peer.accessHash, 1)

    def test_absent_group_details_are_an_error(self):
        client = FakeClient(None)
        with self.assertRaises(CollectionError) as raised:
            asyncio.run(ensure_group_handle(client, 5, 0))
        self.assertEqual(raised.exception.code, "group_unavailable")


def _search_response(messages, *, state=None, total=0):
    response = pb.T_iF_88717(resultCount=total)
    for rid, date, sender, text in messages:
        response.searchResults.append(pb.SearchResult(result=pb.T_U_34523(
            rid=rid, date=date, senderId=sender,
            peer=pb.Bot(type=2, id=5),
            content=pb.Message(textMessage=pb.TextMessage(text=text)),
        )))
    if state is not None:
        response.loadMoreState.value = state
    return response


@requires_bale
class SearchPageTests(unittest.TestCase):
    def test_first_page_builds_the_sender_filter_and_pages(self):
        client = FakeClient(_search_response(
            [(11, 111, 1001, "first"), (12, 112, 999, "other")],
            state=b"cursor-1", total=310,
        ))
        page = asyncio.run(search_page(
            client, group_id=5, group_access_hash=0, sender_uid=1001,
        ))
        self.assertEqual(client.calls[0][1], "SearchMessages")
        request = client.calls[0][2]
        branches = list(request.query.searchOrCondition.orQuery)
        self.assertEqual(len(branches), 2)
        self.assertEqual(branches[0].searchSender.userId, 1001)
        self.assertEqual(branches[1].searchPeerCondition.peer.type, 2)
        self.assertEqual(branches[1].searchPeerCondition.peer.id, 5)
        self.assertEqual(branches[1].searchPeerCondition.peer.accessHash, 1)
        self.assertEqual([message["rid"] for message in page.messages], [11])
        self.assertEqual(page.messages[0]["text"], "first")
        self.assertEqual(page.skipped, 1)
        self.assertEqual(page.next_state, b"cursor-1")
        self.assertEqual(page.reported_total, 310)

    def test_next_page_reuses_the_cursor_and_query(self):
        client = FakeClient(_search_response([(13, 113, 1001, "second")]))
        page = asyncio.run(search_page(
            client, group_id=5, group_access_hash=77, sender_uid=1001,
            load_more_state=b"cursor-1",
        ))
        self.assertEqual(client.calls[0][1], "SearchMessageMore")
        request = client.calls[0][2]
        self.assertEqual(request.loadMoreState.value, b"cursor-1")
        branches = list(request.query.searchOrCondition.orQuery)
        self.assertEqual(branches[0].searchSender.userId, 1001)
        self.assertEqual(branches[1].searchPeerCondition.peer.id, 5)
        self.assertEqual(branches[1].searchPeerCondition.peer.accessHash, 77)
        self.assertIsNone(page.next_state)
        self.assertEqual(len(page.messages), 1)

    def test_empty_response_is_transient(self):
        client = FakeClient(None)
        with self.assertRaises(CollectionError) as raised:
            asyncio.run(search_page(client, group_id=5, group_access_hash=1, sender_uid=1001))
        self.assertEqual(raised.exception.code, "empty_search_page")

    def test_search_hit_without_result_is_skipped(self):
        response = pb.T_iF_88717()
        response.searchResults.append(pb.SearchResult())
        page = asyncio.run(search_page(FakeClient(response), group_id=5,
                                       group_access_hash=1, sender_uid=1001))
        self.assertEqual(page.messages, [])
        self.assertEqual(page.skipped, 1)

    def test_search_hit_from_another_group_is_rejected(self):
        response = pb.T_iF_88717()
        response.searchResults.append(pb.SearchResult(result=pb.T_U_34523(
            rid=14, date=114, senderId=1001, peer=pb.Bot(type=2, id=99),
        )))
        page = asyncio.run(search_page(
            FakeClient(response), group_id=5, group_access_hash=1, sender_uid=1001,
        ))
        self.assertEqual(page.messages, [])
        self.assertEqual(page.skipped, 1)

    def test_search_probe_compares_sender_and_scope_variants_without_content(self):
        response = _search_response([(11, 111, 1001, "private text")], total=1)
        client = FakeClient(response)
        rows = asyncio.run(diagnose_search(
            client, group_id=5, group_access_hash=77, sender_uid=1001,
        ))
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[0]["variant"], "or_sender_peer")
        self.assertEqual(rows[1]["variant"], "sender_only")
        self.assertEqual(rows[2]["variant"], "peer_only")
        self.assertEqual(rows[3]["variant"], "sender_plus_peer")
        self.assertEqual(rows[3]["sender_and_group_matches"], 1)
        self.assertEqual(len(client.calls), 10)
        self.assertTrue(all(call[1] == "SearchMessages" for call in client.calls))

    def test_search_probe_can_compare_a_known_text_phrase(self):
        client = FakeClient(_search_response([(11, 111, 1001, "known")], total=1))
        rows = asyncio.run(diagnose_search(
            client, group_id=5, group_access_hash=77, sender_uid=1001,
            probe_text="known phrase",
        ))
        self.assertEqual(len(rows), 14)
        text_request = client.calls[-1][2]
        self.assertEqual(text_request.query.searchPieceText.query, b"known phrase")

    def test_negative_rids_are_kept(self):
        response = pb.T_iF_88717()
        response.searchResults.append(pb.SearchResult(result=pb.T_U_34523(
            rid=-4829004474267256971, date=115, senderId=1001, peer=pb.Bot(type=2, id=5),
            content=pb.Message(textMessage=pb.TextMessage(text="neg")),
        )))
        page = asyncio.run(search_page(
            FakeClient(response), group_id=5, group_access_hash=1, sender_uid=1001,
        ))
        self.assertEqual([m["rid"] for m in page.messages], [-4829004474267256971])

    def test_search_respects_the_date_window(self):
        client = FakeClient(_search_response([
            (11, 1000, 1001, "new"),
            (12, 900, 1001, "keep"),
            (13, 800, 1001, "old"),
        ]))
        page = asyncio.run(search_page(
            client, group_id=5, group_access_hash=1, sender_uid=1001,
            from_date=950, since_date=850,
        ))
        self.assertEqual([m["rid"] for m in page.messages], [12])
        self.assertEqual(page.oldest_date, 800)

    def test_content_diagnostics_counts_variants_without_text(self):
        response = pb.LoadHistoryResponse()
        first = response.history.add()
        first.rid = 1
        first.date = 100
        first.senderUid = 1001
        first.message.textMessage.text = "private text"
        second = response.history.add()
        second.rid = 2
        second.date = 90
        second.senderUid = 1001
        second.message.documentMessage.mimeType = "image/jpeg"
        third = response.history.add()
        third.rid = 3
        third.date = 80
        third.senderUid = 1001
        third.message.emptyMessage.SetInParent()

        counts = asyncio.run(sample_content_variants(
            FakeClient(response), group_id=5, group_access_hash=1, pages=1,
        ))
        self.assertEqual(counts, {
            "text/textMessage": 1,
            "media/documentMessage": 1,
            "empty/emptyMessage": 1,
        })


@requires_bale
class HistoryPageTests(unittest.TestCase):
    def _response(self, entries):
        response = pb.LoadHistoryResponse()
        for rid, date, sender, text in entries:
            entry = response.history.add()
            entry.rid = rid
            entry.date = date
            entry.senderUid = sender
            entry.message.textMessage.text = text
        return response

    def test_only_the_target_sender_is_kept_and_dates_advance(self):
        client = FakeClient(self._response([
            (1, 100, 1001, "mine"),
            (2, 90, 999, "other"),
        ]))
        page = asyncio.run(history_page(
            client, group_id=5, group_access_hash=0, sender_uid=1001,
            before_date=None, limit=20,
        ))
        request = client.calls[0][2]
        self.assertEqual(client.calls[0][1], "LoadHistory")
        self.assertEqual((request.peer.type, request.peer.id, request.peer.accessHash), (2, 5, 1))
        self.assertEqual(request.date, -1)
        self.assertEqual(request.loadMode, 2)
        self.assertEqual(request.limit, 20)
        self.assertEqual([message["rid"] for message in page.messages], [1])
        self.assertEqual(page.skipped, 1)
        self.assertEqual(page.before_date, 90)

    def test_history_request_never_exceeds_forty_entries(self):
        client = FakeClient(self._response([(1, 100, 1001, "mine")]))
        asyncio.run(history_page(
            client, group_id=5, group_access_hash=1, sender_uid=1001, limit=100,
        ))
        self.assertEqual(client.calls[0][2].limit, 40)

    def test_no_progress_ends_the_pagination(self):
        page = asyncio.run(history_page(
            FakeClient(self._response([(1, 100, 1001, "mine")])),
            group_id=5, group_access_hash=1, sender_uid=1001, before_date=100,
        ))
        self.assertIsNone(page.before_date)

    def test_since_date_filters_old_messages_and_stops_scanning(self):
        client = FakeClient(self._response([
            (1, 1000, 1001, "new"),
            (2, 900, 1001, "keep"),
            (3, 800, 1001, "old"),
        ]))
        page = asyncio.run(history_page(
            client, group_id=5, group_access_hash=1, sender_uid=1001,
            before_date=None, limit=20, since_date=850,
        ))
        self.assertEqual([message["rid"] for message in page.messages], [1, 2])
        self.assertIsNone(page.before_date)

    def test_negative_rids_are_kept_in_history(self):
        response = pb.LoadHistoryResponse()
        entry = response.history.add()
        entry.rid = -4829004474267256971
        entry.date = 100
        entry.senderUid = 1001
        entry.message.textMessage.text = "neg"
        page = asyncio.run(history_page(
            FakeClient(response), group_id=5, group_access_hash=1, sender_uid=1001,
        ))
        self.assertEqual([message["rid"] for message in page.messages], [-4829004474267256971])


@requires_bale
class MessageMappingTests(unittest.TestCase):
    def test_search_message_record(self):
        hit = pb.T_U_34523(rid=1, date=2, senderId=3, content=pb.Message(
            textMessage=pb.TextMessage(text="hi")))
        record = message_from_search(hit, 5, group_access_hash=77, sender_access_hash=99)
        self.assertEqual(record["rid"], 1)
        self.assertEqual(record["group_id"], 5)
        self.assertEqual(record["source"], "search")
        self.assertEqual(record["text"], "hi")
        self.assertIsNone(record["reply_to_rid"])
        self.assertEqual((record["access_hash"], record["sender_access_hash"]), (77, 99))
        self.assertEqual(record["link"], "https://ble.ir/c/5/1/2")

    def test_search_message_record_uses_public_group_link(self):
        hit = pb.T_U_34523(rid=1, date=2, senderId=3, content=pb.Message(
            textMessage=pb.TextMessage(text="hi")))
        record = message_from_search(
            hit, 5, group_access_hash=77, group_username="@sample_room",
            group_type=1,
        )
        self.assertEqual(record["link"], "https://ble.ir/sample_room/1/2")

    def test_group_username_without_channel_type_uses_private_link(self):
        hit = pb.T_U_34523(rid=1, date=2, senderId=3, content=pb.Message(
            textMessage=pb.TextMessage(text="hi")))
        record = message_from_search(
            hit, 5, group_access_hash=77, group_username="@sample_room",
            group_type=0,
        )
        self.assertEqual(record["link"], "https://ble.ir/c/5/1/2")

    def test_history_message_record_keeps_reply_and_edit(self):
        entry = pb.History(rid=1, date=2, senderUid=3)
        entry.message.textMessage.text = "hi"
        entry.quotedMessage.messageId.value = 55
        entry.editedAt.value = 1700000000000
        record = message_from_history(entry, 5, group_access_hash=77, sender_access_hash=99)
        self.assertEqual(record["source"], "history")
        self.assertEqual(record["reply_to_rid"], 55)
        self.assertEqual(record["edited_at"], 1700000000000)
        self.assertEqual((record["access_hash"], record["sender_access_hash"]), (77, 99))
        self.assertEqual(record["link"], "https://ble.ir/c/5/1/2")


if __name__ == "__main__":
    unittest.main()
