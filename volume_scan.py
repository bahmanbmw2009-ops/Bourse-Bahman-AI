

import json
import csv
import time
import urllib.request
from datetime import datetime

BASE = "https://cdn.tsetmc.com/api"
MARKET_URL = (
    BASE + "/ClosingPrice/GetMarketWatch"
    "?market=0&industrialGroup="
    "&paperTypes%5B0%5D=1"
    "&paperTypes%5B1%5D=2"
    "&paperTypes%5B2%5D=3"
    "&paperTypes%5B3%5D=4"
    "&paperTypes%5B4%5D=5"
    "&paperTypes%5B5%5D=6"
    "&paperTypes%5B6%5D=7"
    "&paperTypes%5B7%5D=8"
    "&paperTypes%5B8%5D=9"
    "&showTraded=false&withBestLimits=false"
    "&hEven=0&RefID=0"
)

MAX_SYMBOLS = 100
HISTORY_DAYS = 25
TOP_RESULTS = 5


def get_json(url):
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0"}
    )
    with urllib.request.urlopen(request, timeout=40) as response:
        return json.loads(response.read().decode("utf-8"))


def number(value):
    try:
        return float(str(value).replace(",", ""))
    except (ValueError, TypeError):
        return 0.0


def main():
    print("Bourse AI - Volume Scanner V2")
    print("Connecting to TSETMC...")

    data = get_json(MARKET_URL)
    rows = data.get("marketwatch", [])

    print("TSETMC connection: OK")
    print("Market symbols received:", len(rows))

    if not rows:
        raise RuntimeError("MarketWatch returned no symbols")

    # Select instruments with the highest current trading volume
    candidates = []

    for row in rows:
        code = row.get("insCode") or row.get("inscode")
        name = (
            row.get("lVal18AFC")
            or row.get("lVal30")
            or str(code or "")
        )
        volume = number(row.get("qTotTran5J"))
        today = str(row.get("dEven", ""))

        if code and volume > 0:
            candidates.append({
                "code": str(code),
                "name": name,
                "volume": volume,
                "today": today
            })

    candidates.sort(
        key=lambda x: x["volume"],
        reverse=True
    )
    candidates = candidates[:MAX_SYMBOLS]

    print("Candidates selected:", len(candidates))

    results = []
    failed = 0

    for index, item in enumerate(candidates, 1):
        try:
            url = (
                f"{BASE}/ClosingPrice/"
                f"GetClosingPriceDailyList/{item['code']}/"
                f"{HISTORY_DAYS}"
            )

            history_data = get_json(url)
            history = history_data.get("closingPriceDaily", [])

            # Exclude today's incomplete record when identifiable
            completed = [
                r for r in history
                if str(r.get("dEven", "")) != item["today"]
            ]

            volumes = [
                number(r.get("qTotTran5J"))
                for r in completed
            ][:20]

            if len(volumes) < 10:
                print(
                    f"Insufficient history: {item['name']}"
                )
                continue

            average = sum(volumes) / len(volumes)

            if average <= 0:
                continue

            ratio = item["volume"] / average

            results.append({
                "symbol": item["name"],
                "code": item["code"],
                "current_volume": int(item["volume"]),
                "average_volume_20d": round(average),
                "volume_ratio": round(ratio, 2),
                "change_percent": round(ratio * 100 - 100, 1)
            })

        except Exception as error:
            failed += 1
            print("Error:", item["name"], str(error)[:100])

        if index % 10 == 0:
            print(f"Processed: {index}/{len(candidates)}")

        time.sleep(0.35)

    results.sort(
        key=lambda x: x["volume_ratio"],
        reverse=True
    )

    with open(
        "volume_report.csv",
        "w",
        newline="",
        encoding="utf-8-sig"
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "symbol",
                "code",
                "current_volume",
                "average_volume_20d",
                "volume_ratio",
                "change_percent"
            ]
        )
        writer.writeheader()
        writer.writerows(results)

    with open(
        "volume_report.txt",
        "w",
        encoding="utf-8"
    ) as file:
        file.write("Bourse AI - Unusual Volume Report\n")
        file.write(datetime.now().isoformat() + "\n\n")

        for rank, item in enumerate(
            results[:TOP_RESULTS], 1
        ):
            file.write(
                f"{rank}. {item['symbol']} | "
                f"Volume ratio: {item['volume_ratio']}x | "
                f"Change: {item['change_percent']}%\n"
            )

    print("\nTOP 5 UNUSUAL VOLUME SYMBOLS")

    for rank, item in enumerate(results[:TOP_RESULTS], 1):
        print(
            rank,
            item["symbol"],
            "Ratio:",
            item["volume_ratio"],
            "Average:",
            item["average_volume_20d"]
        )

    print("\nSuccessful history records:", len(results))
    print("Failed requests:", failed)
    print("Files created: volume_report.csv, volume_report.txt")


if __name__ == "__main__":
    main()
