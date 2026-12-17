import csv
import json
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from threading import Lock
from zoneinfo import ZoneInfo

from bot import send_message

BASE = "https://cdn.tsetmc.com/api"
BRS_SYMBOLS_URL = "https://Api.BrsApi.ir/Tsetmc/AllSymbols.php"
BRS_HISTORY_URL = "https://Api.BrsApi.ir/Tsetmc/History.php"
_BRS_REQUEST_LOCK = Lock()
_BRS_LAST_REQUEST = 0.0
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
MAX_SYMBOLS = int(os.environ.get("MAX_SYMBOLS", "1000"))
if MAX_SYMBOLS < 1:
    raise ValueError("MAX_SYMBOLS must be a positive integer")
HISTORY_DAYS = 25
AVERAGE_DAYS = 20
MIN_HISTORY_DAYS = 10
TOP_RESULTS_PER_CATEGORY = 5
CATEGORY_SCAN_LIMITS = {
    "common_stock": 100,
    "rights": 20,
    "gold_fund": 40,
    "investment_fund": 40,
}
HISTORY_WORKERS = int(os.environ.get("HISTORY_WORKERS", "5"))
if HISTORY_WORKERS < 1 or HISTORY_WORKERS > 20:
    raise ValueError("HISTORY_WORKERS must be between 1 and 20")
REQUEST_TIMEOUT_SECONDS = int(os.environ.get("REQUEST_TIMEOUT_SECONDS", "20"))
if REQUEST_TIMEOUT_SECONDS < 1 or REQUEST_TIMEOUT_SECONDS > 60:
    raise ValueError("REQUEST_TIMEOUT_SECONDS must be between 1 and 60")
HISTORY_REQUEST_ATTEMPTS = int(os.environ.get("HISTORY_REQUEST_ATTEMPTS", "4"))
if HISTORY_REQUEST_ATTEMPTS < 1 or HISTORY_REQUEST_ATTEMPTS > 6:
    raise ValueError("HISTORY_REQUEST_ATTEMPTS must be between 1 and 6")
TEHRAN = ZoneInfo("Asia/Tehran")



PERSIAN_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def to_persian_digits(value):
    """Convert ASCII digits to Persian digits without changing other text."""
    return str(value).translate(PERSIAN_DIGITS)


def gregorian_to_jalali(gy, gm, gd):
    """Convert a Gregorian date to the Jalali calendar (integer year/month/day)."""
    month_days = (0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334)
    gy2 = gy - 1600
    gm2 = gm - 1
    gd2 = gd - 1
    day_no = (
        365 * gy2 + (gy2 + 3) // 4 - (gy2 + 99) // 100
        + (gy2 + 399) // 400 + month_days[gm2] + gd2
    )
    if gm2 > 1 and ((gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0):
        day_no += 1
    day_no -= 79
    cycles = day_no // 12053
    day_no %= 12053
    jy = 979 + 33 * cycles + 4 * (day_no // 1461)
    day_no %= 1461
    if day_no >= 366:
        jy += (day_no - 1) // 365
        day_no = (day_no - 1) % 365
    if day_no < 186:
        jm = 1 + day_no // 31
        jd = 1 + day_no % 31
    else:
        jm = 7 + (day_no - 186) // 30
        jd = 1 + (day_no - 186) % 30
    return jy, jm, jd


def jalali_datetime_text(value):
    jy, jm, jd = gregorian_to_jalali(value.year, value.month, value.day)
    return to_persian_digits(
        f"{jy:04d}/{jm:02d}/{jd:02d} - {value:%H:%M}"
    )


def persian_number(value, decimals=0, signed=False):
    if decimals:
        rendered = f"{value:+,.{decimals}f}" if signed else f"{value:,.{decimals}f}"
    else:
        rendered = f"{value:+,.0f}" if signed else f"{value:,.0f}"
    return to_persian_digits(rendered).replace(",", "٬").replace(".", "٫")


def get_json(url, attempts=1):
    """Fetch JSON with bounded retries; pace BrsApi calls to respect its free-tier limits."""
    global _BRS_LAST_REQUEST
    last_error = None
    for attempt in range(attempts):
        if "brsapi.ir" in url.lower():
            with _BRS_REQUEST_LOCK:
                elapsed = time.monotonic() - _BRS_LAST_REQUEST
                if elapsed < 0.25:
                    time.sleep(0.25 - elapsed)
                _BRS_LAST_REQUEST = time.monotonic()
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
                time.sleep(2 ** attempt)
    raise RuntimeError(f"TSETMC request failed after {attempts} attempt(s): {last_error}")


def number(value):
    try:
        return float(str(value).replace(",", "").strip())
    except (ValueError, TypeError):
        return 0.0


def instrument_classification_pair(row):
    """Return the observed flow:yVal pair, including nested schema variants."""
    sources = [row]
    for key in ("instrument", "closingPriceInfo", "quote"):
        nested = row.get(key)
        if isinstance(nested, dict):
            sources.append(nested)
    flow = asset_type = None
    for source in sources:
        if flow is None:
            for key in ("flow", "Flow"):
                if source.get(key) not in (None, ""):
                    flow = int(number(source.get(key)))
                    break
        if asset_type is None:
            for key in ("yVal", "yval", "YVal"):
                if source.get(key) not in (None, ""):
                    asset_type = int(number(source.get(key)))
                    break
    if flow is None or asset_type is None:
        return None
    return f"{flow}:{asset_type}"


def load_asset_classification():
    """Load only explicitly verified flow:yVal mappings; unknown pairs stay excluded."""
    with open("asset_classification.json", encoding="utf-8") as file:
        config = json.load(file)
    mapping = {}
    for category, definition in config.get("categories", {}).items():
        for pair in definition.get("codes", []):
            mapping[str(pair)] = category
    return config, mapping


def classify_instrument(row, mapping=None):
    """Map an instrument only when its exact TSETMC code pair is verified."""
    if mapping is None:
        _, mapping = load_asset_classification()
    pair = instrument_classification_pair(row)
    return mapping.get(pair)


def selected_asset_categories():
    """Lock the customer MVP to verified ordinary shares; environment overrides are ignored."""
    config, _ = load_asset_classification()
    if config.get("categories", {}).get("common_stock", {}).get("codes"):
        return {"common_stock"}
    return set()


def is_eligible_company_stock(row):
    """Compatibility helper: only verified ordinary shares are eligible."""
    return classify_instrument(row) == "common_stock"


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


def market_price_and_value(row):
    """Extract verified closing-price, previous-close and traded-value fields."""
    sources = [row]
    for key in ("closingPriceInfo", "instrument", "quote"):
        nested = row.get(key)
        if isinstance(nested, dict):
            sources.append(nested)

    def first_positive(keys, minimum=0):
        for source in sources:
            for key in keys:
                value = number(source.get(key))
                if value > minimum:
                    return value
        return None

    # TSETMC may return 1 as a placeholder for unavailable fund prices.
    # Treat values <= 1 as missing rather than publishing false -100% moves.
    close_price = first_positive(("pClosing", "pcl", "pc"), minimum=1)
    previous_close = first_positive(("py", "priceYesterday"), minimum=1)
    trade_value = first_positive(("qTotCap", "qtc", "tval"))
    if close_price is None and trade_value is not None:
        # A qTotCap equal to traded units while price is unavailable is a
        # common placeholder signature, not a trustworthy traded value.
        volume = market_volume(row)
        if volume > 0 and abs(trade_value - volume) <= max(1, volume * 0.01):
            trade_value = None
    change_percent = None
    if close_price is not None and previous_close is not None:
        change_percent = (close_price - previous_close) / previous_close * 100
    elif row.get("pcp") not in (None, ""):
        change_percent = number(row.get("pcp"))
    return close_price, change_percent, trade_value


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


def market_data_quality_flags(item):
    """Return transparent warnings for missing live price/value fields."""
    flags = []
    if item.get("close_price") is None:
        flags.append("قیمت پایانی ناموجود")
    if item.get("trade_value") is None:
        flags.append("ارزش معاملات ناموجود")
    change = item.get("price_change_percent")
    if change is not None and abs(number(change)) > 5:
        flags.append("تغییر قیمت بیش از ۵٪؛ بررسی بازگشایی یا تعدیل")
    return flags


def apply_attention_score(results):
    """Score unusual-volume attention using volume expansion and relative traded value."""
    valued = sorted(
        number(item.get("trade_value")) for item in results
        if number(item.get("trade_value")) > 0
    )
    for item in results:
        value = number(item.get("trade_value"))
        if value > 0 and valued:
            lower = sum(candidate < value for candidate in valued)
            equal = sum(candidate == value for candidate in valued)
            liquidity_percentile = 100 * (lower + (equal - 1) / 2) / max(1, len(valued) - 1)
            if len(valued) == 1:
                liquidity_percentile = 100.0
            elif len(set(valued)) == 1:
                # A tied universe has no liquidity leader or laggard; use a neutral midpoint.
                liquidity_percentile = 50.0
        else:
            liquidity_percentile = 50.0
        volume_component = min(max(number(item.get("volume_ratio")), 0.0), 10.0) / 10.0
        item["liquidity_percentile"] = round(liquidity_percentile, 1)
        item["attention_score"] = round(70 * volume_component + 30 * liquidity_percentile / 100)
        # Relative liquidity warning: do not discard a candidate solely for low turnover.
        if value > 0 and len(valued) >= 5 and liquidity_percentile < 20:
            flags = item.setdefault("liquidity_review_flags", [])
            warning = "ارزش معاملات در ۲۰٪ پایین نمادهای بررسی‌شده"
            if warning not in flags:
                flags.append(warning)
    results.sort(
        key=lambda item: (item.get("attention_score", 0), number(item.get("volume_ratio")), number(item.get("trade_value"))),
        reverse=True,
    )
    return results

def build_report(results, generated_at, scan_metadata=None):
    lines = [
        "📊 گزارش حجم غیرعادی بورس",
        f"زمان تهیه: {jalali_datetime_text(generated_at)} (تهران)",
        "مقایسه حجم امروز با میانگین حداکثر ۲۰ روز معاملاتی قبل", ""
    ]
    if not results:
        lines.append("نمادی با داده تاریخی کافی برای رتبه‌بندی پیدا نشد.")
        return "\n".join(lines)
    if scan_metadata:
        lines.append(
            f"در فهرست زنده بازار {persian_number(scan_metadata.get('listed', scan_metadata['eligible']))} سهم عادی اصلی شناسایی شد؛ "
            f"{persian_number(scan_metadata['eligible'])} نماد حجم معامله مثبت داشت و "
            f"{persian_number(scan_metadata.get('no_trade', 0))} نماد بدون معامله بود."
        )
        lines.append(
            "پوشش اسکن بازار: "
            f"از {persian_number(scan_metadata['eligible'])} نماد واجد شرایط، "
            f"{persian_number(scan_metadata['selected'])} نماد برای بررسی تاریخچه انتخاب شد؛ "
            f"{persian_number(scan_metadata.get('ranked', len(results)))} نماد با داده کافی رتبه‌بندی شد؛ "
            f"ظرفیت این اجرا {persian_number(scan_metadata['cap'])} نماد بود."
        )
        unranked = max(0, scan_metadata['selected'] - scan_metadata.get('ranked', len(results)))
        if unranked:
            lines.append(
                f"نمادهای رتبه‌بندی‌نشده به‌دلیل تاریخچه ناکافی یا خطای دریافت: {persian_number(unranked)} "
                "(جزئیات در فایل history_failures.csv)."
            )
        if scan_metadata["selected"] < scan_metadata["eligible"]:
            lines.append("⚠️ این رتبه‌بندی کل بازار نیست؛ بخشی از نمادهای واجد شرایط به‌دلیل محدودیت ظرفیت بررسی نشده‌اند.")
        excluded_variants = scan_metadata.get("excluded_non_primary", 0)
        if excluded_variants:
            lines.append(
                f"نمادهای فرعی با پسوند عددی که از پایش کنار گذاشته شدند: {persian_number(excluded_variants)}"
            )
        lines.append("")
    coverage = data_field_coverage(results)
    total = coverage["total"]
    lines.append(
        "پوشش داده در نمادهای رتبه‌بندی‌شده: "
        f"قیمت پایانی {persian_number(coverage['close_price'])}/{persian_number(total)} | "
        f"تغییر قیمت {persian_number(coverage['price_change_percent'])}/{persian_number(total)} | "
        f"ارزش معاملات {persian_number(coverage['trade_value'])}/{persian_number(total)}"
    )
    lines.append("امتیاز توجه: ۷۰٪ بر اساس نسبت حجم امروز به میانگین گذشته + ۳۰٪ بر اساس رتبه نقدشوندگی با معیار ارزش معاملات")
    lines.append("")
    categories = {}
    for item in results:
        categories.setdefault(item.get("asset_category", "common_stock"), []).append(item)
    rank = 0
    for category, items in categories.items():
        category_label = items[0].get("asset_category_label") or category
        lines.append(f"🔹 {category_label} | {to_persian_digits(min(len(items), TOP_RESULTS_PER_CATEGORY))} نماد برتر در بین نمادهای بررسی‌شده")
        for item in items[:TOP_RESULTS_PER_CATEGORY]:
            rank += 1
            lines.append(f"{to_persian_digits(rank)}) {to_persian_digits(item['symbol'])} | امتیاز توجه: {persian_number(item.get('attention_score', 0))}/۱۰۰ | حجم: {persian_number(item['current_volume'])}")
            lines.append(
                f"   میانگین: {persian_number(item['average_volume_20d'])} | "
                f"چندبرابر: {persian_number(item['volume_ratio'], 2)}x | "
                f"افزایش حجم نسبت به میانگین: {persian_number(item['volume_increase_percent'], 1, signed=True)}٪"
            )
            volume_score = round(70 * min(max(number(item.get("volume_ratio")), 0.0), 10.0) / 10.0)
            liquidity_percentile = item.get("liquidity_percentile")
            if liquidity_percentile is not None:
                liquidity_score = round(30 * number(liquidity_percentile) / 100)
                lines.append(
                    f"   سهم امتیاز: حجم {persian_number(volume_score)}/۷۰ | "
                    f"نقدشوندگی {persian_number(liquidity_score)}/۳۰ | "
                    f"رتبه نقدشوندگی {persian_number(liquidity_percentile, 1)}/۱۰۰"
                )
            if item.get("close_price") is not None:
                lines.append(f"   قیمت پایانی: {persian_number(item['close_price'])} ریال")
            if item.get("price_change_percent") is not None:
                lines.append(f"   تغییر قیمت پایانی: {persian_number(item['price_change_percent'], 2, signed=True)}٪")
            if item.get("trade_value") is not None:
                lines.append(f"   ارزش معاملات: {persian_number(item['trade_value'])} ریال")
            flag = item.get("quality_flag") or volume_quality_flag(item["volume_ratio"])
            if flag != "عادی":
                lines.append(f"   ⚠️ برچسب حجم: {flag}")
            for data_flag in item.get("data_quality_flags", []):
                lines.append(f"   ⚠️ کنترل کیفیت داده: {data_flag}")
            for liquidity_flag in item.get("liquidity_review_flags", []):
                lines.append(f"   ⚠️ توجه به نقدشوندگی: {liquidity_flag}")
    lines.extend(["", "⚠️ این گزارش صرفاً غربالگری حجم است، نه سیگنال خرید یا فروش."])
    return "\n".join(lines)


class InsufficientHistoryError(ValueError):
    """Raised when a symbol has too few usable completed sessions to rank."""


def scan_one_history(item):
    """Fetch and score one symbol's completed daily history from the selected provider."""
    if item.get("history_source") == "brsapi":
        key = os.environ.get("BRS_API_KEY", "").strip()
        if not key:
            raise RuntimeError("BRS_API_KEY is required for BrsApi history")
        url = BRS_HISTORY_URL + "?" + urlencode({
            "key": key, "type": 0, "l18": item["symbol"]
        })
        history_data = get_json(url, attempts=HISTORY_REQUEST_ATTEMPTS)
        if isinstance(history_data, list):
            history = history_data
        elif isinstance(history_data, dict):
            history = next((
                history_data.get(name) for name in ("history", "data", "result", "priceHistory")
                if isinstance(history_data.get(name), list)
            ), [])
        else:
            history = []
        if not isinstance(history, list) or not history:
            raise ValueError("BrsApi returned an empty or unexpected history response")
        def history_date(row):
            return str(row.get("date") or row.get("dEven") or "").strip().replace("/", "-")
        completed = [
            row for row in history
            if history_date(row) and history_date(row) != item["today"]
        ]
        completed.sort(key=history_date, reverse=True)
        volumes = [number(row.get("tvol", row.get("qTotTran5J"))) for row in completed]
    else:
        url = f"{BASE}/ClosingPrice/GetClosingPriceDailyList/{item['code']}/{HISTORY_DAYS}"
        # Historical endpoints intermittently return HTTP 502/timeouts; retry transient failures.
        history_data = get_json(url, attempts=HISTORY_REQUEST_ATTEMPTS)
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
        raise InsufficientHistoryError(
            f"Need at least {MIN_HISTORY_DAYS} usable completed sessions"
        )
    return {
        "symbol": item["symbol"], "code": item["code"],
        "asset_category": item.get("asset_category", "common_stock"),
        "asset_category_label": item.get("asset_category_label", "سهام عادی"),
        "current_volume": int(item["volume"]),
        "average_volume_20d": round(average),
        "volume_ratio": round(ratio, 2),
        "volume_increase_percent": round((ratio - 1) * 100, 1),
        "close_price": item.get("close_price"),
        "price_change_percent": (
            round(item["price_change_percent"], 2)
            if item.get("price_change_percent") is not None else None
        ),
        "trade_value": item.get("trade_value"),
        "quality_flag": volume_quality_flag(ratio),
        "data_quality_flags": market_data_quality_flags(item)
    }



def save_classification_audit(rows):
    """Save observed TSETMC asset classification codes without guessing their meaning."""
    groups = {}
    for row in rows:
        flow = row.get("flow", row.get("Flow", "missing"))
        asset_type = row.get("yVal", row.get("yval", row.get("YVal", "missing")))
        key = (str(flow), str(asset_type))
        group = groups.setdefault(key, {"count": 0, "symbols": []})
        group["count"] += 1
        symbol = (
            row.get("lVal18AFC") or row.get("lva")
            or row.get("lVal30") or row.get("lvc") or row.get("insCode", "")
        )
        if symbol and len(group["symbols"]) < 8 and str(symbol) not in group["symbols"]:
            group["symbols"].append(str(symbol))
    with open("asset_universe_audit.csv", "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(["flow", "yVal", "instrument_count", "sample_symbols"])
        for (flow, asset_type), group in sorted(
            groups.items(), key=lambda item: item[1]["count"], reverse=True
        ):
            writer.writerow([
                flow, asset_type, group["count"], " | ".join(group["symbols"])
            ])
    print(f"Asset classification audit saved: {len(groups)} distinct flow/yVal combinations")


def save_history_failure_audit(failures, path="history_failures.csv"):
    """Persist per-symbol history failures so coverage gaps can be diagnosed."""
    fields = ["symbol", "code", "failure_reason"]
    with open(path, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(failures)
    print(f"History failure audit saved: {len(failures)} records")




def _extract_ins_codes(value):
    """Find explicit TSETMC insCode identifiers in a fund record without guessing."""
    found = []
    if isinstance(value, dict):
        for key, item in value.items():
            if str(key).lower() == "inscode" and item not in (None, "", 0, "0"):
                code = str(item).strip()
                if code.isdigit() and code not in found:
                    found.append(code)
            else:
                found.extend(code for code in _extract_ins_codes(item) if code not in found)
    elif isinstance(value, list):
        for item in value:
            found.extend(code for code in _extract_ins_codes(item) if code not in found)
    return found


def build_fixed_income_fund_audit(fund_payload, market_rows):
    """Audit Fund/GetFunds/4 registry metadata; match only when an explicit insCode exists."""
    funds = fund_payload.get("funds", []) if isinstance(fund_payload, dict) else []
    if not isinstance(funds, list):
        raise ValueError("Unexpected Fund/GetFunds/4 response: funds must be a list")
    market_by_code = {
        str(row.get("insCode") or row.get("inscode")): row
        for row in market_rows
        if row.get("insCode") or row.get("inscode")
    }
    audit = []
    for index, fund in enumerate(funds, start=1):
        if not isinstance(fund, dict):
            continue
        codes = _extract_ins_codes(fund)
        names = [
            fund.get(key) for key in ("mfName", "fundName", "lVal18", "lVal18AFC", "name")
            if fund.get(key)
        ]
        matched = [code for code in codes if code in market_by_code]
        audit.append({
            "record_number": index,
            "fund_name": str(names[0]) if names else "",
            "registration_number": str(fund.get("regNo") or fund.get("registrationNumber") or ""),
            "fix_income_type": str(fund.get("fixIncome") or ""),
            "provider_fund_type": str(fund.get("fundType") or ""),
            "investment_number": str(fund.get("insInvNo") or ""),
            "ins_codes": " | ".join(codes),
            "match_status": (
                "exact_insCode_match" if matched else
                "no_insCode_in_fund_record" if not codes else
                "insCode_not_in_marketwatch"
            ),
            "marketwatch_match": "yes" if matched else "no",
            "matched_symbols": " | ".join(
                str(market_by_code[code].get("lVal18AFC") or market_by_code[code].get("lva") or code)
                for code in matched
            ),
            "source_keys": " | ".join(sorted(fund.keys())),
        })
    return audit


def save_fixed_income_fund_audit(audit):
    """Persist fund endpoint evidence for manual schema validation; does not enable classification."""
    fields = [
        "record_number", "fund_name", "registration_number", "fix_income_type",
        "provider_fund_type", "investment_number", "ins_codes", "match_status",
        "marketwatch_match", "matched_symbols", "source_keys",
    ]
    with open("fixed_income_fund_audit.csv", "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(audit)
    matched = sum(item["marketwatch_match"] == "yes" for item in audit)
    unresolved = sum(item.get("match_status") == "no_insCode_in_fund_record" for item in audit)
    print(
        f"Fixed-income fund registry audit (GetFunds/4): {len(audit)} records; "
        f"{matched} exact MarketWatch insCode matches; "
        f"{unresolved} records contain no insCode field"
    )

def get_market_watch_rows(attempts=3):
    """Load ordinary shares from BrsApi when configured; otherwise use the direct TSETMC feed."""
    request_attempts = int(os.environ.get("MARKETWATCH_REQUEST_ATTEMPTS", "3"))
    if request_attempts < 1 or request_attempts > 5:
        raise ValueError("MARKETWATCH_REQUEST_ATTEMPTS must be between 1 and 5")

    brs_key = os.environ.get("BRS_API_KEY", "").strip()
    if brs_key:
        try:
            url = BRS_SYMBOLS_URL + "?" + urlencode({"key": brs_key, "type": 1})
            payload = get_json(url, attempts=request_attempts)
            if not isinstance(payload, list) or not payload:
                raise RuntimeError("BrsApi AllSymbols returned an empty or invalid ordinary-share list")
            now = datetime.now(TEHRAN)
            jy, jm, jd = gregorian_to_jalali(now.year, now.month, now.day)
            today_jalali = f"{jy:04d}-{jm:02d}-{jd:02d}"
            rows = []
            for item in payload:
                if not isinstance(item, dict):
                    continue
                symbol = str(item.get("l18") or item.get("symbol") or "").strip()
                if not symbol:
                    continue
                rows.append({
                    "_source": "brsapi",
                    "_history_date": today_jalali,
                    "insCode": str(item.get("id") or item.get("insCode") or symbol),
                    "lVal18AFC": symbol,
                    "qTotTran5J": item.get("tvol", 0),
                    "pClosing": item.get("pc"),
                    "py": item.get("py"),
                    "pcp": item.get("pcp"),
                    "qTotCap": item.get("tval"),
                    "time": item.get("time", ""),
                })
            if not rows:
                raise RuntimeError("BrsApi returned records but none contained a usable symbol")
            print(f"MarketWatch source: BrsApi; ordinary-share rows: {len(rows)}")
            return rows
        except Exception as error:
            # Do not print the provider URL: it contains the API key.
            status = getattr(error, "code", None)
            suffix = f", HTTP {status}" if status else ""
            print(
                "BrsApi MarketWatch unavailable"
                f" ({type(error).__name__}{suffix}); trying direct TSETMC fallback."
            )

    last_error = "empty or invalid MarketWatch response"
    for attempt in range(attempts):
        try:
            data = get_json(MARKET_URL, attempts=request_attempts)
            rows = data.get("marketwatch", []) if isinstance(data, dict) else []
            if isinstance(rows, list) and rows:
                return rows
            last_error = "TSETMC returned an empty marketwatch list"
        except Exception as error:
            last_error = str(error)
        if attempt + 1 < attempts:
            delay = attempt + 1
            print(f"MarketWatch attempt {attempt + 1}/{attempts} unavailable; retrying in {delay}s")
            time.sleep(delay)
    raise RuntimeError(
        f"TSETMC MarketWatch returned no symbols after {attempts} attempts: {last_error}"
    )


def is_primary_share_symbol(symbol):
    """Exclude secondary/variant tickers carrying a numeric suffix."""
    normalized = "".join(str(symbol or "").split())
    return not normalized[-1:].isdigit()


def sort_candidates_by_liquidity(candidates):
    """Use traded value consistently; fall back to volume only when unavailable for all."""
    if any(number(item.get("trade_value")) > 0 for item in candidates):
        return sorted(
            candidates,
            key=lambda item: (number(item.get("trade_value")), number(item.get("volume"))),
            reverse=True,
        )
    return sorted(candidates, key=lambda item: number(item.get("volume")), reverse=True)


def select_candidates_by_category(candidates, selected_categories, max_total=MAX_SYMBOLS):
    """Reserve history-scan capacity for each selected asset class, then redistribute unused slots."""
    if len(selected_categories) <= 1:
        return sort_candidates_by_liquidity(candidates)[:max_total]
    by_category = {}
    for item in candidates:
        by_category.setdefault(item["asset_category"], []).append(item)
    for items in by_category.values():
        items[:] = sort_candidates_by_liquidity(items)
    selected, selected_codes = [], set()
    for category in sorted(selected_categories):
        quota = CATEGORY_SCAN_LIMITS.get(category, 0)
        for item in by_category.get(category, [])[:quota]:
            selected.append(item)
            selected_codes.add(item["code"])
    remaining = [
        item for category in selected_categories
        for item in by_category.get(category, [])
        if item["code"] not in selected_codes
    ]
    remaining = sort_candidates_by_liquidity(remaining)
    selected.extend(remaining[:max(0, max_total - len(selected))])
    return sorted(selected, key=lambda item: item["volume"], reverse=True)


def scan_market():
    print("Bourse AI - Unusual Volume Scanner")
    print(f"Historical scan config: {MAX_SYMBOLS} symbols, {HISTORY_WORKERS} workers, {REQUEST_TIMEOUT_SECONDS}s request timeout")
    selected_categories = selected_asset_categories()
    print("MVP scope: ordinary shares only" if selected_categories == {"common_stock"} else
          "Selected asset scope: " + ", ".join(sorted(selected_categories)))
    rows = get_market_watch_rows()

    save_classification_audit(rows)

    # Fund registry calls are intentionally skipped in the ordinary-share MVP.
    candidates = []
    primary_share_listing_count = 0
    no_trade_count = 0
    config, category_mapping = load_asset_classification()
    category_labels = {key: value.get("label_fa", key) for key, value in config.get("categories", {}).items()}
    excluded_instrument_types = 0
    excluded_non_primary_symbols = 0
    classification_counts = {}
    for row in rows:
        classification = (
            str(row.get("flow", "missing")),
            str(row.get("yVal", "missing"))
        )
        classification_counts[classification] = classification_counts.get(classification, 0) + 1
        asset_category = (
            "common_stock" if row.get("_source") == "brsapi"
            else classify_instrument(row, category_mapping)
        )
        if asset_category not in selected_categories:
            excluded_instrument_types += 1
            continue
        code = row.get("insCode") or row.get("inscode")
        symbol = row.get("lVal18AFC") or row.get("lva") or row.get("lVal30") or row.get("lvc") or str(code or "")
        if not is_primary_share_symbol(symbol):
            excluded_non_primary_symbols += 1
            continue
        volume = market_volume(row)
        if code:
            primary_share_listing_count += 1
        if code and volume > 0:
            close_price, price_change_percent, trade_value = market_price_and_value(row)
            candidates.append({
                "code": str(code),
                "asset_category": asset_category,
                "asset_category_label": category_labels.get(asset_category, asset_category),
                "symbol": symbol,
                "volume": volume,
                "close_price": close_price,
                "price_change_percent": price_change_percent,
                "trade_value": trade_value,
                "today": str(row.get("_history_date") or row.get("dEven") or "").replace("/", "-"),
                "history_source": row.get("_source", "tsetmc"),
            })
        elif code:
            no_trade_count += 1
    eligible_company_count = len(candidates)
    candidates.sort(key=lambda item: item["volume"], reverse=True)
    category_candidate_counts = {
        category: sum(item["asset_category"] == category for item in candidates)
        for category in sorted(selected_categories)
    }
    candidates = select_candidates_by_category(candidates, selected_categories, MAX_SYMBOLS)
    category_selected_counts = {
        category: sum(item["asset_category"] == category for item in candidates)
        for category in sorted(selected_categories)
    }
    print("Category capacity: " + "; ".join(
        f"{category} {category_selected_counts[category]}/{category_candidate_counts[category]}"
        for category in sorted(selected_categories)
    ))
    print(f"Selected asset categories: {', '.join(sorted(selected_categories))}")
    print(f"Excluded non-primary tickers with numeric suffix: {excluded_non_primary_symbols}")
    print(scan_summary_text(
        len(rows), excluded_instrument_types, eligible_company_count, len(candidates)
    ))
    classification_summary = ", ".join(
        f"flow={flow}/yVal={asset_type}: {count}"
        for (flow, asset_type), count in sorted(
            classification_counts.items(), key=lambda item: item[1], reverse=True
        )[:12]
    )
    print("MarketWatch classification distribution: " + classification_summary)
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
    failure_types = {}
    failure_records = []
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
                reason = (
                    "InsufficientHistory"
                    if isinstance(error, InsufficientHistoryError)
                    else type(error).__name__
                )
                failure_types[reason] = failure_types.get(reason, 0) + 1
                detail = " ".join(str(error).split())[:240]
                failure_records.append({
                    "symbol": item["symbol"], "code": item["code"],
                    "failure_reason": reason if not detail else f"{reason}: {detail}",
                })
                print(f"History error for {item['symbol']} ({reason}): {detail[:160]}")
            completed_count += 1
            if completed_count % 10 == 0 or completed_count == len(candidates):
                print(f"Processed {completed_count}/{len(candidates)}")
    if failure_types:
        summary = ", ".join(
            f"{name}={count}" for name, count in sorted(
                failure_types.items(), key=lambda entry: (-entry[1], entry[0])
            )
        )
        print(f"History failure summary: {failed}/{len(candidates)} failed; {summary}")
    else:
        print(f"History failure summary: 0/{len(candidates)} failed")
    save_history_failure_audit(failure_records)

    apply_attention_score(results)
    scan_metadata = {
        "received": len(rows),
        "excluded": excluded_instrument_types,
        "excluded_non_primary": excluded_non_primary_symbols,
        "listed": primary_share_listing_count,
        "eligible": eligible_company_count,
        "no_trade": no_trade_count,
        "selected": len(candidates),
        "ranked": len(results),
        "failed": failed,
        "cap": MAX_SYMBOLS,
    }
    return results, failed, len(candidates), scan_metadata


def data_field_coverage(results):
    """Count populated V2 market fields to validate live API coverage."""
    total = len(results)
    return {
        "total": total,
        "close_price": sum(item.get("close_price") is not None for item in results),
        "price_change_percent": sum(item.get("price_change_percent") is not None for item in results),
        "trade_value": sum(item.get("trade_value") is not None for item in results),
    }

def scan_summary_text(received_count, excluded_count, eligible_count, historical_count):
    """Describe scan counts accurately across all selected asset categories."""
    return (
        f"Received {received_count} instruments; excluded {excluded_count} "
        f"instruments outside selected categories; eligible instruments with volume "
        f"{eligible_count}; historical checks {historical_count} (cap {MAX_SYMBOLS})"
    )


def save_reports(results, generated_at, scan_metadata=None):
    fields = [
        "symbol", "code", "asset_category", "asset_category_label", "current_volume", "average_volume_20d",
        "volume_ratio", "volume_increase_percent", "attention_score", "liquidity_percentile", "close_price",
        "price_change_percent", "trade_value", "quality_flag", "data_quality_flags", "liquidity_review_flags", "generated_at_jalali"
    ]
    with open("volume_report.csv", "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for item in results:
            row = dict(item)
            row["symbol"] = to_persian_digits(row.get("symbol", ""))
            flags = row.get("data_quality_flags")
            if isinstance(flags, (list, tuple)):
                row["data_quality_flags"] = "؛ ".join(str(flag) for flag in flags)
            elif flags is None:
                row["data_quality_flags"] = ""
            liquidity_flags = row.get("liquidity_review_flags")
            if isinstance(liquidity_flags, (list, tuple)):
                row["liquidity_review_flags"] = "؛ ".join(str(flag) for flag in liquidity_flags)
            elif liquidity_flags is None:
                row["liquidity_review_flags"] = ""
            row["generated_at_jalali"] = jalali_datetime_text(generated_at)
            writer.writerow(row)
    with open("volume_report.txt", "w", encoding="utf-8") as file:
        file.write(build_report(results, generated_at, scan_metadata) + "\n")


def validate_report_artifacts(results, generated_at, csv_path="volume_report.csv", text_path="volume_report.txt"):
    """Fail closed if generated customer artifacts are incomplete or out of MVP scope."""
    if not results:
        raise RuntimeError(
            "No ordinary-share candidates passed historical-data ranking; refusing customer delivery"
        )
    required_fields = {
        "symbol", "asset_category", "current_volume", "average_volume_20d",
        "volume_ratio", "attention_score", "generated_at_jalali",
    }
    with open(csv_path, newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        fields = set(reader.fieldnames or [])
        missing_fields = required_fields - fields
        if missing_fields:
            raise RuntimeError(
                "Customer CSV is missing required fields: " + ", ".join(sorted(missing_fields))
            )
        rows = list(reader)

    if len(rows) != len(results):
        raise RuntimeError(
            f"Customer CSV row count mismatch: expected {len(results)}, found {len(rows)}"
        )
    expected_date = jalali_datetime_text(generated_at)
    allowed_categories = selected_asset_categories()
    for row in rows:
        if not row.get("symbol"):
            raise RuntimeError("Customer CSV contains a row without a symbol")
        if row.get("asset_category") not in allowed_categories:
            raise RuntimeError(
                f"Customer CSV contains out-of-scope category: {row.get('asset_category')}"
            )
        if row.get("generated_at_jalali") != expected_date:
            raise RuntimeError("Customer CSV contains an invalid or inconsistent Jalali timestamp")

    with open(text_path, encoding="utf-8") as file:
        report_text = file.read()
    if not report_text.strip():
        raise RuntimeError("Customer TXT report is empty")
    if len(report_text.rstrip("\n")) > 4096:
        raise RuntimeError("Customer TXT report exceeds Telegram's 4096-character message limit")
    if expected_date not in report_text:
        raise RuntimeError("Customer TXT report timestamp does not match this scan")
    if "غربالگری حجم است، نه سیگنال خرید یا فروش" not in report_text:
        raise RuntimeError("Customer TXT report is missing the non-advice disclaimer")
    return {
        "csv_rows": len(rows),
        "report_characters": len(report_text.rstrip("\n")),
        "categories": sorted({row["asset_category"] for row in rows}),
    }


def telegram_delivery_enabled():
    """Return whether this run is explicitly allowed to post to Telegram."""
    return os.environ.get("SEND_TELEGRAM", "false").strip().lower() in {"1", "true", "yes"}


def main():
    generated_at = datetime.now(TEHRAN)
    results, failed, checked, scan_metadata = scan_market()
    save_reports(results, generated_at, scan_metadata)
    artifact_check = validate_report_artifacts(results, generated_at)
    print(f"Customer artifact validation passed: {artifact_check}")
    print(f"Checked: {checked}; ranked: {len(results)}; failed history requests: {failed}")
    coverage = data_field_coverage(results)
    print(
        "V2 field coverage: "
        f"closing price {coverage['close_price']}/{coverage['total']}; "
        f"price change {coverage['price_change_percent']}/{coverage['total']}; "
        f"traded value {coverage['trade_value']}/{coverage['total']}"
    )
    print("CSV/TXT reports saved.")
    if telegram_delivery_enabled():
        send_message(build_report(results, generated_at, scan_metadata))
        print("Telegram message sent.")
    else:
        print("Telegram delivery skipped (SEND_TELEGRAM is disabled).")


if __name__ == "__main__":
    main()
