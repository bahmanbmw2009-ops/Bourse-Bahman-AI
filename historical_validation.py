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
            daily.setdefault(_date_key(rows[index]), []).append({
                "date": _date_key(rows[index]),
                "symbol": symbol,
                "close": current_close,
                "volume_ratio": ratio,
                "trade_value": _traded_value(rows[index]),
                "future_closes": {
                    horizon: _close(rows[index + horizon])
                    for horizon in HORIZONS
                },
            })

    signals = []
    for date, candidates in daily.items():
        values = [item["trade_value"] for item in candidates if item["trade_value"]]
        for item in candidates:
            percentile = (
                _percentile(item["trade_value"], values)
                if item["trade_value"] and values else 50.0
            )
            volume_component = min(max(item["volume_ratio"], 0.0), 10.0) / 10.0
            item["attention_score"] = round(70 * volume_component + 30 * percentile / 100)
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
