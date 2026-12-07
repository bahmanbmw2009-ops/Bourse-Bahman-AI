import json
import os
import urllib.request
from urllib.error import HTTPError, URLError

DEFAULT_CHANNEL_ID = "@Bourse_BahmanAI"
MAX_TELEGRAM_MESSAGE_LENGTH = 4096


def send_message(message):
    """Send a Telegram message using BOT_TOKEN from the environment."""
    if not isinstance(message, str):
        raise TypeError("Telegram message must be a string")
    if len(message) > MAX_TELEGRAM_MESSAGE_LENGTH:
        raise ValueError(
            f"Telegram message exceeds {MAX_TELEGRAM_MESSAGE_LENGTH} characters "
            f"({len(message)} received); split the report before sending"
        )

    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT_TOKEN environment variable is not configured")

    channel_id = os.environ.get("TELEGRAM_CHAT_ID") or DEFAULT_CHANNEL_ID
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": channel_id, "text": message, "disable_web_page_preview": True}
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        # Telegram returns a useful JSON description (e.g. chat not found,
        # bot is not a channel member) in the response body.
        details = error.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(
            f"Telegram HTTP {error.code}: {details or error.reason}"
        ) from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError(f"Telegram connection failed: {error}") from error
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API rejected the message: {result}")
    return result


if __name__ == "__main__":
    send_message("🚀 اتصال اولیه ربات Bourse Bahman AI با موفقیت انجام شد.")
