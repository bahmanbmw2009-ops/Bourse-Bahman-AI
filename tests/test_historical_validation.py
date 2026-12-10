import unittest
import csv
import os
import tempfile
from datetime import date, timedelta
from unittest.mock import patch

from historical_validation import (
    build_historical_candidates,
    build_historical_signals,
    summarize_historical_signals,
)


def make_rows(volumes, closes, start=20260101):
    rows = []
    start_date = date(start // 10000, (start // 100) % 100, start % 100)
    for index, (volume, close) in enumerate(zip(volumes, closes)):
        session_date = start_date + timedelta(days=index)
        rows.append({
            "dEven": session_date.strftime("%Y%m%d"),
            "qTotTran5J": volume,
            "pClosing": close,
            "qTotCap": volume * close,
        })
    return rows


class HistoricalValidationTests(unittest.TestCase):
    def test_signal_uses_only_prior_volume_and_future_returns_are_separate(self):
        # The 11th observation is a volume spike; prior 10 sessions average 100.
        rows = make_rows([100] * 10 + [500, 100, 100, 100, 100, 100],
                         [1000] * 10 + [1000, 1010, 1020, 1030, 1040, 1050])
        signals = build_historical_signals({"نمادالف": rows})
        signal = next(item for item in signals if item["date"] == rows[10]["dEven"])
        self.assertEqual(signal["volume_ratio"], 5)
        self.assertEqual(signal["close"], 1000)
        summary = summarize_historical_signals([signal])
        self.assertEqual(summary[1]["average_return_pct"], 1.0)
        self.assertEqual(summary[3]["average_return_pct"], 3.0)
        self.assertEqual(summary[5]["average_return_pct"], 5.0)


    def test_missing_volume_does_not_shift_forward_session_horizon(self):
        rows = make_rows([100] * 10 + [500, 100, 100, 100, 100, 100],
                         [1000] * 10 + [1000, 1010, 1020, 1030, 1040, 1050])
        rows[11].pop("qTotTran5J")
        rows[11].pop("qTotCap")
        signals = build_historical_signals({"نمادالف": rows})
        signal = next(item for item in signals if item["date"] == rows[10]["dEven"])
        self.assertEqual(signal["future_closes"][1], 1010)
        self.assertEqual(summarize_historical_signals([signal])[1]["average_return_pct"], 1.0)

    def test_missing_close_keeps_session_in_forward_horizon_sequence(self):
        rows = make_rows([100] * 10 + [500, 100, 100, 100, 100, 100],
                         [1000] * 10 + [1000, 1010, 1020, 1030, 1040, 1050])
        rows[11].pop("pClosing")
        signals = build_historical_signals({"نمادالف": rows})
        signal = next(item for item in signals if item["date"] == rows[10]["dEven"])
        self.assertIsNone(signal["future_closes"][1])
        self.assertEqual(signal["future_closes"][3], 1030)
        self.assertEqual(signal["future_closes"][5], 1050)
        summary = summarize_historical_signals([signal])
        self.assertEqual(summary[1]["samples"], 0)
        self.assertEqual(summary[3]["average_return_pct"], 3.0)
        self.assertEqual(summary[5]["average_return_pct"], 5.0)

    def test_only_top_three_symbols_per_day_are_selected(self):
        history = {}
        for index in range(5):
            volumes = [100] * 10 + [200 + index * 100] + [100] * 5
            closes = [1000] * 16
            history[f"S{index}"] = make_rows(volumes, closes)
        signals = build_historical_signals(history)
        first_signal_date = make_rows([100] * 10 + [200] + [100] * 5, [1000] * 16)[10]["dEven"]
        self.assertEqual(sum(item["date"] == first_signal_date for item in signals), 3)

    def test_all_candidate_builder_retains_full_daily_universe(self):
        history = {}
        for index in range(5):
            volumes = [100] * 10 + [200 + index * 100] + [100] * 5
            closes = [1000] * 16
            history[f"S{index}"] = make_rows(volumes, closes)
        candidates = build_historical_candidates(history)
        signals = build_historical_signals(history)
        first_date = make_rows([100] * 10 + [200] + [100] * 5, [1000] * 16)[10]["dEven"]
        self.assertEqual(sum(item["date"] == first_date for item in candidates), 5)
        self.assertEqual(sum(item["date"] == first_date for item in signals), 3)

    def test_empty_forward_data_returns_zero_sample_summary(self):
        summary = summarize_historical_signals([])
        self.assertEqual(summary[1]["samples"], 0)
        self.assertIsNone(summary[1]["average_return_pct"])

    def test_price_momentum_features_use_only_signal_and_prior_closes(self):
        from historical_validation import build_historical_candidates

        closes = [1000 + index * 10 for index in range(16)]
        rows = make_rows([100] * 10 + [500] + [100] * 5, closes)
        candidates = build_historical_candidates({"نمادالف": rows})
        signal = next(item for item in candidates if item["date"] == rows[10]["dEven"])
        self.assertAlmostEqual(signal["return_5d_pct"], (1100 / 1050 - 1) * 100)
        self.assertAlmostEqual(signal["return_10d_pct"], 10.0)
        self.assertIsNone(signal["return_20d_pct"])
        # Changing all future prices must not alter features known on signal day.
        altered = [dict(row) for row in rows]
        for row in altered[11:]:
            row["pClosing"] = 1
        changed = build_historical_candidates({"نمادالف": altered})
        changed_signal = next(item for item in changed if item["date"] == rows[10]["dEven"])
        self.assertEqual(signal["return_5d_pct"], changed_signal["return_5d_pct"])
        self.assertEqual(signal["return_10d_pct"], changed_signal["return_10d_pct"])

    def test_positive_trend_experiment_filters_nonpositive_5d_or_10d(self):
        from historical_validation import select_top_signals

        candidates = [
            {"date": "1", "symbol": "الف", "attention_score": 90,
             "return_5d_pct": 2, "return_10d_pct": 1},
            {"date": "1", "symbol": "ب", "attention_score": 100,
             "return_5d_pct": -1, "return_10d_pct": 2},
            {"date": "1", "symbol": "ج", "attention_score": 80,
             "return_5d_pct": 2, "return_10d_pct": 0},
            {"date": "1", "symbol": "د", "attention_score": 70,
             "return_5d_pct": 1, "return_10d_pct": 1},
        ]
        selected = select_top_signals(
            candidates, "attention_score", positive_trend_only=True
        )
        self.assertEqual([item["symbol"] for item in selected], ["الف", "د"])

    def test_experiment_builder_returns_three_comparable_cohorts(self):
        from historical_validation import build_historical_experiments

        history = {
            "الف": make_rows([100] * 10 + [500] + [100] * 5,
                             [1000 + index * 10 for index in range(16)]),
            "ب": make_rows([100] * 10 + [400] + [100] * 5,
                           [1000 + index * 5 for index in range(16)]),
            "ج": make_rows([100] * 10 + [300] + [100] * 5,
                           [1000 - index * 2 for index in range(16)]),
            "د": make_rows([100] * 10 + [200] + [100] * 5,
                           [1000 + index * 3 for index in range(16)]),
        }
        variants = build_historical_experiments(history)
        self.assertEqual(
            set(variants),
            {"top_3_volume", "top_3_volume_trend", "top_3_positive_5d_10d"},
        )
        self.assertTrue(all(len(items) <= 3 for items in variants.values()))


class HistoricalRunnerTests(unittest.TestCase):
    def test_same_display_name_keeps_distinct_instrument_codes(self):
        from run_historical_validation import fetch_symbol_history

        history_rows = [{"dEven": str(index), "pClosing": 100} for index in range(20)]
        with patch("run_historical_validation.get_json", return_value={
            "closingPriceDaily": history_rows
        }):
            first_key, first_history = fetch_symbol_history({
                "symbol": "نماد تکراری", "code": "1001"
            })
            second_key, second_history = fetch_symbol_history({
                "symbol": "نماد تکراری", "code": "2002"
            })

        self.assertNotEqual(first_key, second_key)
        self.assertIn("1001", first_key)
        self.assertIn("2002", second_key)
        self.assertEqual(len(first_history), 20)
        self.assertEqual(len(second_history), 20)


    def test_symbol_history_uses_configured_retry_attempts(self):
        from run_historical_validation import fetch_symbol_history
        from volume_scan import HISTORY_REQUEST_ATTEMPTS

        with patch("run_historical_validation.get_json", return_value={
            "closingPriceDaily": [{"dEven": str(index), "pClosing": 100}
                                  for index in range(20)]
        }) as mocked:
            fetch_symbol_history({"symbol": "نماد آزمایشی", "code": "12345"})

        mocked.assert_called_once_with(
            "https://cdn.tsetmc.com/api/ClosingPrice/GetClosingPriceDailyList/12345/90",
            attempts=HISTORY_REQUEST_ATTEMPTS,
        )

    def test_validation_outputs_include_failure_audit_and_coverage_counts(self):
        from run_historical_validation import save_validation_outputs
        from historical_validation import summarize_historical_signals

        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            try:
                os.chdir(directory)
                save_validation_outputs(
                    [], summarize_historical_signals([]),
                    [("نماد الف", "RuntimeError"), ("نماد ب", "insufficient_history")],
                    history_count=8, candidate_count=10,
                )
                with open("historical_validation_failures.csv", encoding="utf-8-sig") as file:
                    failures = list(csv.DictReader(file))
                with open("historical_validation_report.txt", encoding="utf-8") as file:
                    report = file.read()
            finally:
                os.chdir(previous)

        self.assertEqual(len(failures), 2)
        self.assertEqual(failures[0]["symbol"], "نماد الف")
        self.assertIn("RuntimeError", failures[0]["failure_reason"])
        self.assertIn("۸", report)
        self.assertIn("۱۰", report)

    def test_report_explicitly_flags_underperformance_vs_baseline(self):
        from run_historical_validation import save_validation_outputs

        metrics = {
            "samples": 3, "average_return_pct": 0.4,
            "median_return_pct": 0.3, "positive_rate_pct": 50.0,
            "best_return_pct": 1.0, "worst_return_pct": -0.5,
        }
        baseline = {
            "samples": 100, "average_return_pct": 0.8,
            "median_return_pct": 0.7, "positive_rate_pct": 60.0,
            "best_return_pct": 2.0, "worst_return_pct": -2.0,
        }
        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            try:
                os.chdir(directory)
                save_validation_outputs(
                    [], {1: metrics}, [], history_count=2,
                    candidate_count=2, baseline_summary={1: baseline},
                )
                with open("historical_validation_report.txt", encoding="utf-8") as file:
                    report = file.read()
            finally:
                os.chdir(previous)

        self.assertIn("برتری رتبه‌بندی تأیید نشد", report)
        self.assertIn("معناداری آماری", report)

    def test_validation_universe_includes_only_ordinary_shares(self):
        from run_historical_validation import select_validation_universe

        rows = [
            {"flow": 1, "yVal": 300, "insCode": "A", "lVal18AFC": "سهام الف",
             "qTotTran5J": 1000, "qTotCap": 500000},
            {"flow": 7, "yVal": 380, "insCode": "G", "lVal18AFC": "صندوق طلا",
             "qTotTran5J": 9000, "qTotCap": 9000000},
            {"flow": 2, "yVal": 303, "insCode": "B", "lVal18AFC": "سهام ب",
             "qTotTran5J": 2000, "qTotCap": 1000000},
        ]
        from volume_scan import load_asset_classification
        _, mapping = load_asset_classification()
        selected = select_validation_universe(rows, mapping, limit=10)
        self.assertEqual({item["code"] for item in selected}, {"A", "B"})
        self.assertEqual(selected[0]["code"], "B")

    def test_validation_universe_obeys_limit(self):
        from run_historical_validation import select_validation_universe
        from volume_scan import load_asset_classification

        rows = [
            {"flow": 1, "yVal": 300, "insCode": str(index),
             "qTotTran5J": 1000, "qTotCap": index + 1}
            for index in range(5)
        ]
        _, mapping = load_asset_classification()
        selected = select_validation_universe(rows, mapping, limit=2)
        self.assertEqual(len(selected), 2)
        self.assertEqual({item["code"] for item in selected}, {"3", "4"})


    def test_experiment_period_split_is_chronological_and_non_overlapping(self):
        from historical_validation import summarize_experiments_by_period

        start_date = date(2026, 1, 1)
        dates = [
            (start_date + timedelta(days=index)).strftime("%Y%m%d")
            for index in range(20)
        ]
        candidates = [{"date": date} for date in dates]
        signals = [
            {"date": date, "close": 100, "future_closes": {1: 101, 3: 102, 5: 103}}
            for date in dates
        ]
        result = summarize_experiments_by_period(
            {"fixed_model": signals}, candidates
        )
        periods = result["fixed_model"]
        self.assertEqual(periods["split_date"], dates[10])
        self.assertEqual(periods["earlier_cutoff"], dates[5])
        self.assertEqual(periods["purged_sessions"], 5)
        self.assertEqual(periods["earlier_period"][1]["samples"], 5)
        self.assertEqual(periods["later_period"][1]["samples"], 10)
        self.assertAlmostEqual(
            periods["earlier_period"][1]["average_return_pct"], 1.0
        )
        self.assertAlmostEqual(
            periods["later_period"][1]["average_return_pct"], 1.0
        )


if __name__ == "__main__":
    unittest.main()
