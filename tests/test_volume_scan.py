import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from volume_scan import build_report, calculate_volume_ratio, market_volume


class VolumeScannerTests(unittest.TestCase):
    def test_volume_ratio(self):
        average, ratio = calculate_volume_ratio(300, [100] * 20)
        self.assertEqual(average, 100)
        self.assertEqual(ratio, 3)

    def test_requires_minimum_history(self):
        average, ratio = calculate_volume_ratio(300, [100] * 9)
        self.assertIsNone(average)
        self.assertIsNone(ratio)

    def test_ignores_zero_history(self):
        average, ratio = calculate_volume_ratio(200, [0, 100] * 10)
        self.assertEqual(average, 100)
        self.assertEqual(ratio, 2)

    def test_market_volume_supports_tsetmc_schema_variants(self):
        self.assertEqual(market_volume({"qTotTran5J": "1250"}), 1250)
        self.assertEqual(market_volume({"tvol": 2400}), 2400)
        self.assertEqual(market_volume({"qTotTran5J": 0, "qtj": 1334}), 1334)
        self.assertEqual(market_volume({"instrument": {"volume": 3500}}), 3500)
        self.assertEqual(market_volume({"qTotTran5J": 0, "tvol": 500}), 500)

    def test_empty_report_is_explained(self):
        report = build_report([], datetime(2026, 12, 1, tzinfo=ZoneInfo("Asia/Tehran")))
        self.assertIn("پیدا نشد", report)
        self.assertIn("حجم غیرعادی", report)


if __name__ == "__main__":
    unittest.main()
