import os
import json
import urllib.request

BOT_TOKEN = os.environ["BOT_TOKEN"]
CHANNEL_ID = "@Bourse_BahmanAI"

def send_message(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    data = {
        "chat_id": CHANNEL_ID,
        "text": message
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )

    with urllib.request.urlopen(request) as response:
        print(response.read().decode("utf-8"))

if __name__ == "__main__":
    send_message("🚀 اتصال اولیه ربات Bourse Bahman AI با موفقیت انجام شد.")
