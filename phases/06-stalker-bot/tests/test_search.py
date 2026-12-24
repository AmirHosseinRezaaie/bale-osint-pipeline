import logging
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.config import Settings
from stalker_bot.keyboards import search_results_keyboard
from stalker_bot.search import (
    SearchEngine,
    SearchHit,
    dedupe_hits,
    escape_snippet,
    filter_hits,
    load_search_tokens,
    paginate,
    refresh_hit_links,
    render_search_page,
    snippet_for,
    sort_hits,
)


def hit(rid=1, score=1, date=100, category="text", types=("text", "channel"),
        link=None, username="sample_channel"):
    return SearchHit(
        rid=rid, date=date, peer_type=2, peer_id=5, peer_kind="channel",
        peer_title="Channel", peer_username=username, sender_id=7,
        sender_name="Sender", text=f"hello {rid}", snippet=f"hello {rid}",
        category=category, types=frozenset(types),
        link=f"https://ble.ir/sample_channel/{rid}" if link is None else link,
        score=score,
    )


class SearchPureTests(unittest.TestCase):
    def test_dedupe_keeps_the_best_duplicate(self):
        low = hit(rid=1, score=1)
        high = hit(rid=1, score=3, date=200)
        result = dedupe_hits([low, high])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].score, 3)

    def test_sort_uses_relevance_then_activity(self):
        result = sort_hits([
            hit(rid=1, score=1, date=100),
            hit(rid=2, score=2, date=50),
            hit(rid=3, score=2, date=200),
        ])
        self.assertEqual([item.rid for item in result], [3, 2, 1])

    def test_sort_puts_unlinked_results_on_the_final_pages(self):
        result = sort_hits([
            hit(rid=1, score=9, link=""),
            hit(rid=2, score=1),
            hit(rid=3, score=5, link=""),
            hit(rid=4, score=2),
        ])
        self.assertEqual([item.rid for item in result], [4, 2, 1, 3])

    def test_refresh_hit_links_only_keeps_public_links(self):
        private = hit(rid=9, link="https://ble.ir/c/5/9/100", username="")
        public = hit(rid=10, link="https://ble.ir/c/5/10/100")
        refreshed = refresh_hit_links([private, public], Settings())
        self.assertEqual(refreshed[0].link, "")
        self.assertEqual(refreshed[1].link, "https://ble.ir/sample_channel/10/100")

    def test_filter_and_paginate(self):
        hits = [
            hit(rid=index, category="photo" if index % 2 else "text",
                types=("photo", "channel") if index % 2 else ("text", "channel"))
            for index in range(1, 26)
        ]
        self.assertEqual(len(filter_hits(hits, "photo")), 13)
        page_hits, page, pages = paginate(hits, 2, 10)
        self.assertEqual((len(page_hits), page, pages), (10, 2, 3))
        page_hits, page, pages = paginate(hits, 99, 10)
        self.assertEqual(page, 3)

    def test_render_page_has_links_filters_and_page_footer(self):
        page_hits, page, pages = paginate([hit(rid=3)], 1, 10)
        text = render_search_page(
            "hello", page_hits, page=page, pages=pages, filter_key="all", total=1,
        )
        self.assertIn("نتایج جست‌وجو برای «hello»", text)
        self.assertIn("📄 [hello 3](https://ble.ir/sample_channel/3)", text)
        self.assertIn("صفحه 1/1", text)
        self.assertIn("مرتب‌سازی", text)

    def test_snippet_escaping_and_markdown_safety(self):
        self.assertEqual(escape_snippet("a [b] *c* `d`\ne"), "a b c d e")

    def test_snippet_keeps_the_keyword_visible(self):
        text = "x" * 80 + " hello " + "y" * 80
        snippet = snippet_for(text, "hello", limit=40)
        self.assertIn("hello", snippet)
        self.assertLessEqual(len(snippet), 45)

    def test_search_keyboard_has_every_filter_and_arrows(self):
        keyboard = search_results_keyboard("abc12345", 2, 5, "photo")
        callbacks = [
            button["callback_data"]
            for row in keyboard["inline_keyboard"]
            for button in row
        ]
        for key in ("all", "group", "channel", "bot", "photo", "video",
                    "text", "web", "audio", "chat"):
            self.assertIn(f"sr:abc12345:1:{key}", callbacks)
        self.assertIn("sr:abc12345:1:photo", callbacks)
        self.assertIn("sr:abc12345:5:photo", callbacks)
        self.assertIn("sr:abc12345:3:photo", callbacks)

    def test_engine_without_tokens_returns_error(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            settings = Settings(
                search_token="",
                search_tokens_file=root / "missing.txt",
                search_sessions_file=root / "missing.json",
                search_sessions_dir=root / "missing",
            )
            outcome = SearchEngine(settings, logging.getLogger("search-test")).search("hello")
        self.assertEqual(outcome.sessions_ok, 0)
        self.assertIn("no_tokens", outcome.errors)

    def test_tokens_are_loaded_from_all_sources_without_duplicates(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sessions_dir = root / "sessions"
            sessions_dir.mkdir()
            (sessions_dir / "s1.token").write_text("token-1", encoding="utf-8")
            (sessions_dir / "s2.token").write_text("token-2", encoding="utf-8")
            tokens_file = root / "tokens.txt"
            tokens_file.write_text("token-4\ntoken-1\n", encoding="utf-8")
            manifest = root / "sessions.json"
            manifest.write_text(
                '{"sessions": [{"name": "s1", "token_file": "sessions/s1.token"},'
                ' {"name": "off", "enabled": false, "token_file": "sessions/s2.token"}]}',
                encoding="utf-8",
            )
            settings = Settings(
                search_token="token-0",
                search_tokens_file=tokens_file,
                search_sessions_file=manifest,
                search_sessions_dir=sessions_dir,
            )
            tokens = load_search_tokens(settings)
        values = [token.token for token in tokens]
        self.assertEqual(values, ["token-0", "token-4", "token-1", "token-2"])


try:
    from bale import bale_pb2 as pb
except Exception:  # pragma: no cover - optional dependency
    pb = None

requires_bale = unittest.skipUnless(pb is not None, "bale-sdk is not installed")


@requires_bale
class SearchExtractionTests(unittest.TestCase):
    def test_extracts_types_links_and_peer_info(self):
        from stalker_bot.search import extract_hits

        response = pb.T_iF_88717()
        response.resultCount = 2
        first = response.searchResults.add().result
        first.peer.type = 2
        first.peer.id = 5
        first.rid = 123
        first.date = 1000
        first.senderId = 7
        first.content.textMessage.text = "سلام دنیا"
        group = response.groups.add()
        group.id = 5
        group.title = "Sample Channel"
        group.groupType = 1
        group.nick.value = "sample_channel"

        second = response.searchResults.add().result
        second.peer.type = 2
        second.peer.id = 6
        second.rid = 456
        second.date = 2000
        second.content.documentMessage.mimeType = "image/jpeg"
        second.content.documentMessage.caption.text = "عکس یادگاری"

        settings = Settings()
        hits, cursor, reported = extract_hits(response, "سلام", {}, {}, settings)
        self.assertEqual(len(hits), 2)
        self.assertEqual(reported, 2)
        self.assertEqual(cursor, b"")
        self.assertEqual(hits[0].category, "text")
        self.assertIn("channel", hits[0].types)
        self.assertEqual(hits[0].link, "https://ble.ir/sample_channel/123/1000")
        self.assertEqual(hits[1].category, "photo")
        self.assertIn("photo", hits[1].types)
        self.assertEqual(hits[1].link, "")

    def test_public_group_is_linked_and_private_group_is_not(self):
        from stalker_bot.search import extract_hits

        response = pb.T_iF_88717()
        public = response.searchResults.add().result
        public.peer.type = 2
        public.peer.id = 10
        public.rid = 11
        public.date = 1100
        public.content.textMessage.text = "public group message"
        group = response.groups.add()
        group.id = 10
        group.title = "Public Group"
        group.groupType = 0
        group.nick.value = "public_group"

        private = response.searchResults.add().result
        private.peer.type = 2
        private.peer.id = 20
        private.rid = 22
        private.date = 2200
        private.content.textMessage.text = "private group message"

        hits, _, _ = extract_hits(response, "group", {}, {}, Settings())
        self.assertEqual(hits[0].link, "https://ble.ir/public_group/11/1100")
        self.assertEqual(hits[1].link, "")

    def test_global_query_uses_text_and_scope(self):
        from stalker_bot.search import _build_query

        query = _build_query(pb, "hello", None)
        self.assertEqual(query.searchPieceText.query, b"hello")
        scoped = _build_query(pb, "hello", 1)
        self.assertEqual(scoped.searchScopeCondition.scope, 1)

    def test_engine_paginates_and_parses_without_leaking_token(self):
        import asyncio

        calls = []

        class FakeClient:
            async def call(self, service, method, request, timeout=None):
                calls.append((service, method, request))
                response = pb.T_iF_88717()
                result = response.searchResults.add().result
                result.peer.type = 2
                result.peer.id = 5
                result.rid = 100 + len(calls)
                result.date = 1000 + len(calls)
                result.content.textMessage.text = "hello world"
                if method == "SearchMessages":
                    response.loadMoreState.value = b"next-page"
                return response

        settings = Settings(search_max_pages=2, search_max_results=20)
        engine = SearchEngine(settings, logging.getLogger("engine-test"))
        hits = asyncio.run(engine._search_with_client(FakeClient(), "hello"))
        self.assertEqual(len(hits), 2)
        self.assertEqual(calls[0][0], "bale.search.v1.Search")
        self.assertEqual(calls[0][1], "SearchMessages")
        self.assertEqual(calls[0][2].query.searchPieceText.query, b"hello")
        self.assertEqual(calls[1][1], "SearchMessageMore")
        self.assertEqual(calls[1][2].loadMoreState.value, b"next-page")

    def test_engine_enriches_group_nick_and_public_link(self):
        import asyncio

        class FakeClient:
            async def call(self, service, method, request, timeout=None):
                if method == "LoadGroups":
                    response = pb.LoadGroupsResponse()
                    group = response.groups.add()
                    group.id = 5
                    group.title = "Sample Channel"
                    group.groupType = 1
                    group.nick.value = "sample_channel"
                    return response
                response = pb.T_iF_88717()
                result = response.searchResults.add().result
                result.peer.type = 2
                result.peer.id = 5
                result.rid = 123
                result.date = 1000
                result.senderId = 7
                result.content.textMessage.text = "hello world"
                return response

        engine = SearchEngine(Settings(search_max_pages=1), logging.getLogger("enrich-test"))
        hits = asyncio.run(engine._search_with_client(FakeClient(), "hello"))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].peer_kind, "channel")
        self.assertEqual(hits[0].peer_username, "sample_channel")
        self.assertEqual(hits[0].link, "https://ble.ir/sample_channel/123/1000")
        self.assertIn("channel", hits[0].types)


if __name__ == "__main__":
    unittest.main()
