import json
import os
import urllib.request
from urllib.error import HTTPError, URLError

DEFAULT_CHANNEL_ID = "@Bourse_BahmanAI"


def send_message(message):
    """Send a Telegram message using BOT_TOKEN from the environment."""
    token = os.environ.get("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT_TOKEN environment variable is not configured")

    channel_id = os.environ.get("TELEGRAM_CHAT_ID", DEFAULT_CHANNEL_ID)
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": channel_id, "text": message, "disable_web_page_preview": True}
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError) as error:
        raise RuntimeError(f"Telegram request failed: {error}") from error
    if not result.get("ok"):
        raise RuntimeError(f"Telegram API rejected the message: {result}")
    return result


if __name__ == "__main__":
    send_message("🚀 اتصال اولیه ربات Bourse Bahman AI با موفقیت انجام شد.")
