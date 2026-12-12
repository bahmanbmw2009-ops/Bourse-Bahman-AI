import unittest
import csv
import os
import tempfile

from historical_validation import (
    build_historical_candidates,
    build_historical_signals,
    summarize_historical_signals,
)


def make_rows(volumes, closes, start=20260101):
    rows = []
    for index, (volume, close) in enumerate(zip(volumes, closes)):
        rows.append({
            "dEven": str(start + index),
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


class HistoricalRunnerTests(unittest.TestCase):
    def test_validation_outputs_include_failure_audit_and_coverage_counts(self):
        from run_historical_validation import save_validation_outputs
        from historical_validation import summarize_historical_signals

        with tempfile.TemporaryDirectory() as directory:
            previous = os.getcwd()
            try:
                os.chdir(directory)
                save_validation_outputs(
                    [], summarize_historical_signals([]),
                    [("نماد الف", "RuntimeError: TSETMC request failed: timed out"), ("نماد ب", "insufficient_history")],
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
        self.assertIn("timed out", failures[0]["failure_reason"])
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
            {"flow": 1, "yVal": 300, "insCode": "C", "lVal18AFC": "شاوان3",
             "qTotTran5J": 9000, "qTotCap": 9000000},
            {"flow": 2, "yVal": 303, "insCode": "D", "lVal18AFC": "شتران٣",
             "qTotTran5J": 8000, "qTotCap": 8000000},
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


if __name__ == "__main__":
    unittest.main()
