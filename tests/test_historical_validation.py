import unittest

from historical_validation import (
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

    def test_only_top_three_symbols_per_day_are_selected(self):
        history = {}
        for index in range(5):
            volumes = [100] * 10 + [200 + index * 100] + [100] * 5
            closes = [1000] * 16
            history[f"S{index}"] = make_rows(volumes, closes)
        signals = build_historical_signals(history)
        first_signal_date = make_rows([100] * 10 + [200] + [100] * 5, [1000] * 16)[10]["dEven"]
        self.assertEqual(sum(item["date"] == first_signal_date for item in signals), 3)

    def test_empty_forward_data_returns_zero_sample_summary(self):
        summary = summarize_historical_signals([])
        self.assertEqual(summary[1]["samples"], 0)
        self.assertIsNone(summary[1]["average_return_pct"])


if __name__ == "__main__":
    unittest.main()
