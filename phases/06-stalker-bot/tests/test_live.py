import logging
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from stalker_bot.config import Settings
from stalker_bot.live import LiveStalkError, LiveStalkService
from stalker_bot.search import SessionToken
from stalker_bot.stalk import StalkDataError, build_report


class LiveStalkTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings()
        self.service = LiveStalkService(self.settings, logging.getLogger("live-test"))
        self.report = build_report(
            identifier="sample_target", username="sample_target", uid="123",
            groups=[], messages=[],
        )

    def test_without_tokens_explains_the_local_token_location(self):
        with patch("stalker_bot.live.load_search_tokens", return_value=[]):
            with self.assertRaises(StalkDataError) as raised:
                self.service.collect("sample_target")
        self.assertIn("sessions/tokens.txt", str(raised.exception))

    def test_tries_the_next_session_when_the_first_fails(self):
        tried = []

        async def fake_collect(identifier, token):
            tried.append(token)
            if token == "bad-token":
                raise LiveStalkError("session failed", "auth_error")
            return self.report

        tokens = [
            SessionToken("first", "bad-token"),
            SessionToken("second", "good-token"),
        ]
        with patch("stalker_bot.live.load_search_tokens", return_value=tokens), \
                patch.object(self.service, "_collect_with_token", side_effect=fake_collect):
            report = self.service.collect("sample_target")
        self.assertEqual(report.username, "sample_target")
        self.assertEqual(tried, ["bad-token", "good-token"])


if __name__ == "__main__":
    unittest.main()
