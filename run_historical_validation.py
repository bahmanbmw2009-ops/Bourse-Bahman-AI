"""Run a local historical validation of the ordinary-share ranking.

This utility never sends Telegram messages. It writes CSV/TXT evidence files.
"""
import csv
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from zoneinfo import ZoneInfo

from historical_validation import (
    build_historical_candidates, build_historical_signals,
    build_historical_experiments, summarize_historical_signals,
    summarize_experiments_by_period,
)
from volume_scan import (
    BASE, HISTORY_WORKERS, REQUEST_TIMEOUT_SECONDS, TEHRAN,
    classify_instrument, get_json, get_market_watch_rows, load_asset_classification,
    HISTORY_REQUEST_ATTEMPTS, market_volume, number, persian_number,
    sort_candidates_by_liquidity,
    to_persian_digits, jalali_datetime_text,
)

VALIDATION_HISTORY_ROWS = 90
MAX_VALIDATION_SYMBOLS = 1000
OUTPUT_SUMMARY = "historical_validation_summary.csv"
OUTPUT_SIGNALS = "historical_validation_signals.csv"
OUTPUT_FAILURES = "historical_validation_failures.csv"
OUTPUT_TEXT = "historical_validation_report.txt"


def select_validation_universe(market_rows, mapping, limit=MAX_VALIDATION_SYMBOLS):
    """Select the most liquid currently listed ordinary shares with live volume."""
    candidates = []
    for row in market_rows:
        if classify_instrument(row, mapping) != "common_stock":
            continue
        code = row.get("insCode") or row.get("inscode")
        volume = market_volume(row)
        if not code or volume <= 0:
            continue
        trade_value = number(row.get("qTotCap", row.get("qtc")))
        candidates.append({
            "code": str(code),
            "symbol": (
                row.get("lVal18AFC") or row.get("lva")
                or row.get("lVal30") or row.get("lvc") or str(code)
            ),
            "volume": volume,
            "trade_value": trade_value,
        })
    return sort_candidates_by_liquidity(candidates)[:limit]


def fetch_symbol_history(candidate, rows=VALIDATION_HISTORY_ROWS):
    """Fetch one symbol's daily closing-price history."""
    url = f"{BASE}/ClosingPrice/GetClosingPriceDailyList/{candidate['code']}/{rows}"
    payload = get_json(url, attempts=HISTORY_REQUEST_ATTEMPTS)
    history = payload.get("closingPriceDaily", []) if isinstance(payload, dict) else []
    if not isinstance(history, list):
        raise ValueError("Unexpected TSETMC closingPriceDaily schema")
    # TSETMC display names are not unique; keep insCode in the internal history key.
    history_key = "{} [{}]".format(candidate["symbol"], candidate["code"])
    return history_key, history


def fetch_validation_histories(candidates):
    """Fetch histories concurrently and preserve per-symbol failure diagnostics."""
    histories, failures = {}, []
    with ThreadPoolExecutor(max_workers=HISTORY_WORKERS) as executor:
        futures = {
            executor.submit(fetch_symbol_history, item): item for item in candidates
        }
        for future in as_completed(futures):
            candidate = futures[future]
            try:
                symbol, rows = future.result()
                if len(rows) >= 16:
                    histories[symbol] = rows
                else:
                    failures.append((candidate["symbol"], "insufficient_history"))
            except Exception as error:
                failures.append((candidate["symbol"], type(error).__name__))
    return histories, failures


def save_validation_outputs(
    signals, summary, failures, history_count=None, candidate_count=None,
    baseline_summary=None, experiment_summaries=None, temporal_summaries=None,
):
    """Save machine-readable details and a concise Persian customer-safe report."""
    with open(OUTPUT_SUMMARY, "w", newline="", encoding="utf-8-sig") as file:
        fields = [
            "cohort", "horizon_sessions", "samples", "average_return_pct",
            "median_return_pct", "positive_rate_pct", "best_return_pct",
            "worst_return_pct",
        ]
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for horizon, metrics in sorted(summary.items()):
            writer.writerow({"cohort": "top_3_volume", "horizon_sessions": horizon, **metrics})
            if baseline_summary is not None:
                writer.writerow({"cohort": "all_eligible_candidates", "horizon_sessions": horizon, **baseline_summary[horizon]})
            for cohort, cohort_metrics in (experiment_summaries or {}).items():
                writer.writerow({
                    "cohort": cohort, "horizon_sessions": horizon,
                    **cohort_metrics[horizon],
                })

    with open(OUTPUT_SIGNALS, "w", newline="", encoding="utf-8-sig") as file:
        fields = [
            "date", "symbol", "attention_score", "volume_ratio", "close",
            "return_1d_pct", "return_3d_pct", "return_5d_pct",
        ]
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for item in signals:
            row = {
                "date": item["date"],
                "symbol": item["symbol"],
                "attention_score": item["attention_score"],
                "volume_ratio": round(item["volume_ratio"], 3),
                "close": item["close"],
            }
            for horizon in (1, 3, 5):
                future = item["future_closes"].get(horizon)
                row[f"return_{horizon}d_pct"] = (
                    round((future / item["close"] - 1) * 100, 3)
                    if future and item["close"] else ""
                )
            writer.writerow(row)

    with open(OUTPUT_FAILURES, "w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(["symbol", "failure_reason"])
        writer.writerows(failures)

    lines = [
        "گزارش اعتبارسنجی تاریخی رتبه‌بندی سهام عادی",
        f"زمان اجرا: {jalali_datetime_text(datetime.now(TEHRAN))} تهران",
        f"تعداد نمادهای منتخب برای دریافت تاریخچه: {to_persian_digits(candidate_count if candidate_count is not None else 'نامشخص')}",
        f"تعداد تاریخچه‌های دریافت‌شده: {to_persian_digits(history_count if history_count is not None else 'نامشخص')}",
        f"تعداد سیگنال‌های منتخب: {to_persian_digits(len(signals))}",
        f"تعداد نمادهای دارای خطا/داده ناکافی: {to_persian_digits(len(failures))}",
        "",
        "نتیجه بازده قیمت پایانی سه نماد برتر هر روز:",
    ]
    for horizon, metrics in sorted(summary.items()):
        avg = metrics["average_return_pct"]
        median_value = metrics["median_return_pct"]
        win = metrics["positive_rate_pct"]
        lines.append(
            f"{to_persian_digits(horizon)} روز: "
            f"نمونه {to_persian_digits(metrics['samples'])} | "
            f"میانگین {persian_number(avg, 3, signed=True) if avg is not None else '—'}٪ | "
            f"میانه {persian_number(median_value, 3, signed=True) if median_value is not None else '—'}٪ | "
            f"نرخ بازده مثبت {persian_number(win, 1) if win is not None else '—'}٪"
        )
    if baseline_summary is not None:
        lines.extend([
            "",
            "مبنای مقایسه: همه نامزدهای واجد شرایط در همان مجموعه تاریخیِ بررسی‌شده (حداکثر ۱۰۰۰ نماد فعلی در این اجرا)، نه کل بازار.",
            "بازده میانگین مجموعه کامل نامزدها:",
        ])
        for horizon, metrics in sorted(baseline_summary.items()):
            avg = metrics["average_return_pct"]
            win = metrics["positive_rate_pct"]
            lines.append(
                f"{to_persian_digits(horizon)} روز: نمونه {to_persian_digits(metrics['samples'])} | "
                f"میانگین {persian_number(avg, 3, signed=True) if avg is not None else '—'}٪ | "
                f"بازده مثبت {persian_number(win, 1) if win is not None else '—'}٪"
            )
    if baseline_summary is not None:
        lines.extend(["", "مقایسه مستقیم سه نماد برتر با کل نامزدها:"])
        for horizon, metrics in sorted(summary.items()):
            baseline = baseline_summary.get(horizon, {})
            top_average = metrics.get("average_return_pct")
            baseline_average = baseline.get("average_return_pct")
            if top_average is None or baseline_average is None:
                continue
            difference = round(top_average - baseline_average, 3)
            difference_text = persian_number(abs(difference), 3)
            if difference < 0:
                comparison = f"میانگین سه نماد برتر {difference_text} واحد درصد کمتر بود؛ برتری رتبه‌بندی تأیید نشد."
            elif difference > 0:
                comparison = f"میانگین سه نماد برتر {difference_text} واحد درصد بیشتر بود؛ این نتیجه نیازمند آزمون مستقل است."
            else:
                comparison = "میانگین بازده سه نماد برتر با مجموعه کامل برابر بود."
            lines.append(f"{to_persian_digits(horizon)} روز: {comparison}")
        lines.append("این مقایسه توصیفی است و به‌تنهایی معناداری آماری یا قابلیت معامله را اثبات نمی‌کند.")
    if experiment_summaries:
        lines.extend([
            "",
            "آزمایش‌های مقایسه‌ای روند قیمت (ویژگی‌ها فقط از داده‌های روز سیگنال محاسبه شده‌اند):",
            "الف) ترکیب رتبه حجم نسبی، بازده ۵روزه و بازده ۱۰روزه با وزن‌های ۵۰/۳۰/۲۰.",
            "ب) رتبه‌بندی حجم فعلی، فقط میان نمادهایی که بازده ۵ و ۱۰روزه مثبت دارند.",
        ])
        for cohort, cohort_metrics in experiment_summaries.items():
            lines.append(f"نتیجه گروه {cohort}:")
            for horizon, metrics in sorted(cohort_metrics.items()):
                avg = metrics["average_return_pct"]
                win = metrics["positive_rate_pct"]
                lines.append(
                    f"{to_persian_digits(horizon)} روز: نمونه {to_persian_digits(metrics['samples'])} | "
                    f"میانگین {persian_number(avg, 3, signed=True) if avg is not None else '—'}٪ | "
                    f"بازده مثبت {persian_number(win, 1) if win is not None else '—'}٪"
                )
        lines.append(
            "این آزمایش‌ها اکتشافی‌اند؛ انتخاب بهترین وزن یا فیلتر روی همین نمونه می‌تواند بیش‌برازش ایجاد کند."
        )
        if temporal_summaries:
            lines.extend([
                "",
                "بررسی زمانی دو‌بخشی (بدون تغییر وزن‌ها؛ پنج جلسه قبل از مرز برای جلوگیری از هم‌پوشانی حذف شده‌اند):",
            ])
            for cohort, periods in temporal_summaries.items():
                lines.append(
                    f"گروه {cohort} | پایان بازه اول: پیش از {periods['earlier_cutoff']} | شروع بازه دوم: {periods['split_date']} | جلسات حذف‌شده: {to_persian_digits(periods['purged_sessions'])}"
                )
                for period_name, period_label in (
                    ("earlier_period", "بازه اول"),
                    ("later_period", "بازه دوم"),
                ):
                    for horizon, metrics in sorted(periods[period_name].items()):
                        avg = metrics["average_return_pct"]
                        win = metrics["positive_rate_pct"]
                        lines.append(
                            f"{period_label}، {to_persian_digits(horizon)} جلسه: "
                            f"نمونه {to_persian_digits(metrics['samples'])} | "
                            f"میانگین {persian_number(avg, 3, signed=True) if avg is not None else '—'}٪ | "
                            f"بازده مثبت {persian_number(win, 1) if win is not None else '—'}٪"
                        )
            lines.append(
                "این تفکیک فقط پایداری زمانی را توصیف می‌کند؛ جایگزین آزمون walk-forward کامل یا اصلاح سوگیری بقا نیست."
            )
    lines.extend([
        "",
        "محدودیت مهم: جهان نمادها از فهرست فعلی بازار ساخته شده است؛ بنابراین سوگیری بقا دارد.",
        "این آزمون شامل کارمزد، دامنه نوسان، صف، توقف نماد و لغزش قیمت نیست.",
        "نتیجه صرفاً ارزیابی غربالگر است و سیگنال یا تضمین بازده محسوب نمی‌شود.",
    ])
    with open(OUTPUT_TEXT, "w", encoding="utf-8") as file:
        file.write(chr(10).join(lines) + chr(10))


def main():
    market_rows = get_market_watch_rows()
    config, mapping = load_asset_classification()
    candidates = select_validation_universe(market_rows, mapping)
    print(
        f"Historical validation universe: {len(candidates)} ordinary shares; "
        f"{VALIDATION_HISTORY_ROWS} daily rows requested per symbol"
    )
    histories, failures = fetch_validation_histories(candidates)
    # Compare the selected top three against the full eligible cross-section.
    all_candidates = build_historical_candidates(histories)
    signals = build_historical_signals(histories)
    summary = summarize_historical_signals(signals)
    baseline_summary = summarize_historical_signals(all_candidates)
    experiment_signals = build_historical_experiments(histories)
    experiment_summaries = {
        name: summarize_historical_signals(items)
        for name, items in experiment_signals.items()
    }
    temporal_summaries = summarize_experiments_by_period(
        experiment_signals, all_candidates
    )
    save_validation_outputs(
        signals, summary, failures, len(histories), len(candidates),
        baseline_summary, experiment_summaries, temporal_summaries,
    )
    print(
        f"Validation complete: {len(histories)} histories; {len(signals)} top-ranked signals; "
        f"{len(failures)} failures"
    )
    for horizon, metrics in sorted(summary.items()):
        print(f"{horizon} sessions: {metrics}")
    print(f"Saved: {OUTPUT_SUMMARY}, {OUTPUT_SIGNALS}, {OUTPUT_FAILURES}, {OUTPUT_TEXT}")


if __name__ == "__main__":
    main()
