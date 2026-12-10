"""Leakage-safe historical validation for the ordinary-share volume ranking.

Input rows are daily TSETMC closing-price records, grouped by symbol. The
validator uses only each symbol's preceding sessions to create a signal, then
measures subsequent closing-price returns at 1, 3 and 5 sessions.
"""
from statistics import mean, median

from volume_scan import number

HISTORY_WINDOW = 20
MIN_HISTORY = 10
HORIZONS = (1, 3, 5)
TOP_N = 3


def _date_key(row):
    return str(row.get("dEven") or row.get("date") or "")


def _close(row):
    for key in ("pClosing", "pcl", "close", "close_price"):
        value = number(row.get(key))
        if value > 0:
            return value
    return None


def _volume(row):
    for key in ("qTotTran5J", "qtj", "volume"):
        value = number(row.get(key))
        if value > 0:
            return value
    return None


def _traded_value(row):
    for key in ("qTotCap", "qtc", "trade_value"):
        value = number(row.get(key))
        if value > 0:
            return value
    return None


def _percentile(value, values):
    ordered = sorted(values)
    if len(ordered) <= 1:
        return 50.0
    lower = sum(item < value for item in ordered)
    equal = sum(item == value for item in ordered)
    return 100.0 * (lower + (equal - 1) / 2) / (len(ordered) - 1)


def build_historical_candidates(history_by_symbol):
    """Return every eligible daily candidate, ranked cross-sectionally."""
    prepared = {}
    for symbol, raw_rows in history_by_symbol.items():
        rows = sorted(
            (row for row in raw_rows if _date_key(row)),
            key=_date_key,
        )
        if len(rows) > MIN_HISTORY + max(HORIZONS):
            prepared[str(symbol)] = rows

    daily = {}
    for symbol, rows in prepared.items():
        for index in range(MIN_HISTORY, len(rows) - max(HORIZONS)):
            current_close = _close(rows[index])
            if current_close is None:
                continue
            previous = [
                _volume(row) for row in rows[max(0, index - HISTORY_WINDOW):index]
            ]
            previous = [value for value in previous if value]
            if len(previous) < MIN_HISTORY:
                continue
            current_volume = _volume(rows[index])
            if not current_volume:
                continue
            average_volume = mean(previous)
            if average_volume <= 0:
                continue
            ratio = current_volume / average_volume
            prior_close_5 = _close(rows[index - 5])
            prior_close_10 = _close(rows[index - 10])
            prior_close_20 = _close(rows[index - 20]) if index >= 20 else None
            daily.setdefault(_date_key(rows[index]), []).append({
                "date": _date_key(rows[index]),
                "symbol": symbol,
                "close": current_close,
                "volume_ratio": ratio,
                "return_5d_pct": (
                    (current_close / prior_close_5 - 1) * 100
                    if prior_close_5 else None
                ),
                "return_10d_pct": (
                    (current_close / prior_close_10 - 1) * 100
                    if prior_close_10 else None
                ),
                "return_20d_pct": (
                    (current_close / prior_close_20 - 1) * 100
                    if prior_close_20 else None
                ),
                "trade_value": _traded_value(rows[index]),
                "future_closes": {
                    horizon: _close(rows[index + horizon])
                    for horizon in HORIZONS
                },
            })

    signals = []
    for date, candidates in daily.items():
        values = [item["trade_value"] for item in candidates if item["trade_value"]]
        volume_ratios = [item["volume_ratio"] for item in candidates]
        five_day_returns = [
            item["return_5d_pct"] for item in candidates
            if item["return_5d_pct"] is not None
        ]
        ten_day_returns = [
            item["return_10d_pct"] for item in candidates
            if item["return_10d_pct"] is not None
        ]
        for item in candidates:
            liquidity_percentile = (
                _percentile(item["trade_value"], values)
                if item["trade_value"] and values else 50.0
            )
            volume_percentile = _percentile(item["volume_ratio"], volume_ratios)
            momentum_5d_percentile = (
                _percentile(item["return_5d_pct"], five_day_returns)
                if item["return_5d_pct"] is not None and five_day_returns else 50.0
            )
            momentum_10d_percentile = (
                _percentile(item["return_10d_pct"], ten_day_returns)
                if item["return_10d_pct"] is not None and ten_day_returns else 50.0
            )
            volume_component = min(max(item["volume_ratio"], 0.0), 10.0) / 10.0
            item["attention_score"] = round(
                70 * volume_component + 30 * liquidity_percentile / 100
            )
            item["trend_score"] = round(
                50 * volume_percentile
                + 30 * momentum_5d_percentile
                + 20 * momentum_10d_percentile
            )
        signals.extend(sorted(
            candidates,
            key=lambda item: (item["attention_score"], item["volume_ratio"]),
            reverse=True,
        ))
    return sorted(signals, key=lambda item: (item["date"], -item["attention_score"], item["symbol"]))


def build_historical_signals(history_by_symbol):
    """Return the top three ranked candidates for each session."""
    candidates = build_historical_candidates(history_by_symbol)
    selected = []
    daily_counts = {}
    for item in candidates:
        date = item["date"]
        count = daily_counts.get(date, 0)
        if count < TOP_N:
            selected.append(item)
            daily_counts[date] = count + 1
    return sorted(selected, key=lambda item: (item["date"], item["symbol"]))


def summarize_historical_signals(signals):
    """Summarize forward returns for top-ranked signals at 1/3/5 sessions."""
    report = {}
    for horizon in HORIZONS:
        returns = []
        for signal in signals:
            future = signal["future_closes"].get(horizon)
            if future and signal["close"]:
                returns.append((future / signal["close"] - 1) * 100)
        report[horizon] = {
            "samples": len(returns),
            "average_return_pct": round(mean(returns), 3) if returns else None,
            "median_return_pct": round(median(returns), 3) if returns else None,
            "positive_rate_pct": round(
                100 * sum(value > 0 for value in returns) / len(returns), 1
            ) if returns else None,
            "best_return_pct": round(max(returns), 3) if returns else None,
            "worst_return_pct": round(min(returns), 3) if returns else None,
        }
    return report



def select_top_signals(candidates, score_key="attention_score", positive_trend_only=False):
    """Select up to three daily candidates using only information available on signal day."""
    selected = []
    counts = {}
    eligible = [
        item for item in candidates
        if not positive_trend_only or (
            item.get("return_5d_pct") is not None
            and item.get("return_10d_pct") is not None
            and item["return_5d_pct"] > 0
            and item["return_10d_pct"] > 0
        )
    ]
    for item in sorted(
        eligible,
        key=lambda item: (
            item["date"], -number(item.get(score_key)), item["symbol"]
        ),
    ):
        date = item["date"]
        if counts.get(date, 0) < TOP_N:
            selected.append(item)
            counts[date] = counts.get(date, 0) + 1
    return selected



def summarize_experiments_by_period(experiment_signals, reference_candidates):
    """Compare fixed ranking variants across chronological, non-overlapping periods.

    The split is descriptive rather than model training: all ranking rules and
    weights remain fixed before the later period is evaluated.
    """
    dates = sorted({item["date"] for item in reference_candidates})
    if len(dates) < 2:
        return {}
    split_index = max(1, len(dates) // 2)
    split_date = dates[split_index]
    # Purge the final five signal sessions before the split so their
    # five-session forward-return windows do not overlap the later period.
    earlier_cutoff = dates[max(0, split_index - max(HORIZONS))]
    results = {}
    for cohort, signals in experiment_signals.items():
        earlier = [item for item in signals if item["date"] < earlier_cutoff]
        later = [item for item in signals if item["date"] >= split_date]
        results[cohort] = {
            "earlier_period": summarize_historical_signals(earlier),
            "later_period": summarize_historical_signals(later),
            "split_date": split_date,
            "earlier_cutoff": earlier_cutoff,
            "purged_sessions": min(max(HORIZONS), split_index),
        }
    return results


def build_historical_experiments(history_by_symbol):
    """Return baseline and price-trend variants for side-by-side validation."""
    candidates = build_historical_candidates(history_by_symbol)
    return {
        "top_3_volume": select_top_signals(candidates, "attention_score"),
        "top_3_volume_trend": select_top_signals(candidates, "trend_score"),
        "top_3_positive_5d_10d": select_top_signals(
            candidates, "attention_score", positive_trend_only=True
        ),
    }
