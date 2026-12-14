import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common_groups.auth import login


class AuthTests(unittest.TestCase):
    @patch("common_groups.auth.save_token")
    @patch("bale.auth.login")
    def test_login_saves_only_phase_two_token_when_requested(self, mock_login, mock_save):
        mock_login.return_value = SimpleNamespace(access_token="test", user_id=123)
        token = login("12345", save=True)
        self.assertEqual(token, "test")
        mock_save.assert_called_once_with("test")

    @patch("common_groups.auth.save_token")
    @patch("bale.auth.login")
    def test_no_save_keeps_token_in_memory(self, mock_login, mock_save):
        mock_login.return_value = SimpleNamespace(access_token="test", user_id=123)
        token = login("12345", save=False)
        self.assertEqual(token, "test")
        mock_save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
