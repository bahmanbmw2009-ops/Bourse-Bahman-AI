import csv
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo

from bot import send_message

BASE = "https://cdn.tsetmc.com/api"
MARKET_URL = (
    BASE + "/ClosingPrice/GetMarketWatch"
    "?market=0&industrialGroup="
    "&paperTypes%5B0%5D=1&paperTypes%5B1%5D=2"
    "&paperTypes%5B2%5D=3&paperTypes%5B3%5D=4"
    "&paperTypes%5B4%5D=5&paperTypes%5B5%5D=6"
    "&paperTypes%5B6%5D=7&paperTypes%5B7%5D=8"
    "&paperTypes%5B8%5D=9&showTraded=true"
    "&withBestLimits=false&hEven=0&RefID=0"
)
MAX_SYMBOLS = 200
HISTORY_DAYS = 25
AVERAGE_DAYS = 20
MIN_HISTORY_DAYS = 10
TOP_RESULTS = 5
HISTORY_WORKERS = 5
REQUEST_TIMEOUT_SECONDS = 15
TEHRAN = ZoneInfo("Asia/Tehran")


def get_json(url, attempts=1):
    """Fetch JSON with a bounded timeout and optional retry for transient errors."""
    last_error = None
    for attempt in range(attempts):
        request = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
        )
        try:
            with urllib.request.urlopen(
                request, timeout=REQUEST_TIMEOUT_SECONDS
            ) as response:
                return json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as error:
            last_error = error
            if attempt + 1 < attempts:
                time.sleep(attempt + 1)
    raise RuntimeError(f"TSETMC request failed after {attempts} attempt(s): {last_error}")


def number(value):
    try:
        return float(str(value).replace(",", "").strip())
    except (ValueError, TypeError):
        return 0.0


def market_volume(row):
    """Read traded volume across TSETMC market-watch schema variants."""
    aliases = ("qTotTran5J", "qtj", "tvol", "volume", "vol", "qTotTran")
    for key in aliases:
        if key in row:
            value = number(row.get(key))
            if value > 0:
                return value
    for nested_key in ("closingPriceInfo", "instrument", "quote"):
        nested = row.get(nested_key)
        if isinstance(nested, dict):
            for key in aliases:
                value = number(nested.get(key))
                if value > 0:
                    return value
    return 0.0


def calculate_volume_ratio(current_volume, historical_volumes):
    """Return (average, ratio) using completed historical sessions only."""
    usable = [number(value) for value in historical_volumes if number(value) > 0]
    usable = usable[:AVERAGE_DAYS]
    if len(usable) < MIN_HISTORY_DAYS:
        return None, None
    average = sum(usable) / len(usable)
    if average <= 0:
        return None, None
    return average, number(current_volume) / average


def volume_quality_flag(ratio):
    """Flag extreme ratios for manual review; never discard them automatically."""
    if ratio >= 50:
        return "نیازمند بررسی داده"
    if ratio >= 10:
        return "جهش بسیار بالا"
    return "عادی"


def build_report(results, generated_at):
    lines = [
        "📊 گزارش حجم غیرعادی بورس",
        f"زمان تهیه: {generated_at:%Y-%m-%d %H:%M} (تهران)",
        "مقایسه حجم امروز با میانگین حداکثر ۲۰ روز معاملاتی قبل", ""
    ]
    if not results:
        lines.append("نمادی با داده تاریخی کافی برای رتبه‌بندی پیدا نشد.")
        return "\n".join(lines)
    for rank, item in enumerate(results[:TOP_RESULTS], 1):
        lines.append(f"{rank}) {item['symbol']} | حجم: {item['current_volume']:,}")
        lines.append(
            f"   میانگین: {item['average_volume_20d']:,} | "
            f"چندبرابر: {item['volume_ratio']:.2f}x | "
            f"افزایش حجم نسبت به میانگین: {item['volume_increase_percent']:+.1f}%"
        )
        flag = item.get("quality_flag") or volume_quality_flag(item["volume_ratio"])
        if flag != "عادی":
            lines.append(f"   ⚠️ برچسب کنترل کیفیت: {flag}")
    lines.extend(["", "⚠️ این گزارش صرفاً غربالگری حجم است، نه سیگنال خرید یا فروش."])
    return "\n".join(lines)


def scan_one_history(item):
    """Fetch and score one symbol's completed daily history."""
    url = f"{BASE}/ClosingPrice/GetClosingPriceDailyList/{item['code']}/{HISTORY_DAYS}"
    history_data = get_json(url)
    history = history_data.get("closingPriceDaily", [])
    if not isinstance(history, list):
        raise ValueError("Unexpected historical response format")
    completed = [
        row for row in history
        if not item["today"] or str(row.get("dEven", "")) != item["today"]
    ]
    volumes = [number(row.get("qTotTran5J")) for row in completed]
    average, ratio = calculate_volume_ratio(item["volume"], volumes)
    if ratio is None:
        return None
    return {
        "symbol": item["symbol"], "code": item["code"],
        "current_volume": int(item["volume"]),
        "average_volume_20d": round(average),
        "volume_ratio": round(ratio, 2),
        "volume_increase_percent": round((ratio - 1) * 100, 1),
        "quality_flag": volume_quality_flag(ratio)
    }


def scan_market():
    print("Bourse AI - Unusual Volume Scanner")
    data = get_json(MARKET_URL, attempts=3)
    rows = data.get("marketwatch", [])
    if not rows:
        raise RuntimeError("TSETMC MarketWatch returned no symbols after 3 attempts")

    candidates = []
    for row in rows:
        code = row.get("insCode") or row.get("inscode")
        volume = market_volume(row)
        if code and volume > 0:
            candidates.append({
                "code": str(code),
                "symbol": row.get("lVal18AFC") or row.get("lva") or row.get("lVal30") or row.get("lvc") or str(code),
                "volume": volume,
                "today": str(row.get("dEven") or "")
            })
    candidates.sort(key=lambda item: item["volume"], reverse=True)
    candidates = candidates[:MAX_SYMBOLS]
    print(f"Received {len(rows)} symbols; checking {len(candidates)} by volume")
    if not candidates:
        sample = rows[0] if rows else {}
        print(f"MarketWatch sample keys: {sorted(sample.keys())}")
        diagnostic_keys = ("insCode", "lVal18AFC", "lva", "qTotTran5J", "qtj", "qtc", "zTotTran", "ztd", "ztt")
        print("MarketWatch sample values: " + repr({key: sample.get(key) for key in diagnostic_keys}))
        raise RuntimeError(
            "TSETMC returned symbols but no positive volume field was found; "
            "see MarketWatch sample keys above. Refusing to send an empty report."
        )

    results, failed = [], 0
    completed_count = 0
    with ThreadPoolExecutor(max_workers=HISTORY_WORKERS) as executor:
        futures = {executor.submit(scan_one_history, item): item for item in candidates}
        for future in as_completed(futures):
            item = futures[future]
            try:
                result = future.result()
                if result is not None:
                    results.append(result)
            except Exception as error:
                failed += 1
                print(f"History error for {item['symbol']}: {str(error)[:160]}")
            completed_count += 1
            if completed_count % 10 == 0 or completed_count == len(candidates):
                print(f"Processed {completed_count}/{len(candidates)}")

    results.sort(key=lambda item: item["volume_ratio"], reverse=True)
    return results, failed, len(candidates)


def save_reports(results, generated_at):
    fields = [
        "symbol", "code", "current_volume", "average_volume_20d",
        "volume_ratio", "volume_increase_percent", "quality_flag"
    ]
    with open("volume_report.csv", "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(results)
    with open("volume_report.txt", "w", encoding="utf-8") as file:
        file.write(build_report(results, generated_at) + "\n")


def main():
    generated_at = datetime.now(TEHRAN)
    results, failed, checked = scan_market()
    save_reports(results, generated_at)
    send_message(build_report(results, generated_at))
    print(f"Checked: {checked}; ranked: {len(results)}; failed history requests: {failed}")
    print("CSV/TXT reports saved; Telegram message sent.")


if __name__ == "__main__":
    main()
