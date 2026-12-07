import os
import unittest
from unittest.mock import patch

from bot import MAX_TELEGRAM_MESSAGE_LENGTH, send_message


class TelegramMessageLimitTests(unittest.TestCase):
    def test_message_over_limit_is_rejected_before_credentials_are_checked(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, "exceeds 4096 characters"):
                send_message("x" * (MAX_TELEGRAM_MESSAGE_LENGTH + 1))

    def test_message_at_limit_passes_length_validation(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "BOT_TOKEN"):
                send_message("x" * MAX_TELEGRAM_MESSAGE_LENGTH)

    def test_short_message_passes_length_validation(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "BOT_TOKEN"):
                send_message("گزارش روزانه بورس")

    def test_non_string_message_is_rejected(self):
        with self.assertRaisesRegex(TypeError, "must be a string"):
            send_message(None)


if __name__ == "__main__":
    unittest.main()
